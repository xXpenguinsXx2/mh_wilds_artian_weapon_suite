import flet as ft
import base64
import threading
import logging
import re
import sys
import toml
import cv2
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic
from pathlib import Path
from datetime import datetime
from urllib.parse import quote, urlencode
from .config import (
    CONFIG_FILE,
    SERIES_SKILLS,
    GROUP_SKILLS,
    OUTPUT_DIR,
    STOP_KEY,
    WEAPONS,
    ELEMENTS,
    LAST_WEAPON,
    LAST_ELEMENT,
    FEEDBACK_EMAIL,
)
from .game_logic import CaptureStep, GameLogic
from .capture_batch import (
    capture_folder,
    indexed_captures, profile_capture_prefix, save_capture,
)
from .input_manager import InputManager, ReturnToTitleError
from .screen_reader import ScreenReader, save_error_screenshot
from .profiles import (
    DEFAULT_REROLL_DELAY, MAX_REROLL_DELAY, MIN_REROLL_DELAY, CaptureSettings, Profile,
    ProfileStore, migrate_profile, validate_reroll_delay,
)
from .weapon_results import SkillResult, WeaponResults, available_profile_scopes, load_profile_results
from .utils import closest_skill, suggest_skill, confident_skill
from .position_finder import PositionFinder
from .ocr_handler import OCRHandler
from .environment_view import environment_view
from .profile_report import (
    archive_compacted_results, compactable_result_files, generate_master_parquet, generate_profile_report,
    pending_profile_captures, process_profile_captures,
)
from .master_table import MIN_LINK_COLUMNS, MasterStore, MasterUpdate, preview_master_update
from .armory_view import armory_view
from .targeted_weapons import TargetedWeaponList
from .weapon_table_visualizer import weapon_table_visualizer_view
from .image_archive import plan_capture_cleanup, find_archived_captures, cleanup_archived_captures, read_capture_image
from .skill_library import SkillPicture
from .ui_strings import ui_join, ui_text
from .app_paths import PATHS, atomic_write
from .scope_icons import element_option, scope_icons, weapon_option
from .update_view import UpdateView


def setup_logging(timestamp: str):
    log_dir = PATHS.state / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_dir / f"{timestamp}.txt", encoding="utf-8"),
        ],
    )


# Ask before an auto capture that would redo more than this many recorded results.
KNOWN_AHEAD_CONFIRM_LIMIT = 50
MASTER_LEDGER_PATH = Path(__file__).resolve().parents[2] / "data" / "master_gl.parquet"
BACKGROUND_DIR = MASTER_LEDGER_PATH.parent / "backgrounds"
BACKGROUND_PREFERENCE = (
    PATHS.settings / "background.txt" if PATHS.installed else MASTER_LEDGER_PATH.parent / "background.txt"
)
BACKGROUNDS = {
    "white-sands.jpg": 'text_046',
    "hoh-rainforest.jpg": 'text_047',
    "kilauea.jpg": 'text_048',
}


def create_app(page: ft.Page, developer=None):
    page.title = ui_text('title_002')
    page.theme_mode = ft.ThemeMode.DARK
    page.theme = ft.Theme(color_scheme_seed=ft.Colors.AMBER)
    page.padding = 20

    # Window size setting
    page.window.width = 720
    page.window.height = 960
    page.window.min_width = 720
    page.window.min_height = 320
    page.window.max_width = None
    page.window.max_height = None
    page.window.resizable = True
    page.window.maximizable = True

    def get_directory_result(e):
        if e.path:
            output_folder_input.value = e.path
            page.update()

    get_directory_dialog = ft.FilePicker()
    get_directory_dialog.on_result = get_directory_result
    page.overlay.append(get_directory_dialog)

    output_path = ft.TextField(value=OUTPUT_DIR)
    output_folder_input = ft.TextField(
        label=ui_text('label_021'),
        value=OUTPUT_DIR,
        read_only=False,
        expand=True,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_004'),
    )

    folder_picker_button = ft.IconButton(
        icon=ft.Icons.FOLDER_OPEN,
        tooltip=ui_text('tooltip_005'),
        on_click=lambda _: get_directory_dialog.get_directory_path(),
    )

    path_row = ft.Row(
        [output_folder_input, folder_picker_button],
        alignment=ft.MainAxisAlignment.CENTER,
    )

    # --- Weapon Selection ---
    weapon_dropdown = ft.Dropdown(
        label=ui_text('label_022'),
        options=[weapon_option(w) for w in WEAPONS],
        value=(
            LAST_WEAPON if LAST_WEAPON in WEAPONS else (WEAPONS[0] if WEAPONS else None)
        ),
        expand=True,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_006'),
    )

    element_dropdown = ft.Dropdown(
        label=ui_text('label_023'),
        options=[element_option(e) for e in ELEMENTS],
        value=(
            LAST_ELEMENT
            if LAST_ELEMENT in ELEMENTS
            else (ELEMENTS[0] if ELEMENTS else None)
        ),
        expand=True,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_007'),
    )

    profile_selector = ft.Dropdown(
        label=ui_text('label_024'),
        options=[],
        expand=True,
        tooltip=ui_text('tooltip_008'),
    )
    NEW_PROFILE_SENTINEL = "__new_profile__"
    profile_dialog_holder = {"dialog": None}
    profile_icon = ft.IconButton(
        ft.Icons.ACCOUNT_CIRCLE,
        tooltip=ui_text('tooltip_008'),
    )

    def open_profile_dialog(_=None):
        dialog_selector = ft.Dropdown(
            label=ui_text('label_024'),
            options=[
                ft.dropdown.Option(
                    option.key,
                    option.text,
                    content=option.content,
                    disabled=option.disabled,
                )
                for option in profile_selector.options
            ],
            value=profile_selector.value,
            disabled=profile_selector.disabled,
            expand=True,
            tooltip=ui_text('tooltip_008'),
        )

        def select_from_dialog(_):
            profile_selector.value = dialog_selector.value
            profile_selector.on_change(_)

        dialog_selector.on_change = select_from_dialog
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('label_024')),
            content=ft.Container(
                content=dialog_selector,
                width=360,
                padding=ft.padding.symmetric(horizontal=4, vertical=8),
            ),
            actions=[
                ft.TextButton(
                    ui_text('button_014'),
                    on_click=lambda _: page.close(dialog),
                ),
            ],
        )
        profile_dialog_holder["dialog"] = dialog
        page.open(dialog)

    profile_icon.on_click = open_profile_dialog

    def update_profile_icon(profile: Profile | None = None):
        if profile is None:
            profile_icon.color = ft.Colors.RED
            profile_icon.tooltip = ui_text('tooltip_051')
        else:
            profile_icon.color = ft.Colors.GREEN
            profile_icon.tooltip = ui_text(
                'tooltip_050',
                name=profile.name,
                folder=profile.folder,
            )
    visualizer_refresh = {"callback": None}
    armory_refresh = {"callback": None}
    home_resolved_count = ft.Text(
        "", visible=False,
        tooltip=ui_text('tooltip_009'),
    )
    finder_iterator = ft.TextField(
        label=ui_text('label_025'),
        value="",
        read_only=True,
        disabled=True,
        color=ft.Colors.GREY_500,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_010'),
    )

    def load_profile_setup(profile: Profile):
        finder_iterator.value = str(profile.current_confirmed_count)
        home_resolved_count.value = ui_text('text_049', **{'profile.current_confirmed_count': profile.current_confirmed_count})
        home_resolved_count.visible = True
        max_attempts_input.value = str(profile.max_attempts)
        confirmed_count_input.value = str(profile.current_confirmed_count)
        weapon_dropdown.value = profile.weapon
        element_dropdown.value = profile.element
        return_title_checkbox.value = profile.return_to_title
        reroll_delay_input.value = f"{profile.reroll_delay:g}"
        update_known_progress()

    def refresh_profiles(e=None):
        finder_iterator.value = ""
        home_resolved_count.visible = False
        resume_index_input.value = ""
        max_attempts_input.value = "10"
        confirmed_count_input.value = "0"
        return_title_checkbox.value = True
        reroll_delay_input.value = f"{DEFAULT_REROLL_DELAY:g}"
        profile_selector.value = None
        profile_selector.options = []
        try:
            store = ProfileStore(Path((output_path.value or "").strip() or OUTPUT_DIR))
            profile_selector.options = [
                ft.dropdown.Option(p.id, ui_text('option_007', **{'p.name': p.name}, **{'p.folder': p.folder})) for p in store.profiles
            ]
            profile_selector.options.append(ft.dropdown.Option(
                NEW_PROFILE_SENTINEL,
                ui_text('option_008'),
                content=ft.Text(ui_text('option_008'), color=ft.Colors.GREY_500),
            ))
            profile_selector.value = store.selected_id
            if store.selected_id is not None:
                selected_profile = store.get(store.selected_id)
                load_profile_setup(selected_profile)
                update_profile_icon(selected_profile)
            else:
                update_profile_icon()
        except (OSError, ValueError) as ex:
            profile_selector.value = None
            update_profile_icon()
            show_error(ui_text('error_058', ex=ex))
        update_known_progress()
        reset_manual_index()
        if page.route == "/visualize" and visualizer_refresh["callback"]:
            visualizer_refresh["callback"]()
        if page.route == "/armory" and armory_refresh["callback"]:
            armory_refresh["callback"]()
        if page.route == "/process":
            refresh_pending_captures()
        if page.route == "/position":
            refresh_finder_scopes()
            update_finder_actions()
        if page.route == "/search":
            refresh_search_scopes()
        page.update()

    def save_profile_reroll_delay(delay: float) -> str:
        root = Path((output_path.value or "").strip() or OUTPUT_DIR)
        profile = ProfileStore(root).save_reroll_delay(profile_selector.value, delay)
        reroll_delay_input.value = f"{profile.reroll_delay:g}"
        return profile.name

    def on_profile_change(e):
        selected = profile_selector.value
        if work_lock.locked() or selected == NEW_PROFILE_SENTINEL:
            try:
                profile_selector.value = ProfileStore(
                    Path((output_path.value or "").strip() or OUTPUT_DIR)
                ).selected_id
            except (OSError, ValueError) as ex:
                profile_selector.value = None
                show_error(ui_text('error_059', ex=ex))
                page.update()
                return
        if work_lock.locked():
            show_error(ui_text('error_060'))
            page.update()
            return
        if selected == NEW_PROFILE_SENTINEL:
            dialog = profile_dialog_holder["dialog"]
            if dialog is not None:
                page.close(dialog)
                profile_dialog_holder["dialog"] = None
            page.update()
            on_new_profile(e)
            return
        if not selected:
            update_profile_icon()
            return
        resume_index_input.value = ""
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            store = ProfileStore(root)
            profile = store.select(selected)
            migrate_profile(root, profile)
            load_profile_setup(profile)
            update_profile_icon(profile)
            dialog = profile_dialog_holder["dialog"]
            if dialog is not None:
                page.close(dialog)
                profile_dialog_holder["dialog"] = None
        except (OSError, ValueError) as ex:
            profile_selector.value = None
            update_profile_icon()
            home_resolved_count.visible = False
            finder_iterator.value = ""
            update_known_progress()
            show_error(ui_text('error_061', ex=ex))
        reset_manual_index()
        if page.route == "/visualize" and visualizer_refresh["callback"]:
            visualizer_refresh["callback"]()
        if page.route == "/armory" and armory_refresh["callback"]:
            armory_refresh["callback"]()
        if page.route == "/process":
            refresh_pending_captures()
        if page.route == "/position":
            refresh_finder_scopes()
            update_finder_actions()
        if page.route == "/search":
            refresh_search_scopes()
        page.update()

    profile_selector.on_change = on_profile_change

    def on_new_profile(e):
        name = ft.TextField(
            label=ui_text('label_026'),
            helper_text=ui_text('text_052'),
            tooltip=ui_text('tooltip_011'),
        )
        error = ft.Text("", color=ft.Colors.RED)

        def create_profile(e):
            if work_lock.locked():
                error.value = ui_text('text_053')
                page.update()
                return
            try:
                root = Path((output_path.value or "").strip() or OUTPUT_DIR)
                profile = ProfileStore(root).create(name.value or "")
                migrate_profile(root, profile)
            except (OSError, ValueError, RuntimeError) as ex:
                logging.getLogger(__name__).exception("Could not create or migrate profile")
                error.value = str(ex)
                refresh_profiles()
                page.update()
                return
            refresh_profiles()
            page.close(dialog)

        dialog = ft.AlertDialog(
            modal=True, title=ft.Text(ui_text('title_003')),
            content=ft.Column([name, error], tight=True),
            actions=[
                ft.TextButton(ui_text('button_014'), on_click=lambda e: page.close(dialog)),
                ft.ElevatedButton(ui_text('button_015'), on_click=create_profile),
            ],
        )
        page.open(dialog)


    confirmed_count_input = ft.TextField(
        label=ui_text('label_027'),
        value="0",
        expand=True,
        read_only=True,
        disabled=True,
        text_align=ft.TextAlign.RIGHT,
        color=ft.Colors.GREY_500,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_012'),
    )

    resume_index_input = ft.TextField(
        label=ui_text('label_028'),
        value="",
        visible=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(
            allow=True, regex_string=r"^\d*$", replacement_string=""
        ),
        helper_text=ui_text('text_054'),
        tooltip=ui_text('tooltip_013'),
    )

    known_details_text = ft.Text("", size=12)
    known_details_section = ft.Card(
        content=ft.Container(
            content=ft.Column([
                ft.Text(ui_text('text_055'), weight=ft.FontWeight.BOLD),
                known_details_text,
            ], spacing=6),
            padding=12,
        ),
        visible=False,
    )
    known_indices: list[int] = []

    def update_known_progress():
        """Show how far this profile's weapon/element results already reach."""
        known_indices.clear()
        weapon, element = weapon_dropdown.value, element_dropdown.value
        if not profile_selector.value or not weapon or not element:
            known_details_section.visible = False
            return
        known_details_section.visible = bool(auto_switch.value)
        label = ui_text('label_029', weapon=weapon, element=element)
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            folder = ProfileStore(root).get(profile_selector.value).output_dir(root)
            results = WeaponResults(folder, folder.name, weapon, element)
            indices = sorted(
                record["index"]
                for record in results.records.values()
            )
            captures = indexed_captures(folder, weapon, element, profile_suffix=folder.name)
            pending = sum(results.result_at(index) is None for index in captures)
        except (OSError, ValueError) as ex:
            known_details_text.value = ui_text('error_062', label=label, ex=ex)
            known_details_text.color = ft.Colors.RED
            return
        known_indices.extend(indices)
        highest = indices[-1] if indices else 0
        resolved = int(confirmed_count_input.value or "0")
        ahead = len(indices)
        known_details_text.color = ft.Colors.GREEN
        if highest > resolved or pending:
            known_details_text.value = (
                ui_text('text_056', **{'len(indices)': len(indices)}, ahead=ahead, pending=pending)
            )
            known_details_text.color = ft.Colors.AMBER
        elif indices:
            known_details_text.value = (
                ui_text('text_057', label=label, highest=highest, **{'len(indices)': len(indices)}, resolved=resolved)
            )
        else:
            known_details_text.value = ui_text('text_058', label=label)

    def clear_resume_index(e):
        resume_index_input.value = ""
        update_known_progress()
        reset_manual_index()
        page.update()

    for control in (weapon_dropdown, element_dropdown):
        control.on_change = clear_resume_index

    reload_table_button = ft.IconButton(
        icon=ft.Icons.REFRESH,
        tooltip=ui_text('tooltip_014'),
        on_click=lambda e: reload_table_action(e),
    )

    def reload_table_action(e):
        try:
            output, _, _, _ = selected_capture_location()
            load_profile_results(output)
            show_status(ui_text('status_018'))
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_063', ex=ex))

    selection_row = ft.Row(
        [weapon_dropdown, element_dropdown],
        spacing=10,
    )

    confirmed_count_row = ft.Row(
        [confirmed_count_input],
        alignment=ft.MainAxisAlignment.CENTER,
    )

    max_attempts_input = ft.TextField(
        label=ui_text('label_030'),
        value="10",
        expand=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(
            allow=True, regex_string=r"^\d*$", replacement_string=""
        ),
        text_align=ft.TextAlign.RIGHT,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_015'),
    )

    reroll_delay_input = ft.TextField(
        label=ui_text('label_031'),
        value=f"{DEFAULT_REROLL_DELAY:g}",
        width=150,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(
            allow=True, regex_string=r"^\d*\.?\d*$", replacement_string=""
        ),
        text_align=ft.TextAlign.RIGHT,
        border_color=ft.Colors.GREY_500,
        tooltip=ui_text('tooltip_016', MIN_REROLL_DELAY=MIN_REROLL_DELAY, MAX_REROLL_DELAY=MAX_REROLL_DELAY),
    )

    def parse_reroll_delay() -> float:
        text = (reroll_delay_input.value or "").strip()
        try:
            value = float(text)
        except ValueError:
            value = -1.0
        return validate_reroll_delay(value)

    return_title_checkbox = ft.Checkbox(
        label=ui_text('label_032'),
        value=True,
        expand=True,
        tooltip=ui_text('tooltip_017'),
    )

    run_button = ft.Button(
        ui_text('button_016'),
        icon=ft.Icons.PLAY_ARROW,
        style=ft.ButtonStyle(
            color=ft.Colors.ON_PRIMARY,
            bgcolor=ft.Colors.PRIMARY,
            padding=20,
            shape=ft.RoundedRectangleBorder(radius=10),
        ),
        height=50,
        expand=True,
        disabled=False,
        tooltip=ui_text('tooltip_018'),
    )

    def show_status(message: str, color=ft.Colors.GREEN):
        page.open(ft.SnackBar(ft.Text(message), bgcolor=color))

    def show_error(message: str):
        show_status(message, ft.Colors.RED)

    def save_settings(*, output_folder: str | None = None) -> bool:
        try:
            config_path = CONFIG_FILE
            with open(config_path, "r", encoding="utf-8") as f:
                config_data = toml.load(f)

            # update config
            config_data["output"]["dir"] = output_path.value if output_folder is None else output_folder

            # save last selected value
            if output_folder is None:
                selection = config_data.setdefault("selection", {})
                selection["last_weapon"] = weapon_dropdown.value
                selection["last_element"] = element_dropdown.value

            if PATHS.installed:
                atomic_write(config_path, toml.dumps(config_data))
            else:
                with open(config_path, "w", encoding="utf-8") as f:
                    toml.dump(config_data, f)

            logging.getLogger(__name__).info("Settings saved to config.toml")
            return True

        except (OSError, ValueError, KeyError) as e:
            error_msg = ui_text('error_064', e=e)
            logging.getLogger(__name__).error(error_msg)
            show_error(error_msg)
            return False

    def save_output_folder(_):
        if work_lock.locked():
            show_error(ui_text('error_065'))
            return
        folder = (output_folder_input.value or "").strip()
        if not folder:
            show_error(ui_text('error_066'))
            return
        try:
            root = Path(folder)
            if root.exists() and not root.is_dir():
                raise ValueError(ui_text('error_067'))
            ProfileStore(root)
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_068', ex=ex))
            return
        if save_settings(output_folder=folder):
            output_folder_input.value = folder
            if folder != output_path.value:
                output_path.value = folder
                refresh_profiles()
            show_status(ui_text('status_019'))

    work_lock = threading.Lock()
    update_view = UpdateView(page, work_lock, show_error, show_status)

    def import_legacy_result(event):
        if not event.path:
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text("error_250"))
            return
        try:
            output = PATHS.import_legacy(Path(event.path))
        except (OSError, ValueError, TypeError, KeyError) as ex:
            work_lock.release()
            logging.getLogger(__name__).exception("Legacy settings import failed")
            show_error(ui_text("error_255", ex=ex))
            return
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text("text_182")),
            content=ft.Text(ui_text("text_183", output=output)),
            actions=[ft.ElevatedButton(
                ui_text("button_079"), on_click=lambda _: page.window.destroy(),
            )],
        )
        page.open(dialog)

    legacy_picker = ft.FilePicker(on_result=import_legacy_result)
    page.overlay.append(legacy_picker)

    pending_iterator: tuple[int, int] | None = None
    pending_profile: tuple[Path, str | None] | None = None
    capture_unverified = False
    capture_failure: str | None = None
    capture_recovery_index: int | None = None
    return_failure: str | None = None
    auto_capture_state = "idle"
    capture_step: CaptureStep = "Acquiring"
    capture_pause_requested = False
    capture_started_at: datetime | None = None
    capture_finished_at: datetime | None = None
    return_warning = ft.Text("", color=ft.Colors.WHITE, expand=True)
    return_warning_panel = ft.Container(
        bgcolor=ft.Colors.RED_900,
        padding=12,
        visible=False,
    )

    def update_return_warning():
        ahead = pending_iterator is not None and pending_iterator[1] > pending_iterator[0]
        running = auto_capture_state == "running"
        completed = (
            capture_finished_at is not None and not running and not ahead
            and not capture_unverified and capture_failure is None and return_failure is None
        )
        return_warning_panel.visible = (
            running or ahead or capture_unverified or return_failure is not None
            or capture_started_at is not None
        )
        if return_failure is not None or capture_failure is not None or capture_step == "Errored":
            status = "Errored"
        elif running:
            status = capture_step
        elif auto_capture_state == "returning":
            status = "Returning"
        elif auto_capture_state == "paused":
            status = "Paused"
        elif completed:
            status = "Completed"
        elif ahead:
            status = "Unsaved"
        else:
            status = "Idle"
        pausing = ui_text('text_059') if running and capture_pause_requested and status != "Errored" else ""
        status_keys = {"Acquiring": "status_015", "Validating": "status_016", "Returning": "status_017"}
        display_status = ui_text(status_keys[status]) if status in status_keys else status
        resolved = int(confirmed_count_input.value or "0") 
        resolved, temporary = pending_iterator if pending_iterator is not None else (resolved, resolved)
        lines = [ui_text('text_060', temporary=temporary, **{'temporary - resolved': temporary - resolved}, status=display_status, pausing=pausing)]
        if return_failure is not None:
            if capture_unverified:
                lines.append(ui_text('text_061', return_failure=return_failure))
            else:
                lines.append(ui_text('error_069', return_failure=return_failure))
        elif capture_failure is not None:
            lines.append(ui_text('text_062', capture_failure=capture_failure))
        elif running:
            stop_shortcut = STOP_KEY.upper().replace("+", " + ").replace("ALT", "Alt")
            lines.append(
                ui_text('text_063', stop_shortcut=stop_shortcut)
            )
        elif completed:
            lines.append(ui_text('text_064'))
        if capture_started_at is not None:
            lines.append(ui_text('text_065', capture_started_at=capture_started_at))
        if capture_finished_at is not None:
            lines.append(ui_text('text_066', capture_finished_at=capture_finished_at))
        if capture_unverified and not running:
            lines.append(
                ui_text('text_067')
            )
        if return_warning_panel.visible:
            if completed:
                lines.append(ui_text('warning_003'))
            elif auto_capture_state == "paused" and return_failure is None:
                lines.append(
                    ui_text('text_068')
                )
            elif auto_capture_state != "running" or return_failure is not None:
                lines.append(
                    ui_text('text_069')
                )
        return_warning.value = ui_join("\n", lines)

    def iterator_profile() -> tuple[Path, str | None]:
        return Path((output_path.value or "").strip() or OUTPUT_DIR).resolve(), profile_selector.value

    def track_reroll(resolved: int, position_before: int | None = None):
        nonlocal pending_iterator, pending_profile
        scope = iterator_profile()
        if pending_profile != scope:
            pending_iterator = None
            pending_profile = scope
        base, temporary = pending_iterator if pending_iterator is not None else (resolved, resolved)
        if position_before is not None:
            base, temporary = resolved, position_before
        pending_iterator = (base, temporary + 1)
        update_return_warning()
        page.update()

    def show_return_warning(error: Exception):
        nonlocal return_failure
        return_failure = str(error)
        update_return_warning()

    def clear_temporary_iterator(*, clear_resume: bool = True, clear_capture_timing: bool = True):
        nonlocal pending_iterator, pending_profile, return_failure, auto_capture_state, capture_unverified
        nonlocal capture_started_at, capture_finished_at
        nonlocal capture_step, capture_pause_requested, capture_failure, capture_recovery_index
        pending_iterator = None
        pending_profile = None
        return_failure = None
        capture_unverified = False
        capture_failure = None
        capture_recovery_index = None
        capture_step = "Acquiring"
        capture_pause_requested = False
        if clear_capture_timing:
            capture_started_at = None
            capture_finished_at = None
        if auto_capture_state in ("paused", "returning"):
            run_button.text = ui_text('button_016')
        auto_capture_state = "idle"
        if clear_resume:
            resume_index_input.value = ""
        update_return_warning()
        reset_manual_index()

    def reset_return_warning(_):
        if work_lock.locked() or not return_warning_panel.visible:
            return
        clear_temporary_iterator()
        if finder is not None:
            reset_finder()
        run_button.disabled = False
        manual_capture_button.disabled = False
        return_title_button.disabled = True
        page.update()

    return_warning_panel.content = ft.Row([
        return_warning, ft.IconButton(
            ft.Icons.RESTART_ALT,
            icon_color=ft.Colors.WHITE,
            tooltip=ui_text('tooltip_019'),
            on_click=reset_return_warning,
        ),
    ])

    def selected_profile_output() -> Path:
        output = (output_path.value or "").strip()
        if not output:
            raise ValueError(ui_text('error_070'))
        profile = ProfileStore(Path(output)).get(profile_selector.value)
        migrate_profile(Path(output), profile)
        return profile.output_dir(Path(output))

    def selected_capture_location() -> tuple[Path, str, str, str | None]:
        output = (output_path.value or "").strip()
        weapon, element = weapon_dropdown.value, element_dropdown.value
        if not output or not weapon or not element:
            raise ValueError(ui_text('error_071'))
        profile = ProfileStore(Path(output)).get(profile_selector.value)
        migrate_profile(Path(output), profile)
        return profile.output_dir(Path(output)), weapon, element, None

    def on_run_click(e, confirmed_known_ahead=False, confirmed_recovery=False):
        nonlocal auto_capture_state, capture_started_at, capture_finished_at
        nonlocal capture_step, capture_pause_requested, capture_failure, capture_unverified
        nonlocal capture_recovery_index
        if return_failure is not None:
            return
        try:
            output, weapon, element, character = selected_capture_location()
            max_attempts = int(max_attempts_input.value or "0")
            reroll_delay = parse_reroll_delay()
            confirmed_count = int(confirmed_count_input.value or "0")
            capture_settings = CaptureSettings(
                max_attempts, confirmed_count, weapon, element,
                bool(return_title_checkbox.value), reroll_delay,
            )
            starting_index = confirmed_count + 1
            if (resume_index_input.value or "").strip():
                starting_index = int(resume_index_input.value)
                if starting_index < 1:
                    raise ValueError(ui_text('error_072'))
            if max_attempts > 0 and starting_index != confirmed_count + 1:
                final_index = confirmed_count + max_attempts
                max_attempts = final_index - starting_index + 1
                if max_attempts < 1:
                    raise ValueError(
                        ui_text('error_073', final_index=final_index, confirmed_count=confirmed_count, **{'capture_settings.max_attempts': capture_settings.max_attempts})
                    )
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return

        if capture_recovery_index is not None and starting_index != capture_recovery_index:
            show_error(
                ui_text('error_074', capture_recovery_index=capture_recovery_index)
            )
            return

        if (capture_unverified or capture_failure is not None) and not confirmed_recovery:
            def answer_recovery(retry):
                page.close(dialog)
                if retry:
                    on_run_click(
                        e, confirmed_known_ahead=confirmed_known_ahead, confirmed_recovery=True,
                    )

            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text(ui_text('title_004')),
                content=ft.Text(
                    ui_text('warning_004', starting_index=starting_index)
                ),
                actions=[
                    ft.TextButton(ui_text('button_014'), on_click=lambda _: answer_recovery(False)),
                    ft.ElevatedButton(
                        ui_text('button_017'), on_click=lambda _: answer_recovery(True),
                    ),
                ],
            )
            page.open(dialog)
            page.update()
            return

        update_known_progress()
        already_known = sum(index >= starting_index for index in known_indices)
        if already_known > KNOWN_AHEAD_CONFIRM_LIMIT and not confirmed_known_ahead:
            def answer(start):
                page.close(dialog)
                if start:
                    on_run_click(
                        e, confirmed_known_ahead=True, confirmed_recovery=confirmed_recovery,
                    )

            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text(ui_text('title_005')),
                content=ft.Text(
                    ui_text('text_070', already_known=already_known, starting_index=starting_index, weapon=weapon, element=element)
                ),
                actions=[
                    ft.TextButton(ui_text('button_014'), on_click=lambda _: answer(False)),
                    ft.ElevatedButton(ui_text('button_018'), on_click=lambda _: answer(True)),
                ],
            )
            page.open(dialog)
            page.update()
            return

        return_to_title = capture_settings.return_to_title
        if not work_lock.acquire(blocking=False):
            return

        try:
            root = output.parent
            ProfileStore(root).save_capture_settings(profile_selector.value, capture_settings)
        except (OSError, ValueError) as ex:
            work_lock.release()
            show_error(ui_text('error_075', ex=ex))
            return

        if auto_capture_state != "paused" or capture_started_at is None:
            capture_started_at = datetime.now()
        capture_finished_at = None
        capture_failure = None
        capture_recovery_index = None
        if confirmed_recovery:
            capture_unverified = False
        capture_step = "Acquiring"
        capture_pause_requested = False
        auto_capture_state = "running"
        update_return_warning()
        run_button.text = ui_text('button_019', **{'STOP_KEY.title()': STOP_KEY.title()})
        run_button.icon = ft.Icons.STOP
        return_title_button.disabled = True
        run_button.style.bgcolor = ft.Colors.GREY_700
        run_button.disabled = True
        manual_capture_button.disabled = True
        open_processing_button.disabled = True
        resume_index_input.disabled = True
        reroll_delay_input.disabled = True
        profile_selector.disabled = True
        output_path.disabled = True
        folder_picker_button.disabled = True
        page.update()

        save_settings()
        alt_q_pressed = threading.Event()

        def notify_stop_requested():
            nonlocal capture_pause_requested
            alt_q_pressed.set()
            capture_pause_requested = True
            update_return_warning()
            run_button.text = ui_text('button_020')
            run_button.icon = ft.Icons.HOURGLASS_TOP
            show_status(
                ui_text('status_020', **{'STOP_KEY.title()': STOP_KEY.title()}),
                ft.Colors.AMBER,
            )
            page.update()

        # Run in a separate thread (prevents GUI freezing)
        def run_game():
            nonlocal auto_capture_state, capture_finished_at, capture_step, capture_failure
            nonlocal capture_recovery_index
            game = None

            def track_capture_reroll():
                nonlocal capture_unverified
                capture_unverified = True

            def track_capture_saved(index: int):
                nonlocal capture_unverified
                capture_unverified = False
                track_reroll(confirmed_count, index - 1)

            def show_capture_step(step: CaptureStep):
                nonlocal capture_step
                if step == capture_step:
                    return
                capture_step = step
                update_return_warning()
                page.update()

            try:
                timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                setup_logging(timestamp)
                logger = logging.getLogger(__name__)

                logger.info("Starting Artian Weapon Reroll Automation Tool")
                game = GameLogic(
                    max_attempts=max_attempts,
                    timestamp=timestamp,
                    target_combination=[],
                    stop_on_match=False,
                    return_to_title=return_to_title,
                    weapon_name=weapon,
                    weapon_element=element,
                    confirmed_count=confirmed_count,
                    output_dir=output,
                    capture_start_index=starting_index,
                    character_name=character,
                    profile_suffix=output.name,
                    on_stop_requested=notify_stop_requested,
                    on_reroll_started=track_capture_reroll,
                    on_capture_saved=track_capture_saved,
                    on_capture_step=show_capture_step,
                    reroll_delay=reroll_delay,
                )
                game.run()

                if return_to_title and not game.stop_requested:
                    capture_finished_at = datetime.now()
                    clear_temporary_iterator(clear_resume=False, clear_capture_timing=False)
                show_status(ui_text('status_021', **{'game.captures_saved': game.captures_saved}))
                logger.info("Tool finished.")

            except ReturnToTitleError as ex:
                logger.exception("Automatic return to title failed")
                show_return_warning(ex)
            except Exception as ex:
                capture_step = "Errored"
                capture_failure = str(ex)
                save_error_screenshot("capture")
                logger = logging.getLogger(__name__)
                logger.critical(f"Unhandled exception: {ex}", exc_info=True)
                show_error(ui_text('error_076', ex=ex))
            finally:
                if capture_failure is not None or capture_unverified:
                    capture_recovery_index = starting_index + (game.captures_saved if game is not None else 0)
                auto_capture_state = (
                    "paused" if alt_q_pressed.is_set() or capture_failure is not None or capture_unverified
                    else "idle"
                )
                update_return_warning()
                if (
                    game is not None
                    and starting_index is not None
                    and (game.captures_saved > 0 or capture_unverified)
                    and (game.stop_requested or not return_to_title)
                    and (
                        output,
                        weapon_dropdown.value, element_dropdown.value,
                        None,
                    ) == (output, weapon, element, character)
                ):
                    resume_index_input.value = str(starting_index + game.captures_saved)
                if capture_recovery_index is not None:
                    resume_index_input.value = str(capture_recovery_index)
                run_button.text = ui_text('button_021') if auto_capture_state == "paused" else ui_text('button_016')
                run_button.icon = ft.Icons.PLAY_ARROW
                run_button.style.bgcolor = ft.Colors.PRIMARY
                run_button.disabled = return_failure is not None
                return_title_button.disabled = return_failure is not None or auto_capture_state != "paused"
                manual_capture_button.disabled = return_failure is not None or capture_unverified
                open_processing_button.disabled = False
                resume_index_input.disabled = False
                reroll_delay_input.disabled = False
                profile_selector.disabled = False
                output_path.disabled = False
                folder_picker_button.disabled = False
                work_lock.release()
                page.update()

        thread = threading.Thread(target=run_game, daemon=True)
        thread.start()

    run_button.on_click = on_run_click

    def on_return_title_click(e):
        nonlocal auto_capture_state
        if return_title_button.disabled or return_failure is not None:
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_077'))
            return
        locked_controls = [
            run_button, manual_capture_button, return_title_button, open_processing_button,
            profile_selector, output_path, folder_picker_button,
        ]
        for control in locked_controls:
            control.disabled = True
        return_title_button.text = ui_text('button_022')
        auto_capture_state = "returning"
        update_return_warning()
        page.update()

        def return_to_title():
            try:
                inputs = InputManager()
                inputs.focus_window(required=True)
                inputs.return_to_title()
                clear_temporary_iterator()
                show_status(ui_text('warning_005'))
            except Exception as ex:
                if not isinstance(ex, ReturnToTitleError):
                    save_error_screenshot("manual_return_to_title")
                logging.getLogger(__name__).exception("Return to title failed")
                show_return_warning(ex)
            finally:
                return_title_button.text = ui_text('button_023')
                for control in locked_controls:
                    control.disabled = False
                return_title_button.disabled = True
                run_button.disabled = return_failure is not None
                manual_capture_button.disabled = return_failure is not None
                work_lock.release()
                page.update()

        threading.Thread(target=return_to_title, daemon=True).start()

    return_title_button = ft.ElevatedButton(
        ui_text('button_023'), icon=ft.Icons.LOGOUT, on_click=on_return_title_click,
        disabled=True, expand=True,
        tooltip=ui_text('tooltip_020', **{'STOP_KEY.title()': STOP_KEY.title()}),
    )

    def on_manual_capture_click(e):
        if return_failure is not None:
            return
        try:
            output, weapon, element, _ = selected_capture_location()
            index_text = (resume_index_input.value or "").strip()
            index = int(index_text if index_text else (confirmed_count_input.value or "0"))
            if index < 1:
                raise ValueError(ui_text('error_078'))
            prefix = profile_capture_prefix(output.name, weapon, element)
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_251'))
            return
        locked_controls = [
            run_button, manual_capture_button, open_processing_button, profile_selector,
            output_path, folder_picker_button,
            weapon_dropdown, element_dropdown, resume_index_input, reroll_delay_input,
        ]
        return_title_was_disabled = return_title_button.disabled
        for control in locked_controls:
            control.disabled = True
        return_title_button.disabled = True
        manual_capture_button.text = ui_text('button_024')
        page.update()

        def capture_current_result():
            try:
                InputManager().focus_window(required=True)
                image = ScreenReader().get_skill_area_image()
                if image.size <= 3:
                    raise ValueError(ui_text('error_079'))
                folder = capture_folder(output, weapon, element)
                folder.mkdir(parents=True, exist_ok=True)
                path = save_capture(folder, index, image, filename_prefix=prefix)
                resume_index_input.value = str(index + 1)
                show_status(ui_text('status_022', **{'path.name': path.name}, **{'index + 1': index + 1}))
            except Exception as ex:
                save_error_screenshot("manual_capture")
                logging.getLogger(__name__).exception("Manual capture failed")
                show_error(ui_text('error_080', ex=ex))
            finally:
                manual_capture_button.text = ui_text('button_025')
                for control in locked_controls:
                    control.disabled = False
                return_title_button.disabled = return_title_was_disabled
                work_lock.release()
                page.update()

        threading.Thread(target=capture_current_result, daemon=True).start()

    manual_capture_button = ft.ElevatedButton(
        ui_text('button_025'), icon=ft.Icons.CAMERA_ALT, on_click=on_manual_capture_click,
        tooltip=ui_text('tooltip_021'),
        expand=True,
    )

    def review_uncertain_capture(path: Path, texts: list[str]) -> tuple[str, str] | None:
        finished = threading.Event()
        selection: list[tuple[str, str]] = []
        similarity_labels = []
        for index, (label, skills) in enumerate((
            ("Primary", SERIES_SKILLS), ("Secondary", GROUP_SKILLS),
        )):
            text = texts[index] if index < len(texts) else ""
            match, score = closest_skill(text, skills)
            similarity_labels.append(
                ui_text('text_071', label=label, score=score, match=match) if match is not None
                else ui_text('text_072', label=label)
            )
        primary = ft.Dropdown(
            label=ui_text('label_033'),
            tooltip=ui_text('tooltip_022'),
            options=[ft.dropdown.Option(skill) for skill in SERIES_SKILLS],
            value=suggest_skill(texts[0], SERIES_SKILLS) if texts else None,
        )
        secondary = ft.Dropdown(
            label=ui_text('label_034'),
            tooltip=ui_text('tooltip_023'),
            options=[ft.dropdown.Option(skill) for skill in GROUP_SKILLS],
            value=suggest_skill(texts[1], GROUP_SKILLS) if len(texts) > 1 else None,
        )
        validation = ft.Text("", color=ft.Colors.RED)

        def finish(e):
            page.close(dialog)
            finished.set()

        def confirm(e):
            if primary.value not in SERIES_SKILLS or secondary.value not in GROUP_SKILLS:
                validation.value = ui_text('text_073')
                page.update()
                return
            selection.append((primary.value, secondary.value))
            finish(e)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_006', **{'path.name': path.name})),
            content=ft.Container(
                width=560,
                content=ft.Column(
                    [
                        ft.Image(
                            src_base64=base64.b64encode(path.read_bytes()).decode("ascii"),
                            width=540,
                            fit=ft.ImageFit.CONTAIN,
                        ),
                        ft.Text(ui_text('text_075', texts=texts), selectable=True),
                        ft.Text(
                            ui_text('text_076') + ui_join("\n    ", similarity_labels),
                            selectable=True,
                            tooltip=ui_text('tooltip_024'),
                        ),
                        ft.Text(
                            ui_text('text_077'),
                            size=12,
                        ),
                        primary,
                        secondary,
                        validation,
                    ],
                    tight=True,
                    scroll=ft.ScrollMode.AUTO,
                ),
            ),
            actions=[
                ft.TextButton(ui_text('button_026'), on_click=finish),
                ft.ElevatedButton(ui_text('button_027'), on_click=confirm),
            ],
            on_dismiss=lambda e: finished.set(),
        )
        page.open(dialog)
        finished.wait()
        return selection[0] if selection else None

    def choose_library_picture(current: SkillPicture, candidate: SkillPicture) -> bool:
        finished = threading.Event()
        chosen: list[bool] = []

        def describe(picture: SkillPicture) -> str:
            if picture.score is None:
                return ui_text('text_078')
            return (
                ui_text('text_079', **{'picture.score': picture.score}, **{'picture.primary_score': picture.primary_score}, **{'picture.secondary_score': picture.secondary_score})
            )

        def column(heading: str, picture: SkillPicture) -> ft.Column:
            return ft.Column(
                [
                    ft.Text(heading, weight=ft.FontWeight.BOLD),
                    ft.Image(
                        src_base64=base64.b64encode(picture.png).decode("ascii"),
                        width=420, fit=ft.ImageFit.CONTAIN,
                    ),
                    ft.Text(describe(picture), size=12),
                    ft.Text(ui_text('text_080', **{'picture.source.upper()': picture.source.upper()}, **{'picture.origin': picture.origin}), size=12, color=ft.Colors.GREY_400),
                ],
                tight=True,
                width=430,
            )

        def finish(use_new: bool):
            chosen.append(use_new)
            page.close(dialog)
            finished.set()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_007', **{'current.primary': current.primary}, **{'current.secondary': current.secondary})),
            content=ft.Column(
                [
                    ft.Text(
                        ui_text('text_081')
                    ),
                    ft.Row(
                        [column(ui_text('text_082'), current), column(ui_text('text_083'), candidate)],
                        spacing=20,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                ],
                tight=True,
                width=880,
            ),
            actions=[
                ft.TextButton(ui_text('button_028'), on_click=lambda _: finish(False)),
                ft.ElevatedButton(ui_text('button_029'), on_click=lambda _: finish(True)),
            ],
            on_dismiss=lambda _: finished.set(),
        )
        page.open(dialog)
        finished.wait()
        return bool(chosen and chosen[0])

    def offer_capture_cleanup(output: Path):
        plan = plan_capture_cleanup(output)
        if not plan.eligible and not plan.kept:
            show_status(ui_text('status_023', **{'output.name': output.name}), ft.Colors.AMBER)
            return
        finished = threading.Event()
        remove = []
        captures: list = []
        verification = ft.Text(
            ui_text('text_084'),
            color=ft.Colors.AMBER,
        )
        delete_button = ft.ElevatedButton(ui_text('button_030'), disabled=True)

        def summary(current) -> str:
            counts: dict[tuple[str, str], int] = {}
            for capture in current.eligible:
                counts[(capture.weapon, capture.element)] = counts.get((capture.weapon, capture.element), 0) + 1
            lines = [ui_text('text_085', weapon=weapon, element=element, count=count) for (weapon, element), count in sorted(counts.items())]
            if current.kept:
                lines.append(ui_text('text_086', **{'len(current.kept)': len(current.kept)}))
                lines.extend(
                    ui_text('text_087', **{'path.parent.parent.name': path.parent.parent.name}, **{'path.parent.name': path.parent.name}, **{'path.name': path.name}, reason=reason)
                    for path, reason in current.kept[:8]
                )
                if len(current.kept) > 8:
                    lines.append(ui_text('text_088', **{'len(current.kept) - 8': len(current.kept) - 8}))
            return ui_join("\n", lines)

        def verify(e):
            captures.clear()
            delete_button.disabled = True
            try:
                current = plan_capture_cleanup(output)
                if not current.eligible:
                    raise ValueError(ui_text('error_081'))
                captures.extend(current.eligible)
                verification.value = (
                    ui_text('text_089', **{'len(captures)': len(captures)}, **{'summary(current)': summary(current)})
                )
                verification.color = ft.Colors.GREEN
                delete_button.disabled = False
            except (OSError, ValueError) as ex:
                logging.getLogger(__name__).exception("PNG cleanup verification failed")
                verification.value = ui_text('error_082', ex=ex)
                verification.color = ft.Colors.RED
            page.update()

        def finish(delete=False):
            if delete and delete_button.disabled:
                return
            if delete:
                remove.append(True)
            page.close(dialog)
            finished.set()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_008')),
            content=ft.Column(
                [
                    ft.Text(
                        ui_text('warning_006', **{'len(plan.eligible)': len(plan.eligible)}, **{'output.name': output.name}, **{'summary(plan)': summary(plan)})
                    ),
                    verification,
                ], tight=True, width=620, scroll=ft.ScrollMode.AUTO,
            ),
            actions=[
                ft.TextButton(ui_text('button_014'), on_click=lambda _: finish()),
                ft.TextButton(ui_text('button_031'), on_click=verify),
                delete_button,
            ],
            on_dismiss=lambda _: finished.set(),
        )
        delete_button.on_click = lambda _: finish(True)
        page.open(dialog)
        finished.wait()
        if remove:
            still_eligible = set(find_archived_captures(output))
            deleted = cleanup_archived_captures([c for c in captures if c in still_eligible])
            kept = len(plan_capture_cleanup(output).kept)
            show_status(
                ui_text('status_024', deleted=deleted, kept=kept)
            )
        else:
            show_status(ui_text('status_025'))
    def on_cleanup_click(e):
        try:
            output = selected_profile_output()
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_083'))
            return
        locked = [
            profile_selector, output_path, folder_picker_button,
            profile_cleanup_button, open_processing_button, report_button,
            generate_report_button, master_parquet_button, run_button, manual_capture_button,
            weapon_dropdown, element_dropdown,
        ]
        for control in locked:
            control.disabled = True
        page.update()

        def run_cleanup():
            try:
                offer_capture_cleanup(output)
            except (OSError, ValueError, RuntimeError) as ex:
                logging.getLogger(__name__).exception("Could not clean up captures")
                show_error(ui_text('error_084', ex=ex))
            finally:
                for control in locked:
                    control.disabled = False
                work_lock.release()
                page.update()

        threading.Thread(target=run_cleanup, daemon=True).start()

    profile_cleanup_button = ft.TextButton(
        ui_text('button_032'), on_click=on_cleanup_click,
        tooltip=ui_text('tooltip_025'),
    )

    open_processing_button = ft.ElevatedButton(
        ui_text('button_033'), icon=ft.Icons.IMAGE_SEARCH,
        on_click=lambda _: page.go("/process"),
        tooltip=ui_text('tooltip_026'),
        expand=True,
    )

    manual_index = 1
    auto_switch = ft.Switch(label=ui_text('label_035'), value=True)
    manual_index_label = ft.Text(weight=ft.FontWeight.BOLD)
    manual_entry_status = ft.Text(size=12)
    manual_primary = ft.Dropdown(
        label=ui_text('label_036'), options=[ft.dropdown.Option(skill) for skill in SERIES_SKILLS], expand=True,
    )
    manual_secondary = ft.Dropdown(
        label=ui_text('label_037'), options=[ft.dropdown.Option(skill) for skill in GROUP_SKILLS], expand=True,
    )

    def manual_results() -> WeaponResults:
        output, weapon, element, _ = selected_capture_location()
        return WeaponResults(output, output.name, weapon, element)

    def load_manual_index():
        manual_index_label.value = ui_text('label_038', manual_index=manual_index)
        previous_index_button.disabled = manual_index == 1
        manual_primary.value = manual_secondary.value = None
        save_manual_button.disabled = True
        save_manual_button.text = ui_text('button_034')
        manual_entry_status.color = None
        if not profile_selector.value:
            manual_entry_status.value = ui_text('status_026')
            return
        try:
            existing = manual_results().result_at(manual_index)
        except (OSError, ValueError) as ex:
            manual_entry_status.value = ui_text('error_085', ex=ex)
            manual_entry_status.color = ft.Colors.RED
            return
        save_manual_button.disabled = False
        if existing is None:
            manual_entry_status.value = ui_text('status_027')
        else:
            manual_primary.value, manual_secondary.value = existing["primary"], existing["secondary"]
            save_manual_button.text = ui_text('button_035')
            manual_entry_status.value = ui_text('status_028')

    def reset_manual_index():
        nonlocal manual_index
        if auto_switch.value:
            return
        if pending_iterator is not None and pending_profile == iterator_profile():
            manual_index = max(1, pending_iterator[1])
        else:
            manual_index = max(1, int(confirmed_count_input.value or "0"))
        load_manual_index()

    def move_manual_index(step: int):
        nonlocal manual_index
        if auto_switch.value or work_lock.locked():
            return
        manual_index = max(1, manual_index + step)
        load_manual_index()
        page.update()

    def save_manual_result(_):
        primary, secondary = manual_primary.value, manual_secondary.value
        if auto_switch.value or save_manual_button.disabled:
            return
        if primary is None or secondary is None or primary not in SERIES_SKILLS or secondary not in GROUP_SKILLS:
            show_error(ui_text('error_086'))
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_251'))
            return
        try:
            results = manual_results()
            tracked_position = (
                pending_iterator[1]
                if pending_iterator is not None and pending_profile == iterator_profile()
                else manual_index
            )
            saved_position = max(manual_index, tracked_position)
            next_index = max(
                saved_position + 1, int(resume_index_input.value or "0"),
            )
            results.set_manual_result(manual_index, primary, secondary)
            results.save()
            resume_index_input.value = str(next_index)
            track_reroll(int(confirmed_count_input.value or "0"), saved_position - 1)
            update_known_progress()
            save_manual_button.text = ui_text('button_035')
            manual_entry_status.value = ui_text('status_029', manual_index=manual_index)
            manual_entry_status.color = ft.Colors.GREEN
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_087', ex=ex))
        finally:
            work_lock.release()
        page.update()

    previous_index_button = ft.OutlinedButton(
        ui_text("button_070"), tooltip=ui_text('tooltip_027'), on_click=lambda _: move_manual_index(-1),
    )
    save_manual_button = ft.ElevatedButton(ui_text('button_034'), on_click=save_manual_result)
    manual_entry = ft.Column([
        ft.Text(ui_text('text_090')),
        ft.Row([
            previous_index_button, manual_index_label,
            ft.OutlinedButton(ui_text("button_071"), tooltip=ui_text('tooltip_028'), on_click=lambda _: move_manual_index(1)),
        ]),
        ft.Row([manual_primary, manual_secondary]),
        save_manual_button,
        manual_entry_status,
    ], visible=False, spacing=12)

    def switch_capture_mode(_):
        if work_lock.locked():
            auto_switch.value = not manual_entry.visible
            show_error(ui_text('error_088'))
        else:
            manual_entry.visible = not auto_switch.value
            for control in (ocr_setup, auto_capture_row, manual_capture_button, processing_section):
                control.visible = not manual_entry.visible
            update_known_progress()
            reset_manual_index()
        page.update()

    auto_switch.on_change = switch_capture_mode

    # Build layout

    ocr_setup = ft.Column([
        ft.Row([max_attempts_input, reroll_delay_input], spacing=10),
        ft.Divider(height=1),
        ft.Text(
            ui_text('text_091'),
            size=12, color=ft.Colors.GREY_500,
        ),
        resume_index_input,
        return_title_checkbox,
    ], spacing=15)

    # Capture setup
    options_section_content = ft.Container(
        content=ft.Column(
            [
                ft.Text(
                    ui_text('text_092'),
                    size=14,
                    weight=ft.FontWeight.BOLD,
                    color=ft.Colors.PRIMARY,
                ),
                selection_row,
                auto_switch,
                confirmed_count_row,
                ocr_setup,
                manual_entry,
            ],
            spacing=15,
        ),
        padding=20,
    )

    options_section = ft.Card(
        content=options_section_content,
        elevation=2,
    )

    processing_section = open_processing_button

    # Description section
    description_container = ft.Container(
        content=ft.Markdown(
            ui_text('help_001'),
            selectable=True,
            extension_set=ft.MarkdownExtensionSet.GITHUB_FLAVORED,
            on_tap_link=lambda e: page.launch_url(e.data),
        ),
        padding=15,
        border=ft.border.all(1, ft.Colors.GREY_700),
        border_radius=10,
        visible=False,
    )

    def toggle_help(e):
        description_container.visible = not description_container.visible
        help_button.icon = (
            ft.Icons.HELP if description_container.visible else ft.Icons.HELP_OUTLINE
        )
        help_button.tooltip = (
            ui_text('text_093') if description_container.visible
            else ui_text('text_094')
        )
        page.update()

    help_button = ft.TextButton(
        ui_text('button_036'),
        icon=ft.Icons.HELP_OUTLINE,
        tooltip=ui_text('text_094'),
        on_click=toggle_help,
    )

    auto_capture_row = ft.Row([run_button], alignment=ft.MainAxisAlignment.CENTER)
    # Use ListView to support scrolling and padding together
    list_view = ft.ListView(
        controls=[
            ft.Row([help_button], alignment=ft.MainAxisAlignment.END),
            description_container,
            options_section,
            ft.Divider(height=20, color="transparent"),
            known_details_section,
            auto_capture_row,
            ft.Divider(height=10, color="transparent"),
            ft.Row([manual_capture_button, return_title_button], spacing=20),
            ft.Divider(height=30, color="transparent"),
            processing_section,
            ft.Divider(height=50, color="transparent"),
        ],
        spacing=0,
        padding=30,
        expand=True,
    )

    reroll_header_bgcolor = "surfaceVariant"
    reroll_tabs = ft.Row([
        ft.Container(
            content=ft.Text(
                ui_text('text_095'),
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.WHITE,
                semantics_label=ui_text('text_096'),
            ),
            alignment=ft.alignment.center,
            bgcolor=reroll_header_bgcolor,
            border=ft.border.only(bottom=ft.BorderSide(3, ft.Colors.PRIMARY)),
            height=48,
            expand=True,
        ),
        ft.Container(
            content=ft.TextButton(ui_text('button_037'), disabled=True),
            tooltip=ui_text('tooltip_029'),
            alignment=ft.alignment.center,
            border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.GREY_700)),
            height=48,
            expand=True,
        ),
    ], spacing=0)

    main_container = ft.Container(
        content=ft.Column([reroll_tabs, list_view], spacing=0),
        width=600,
        padding=20,
        alignment=ft.alignment.top_center,
    )

    page.padding = 0

    # --- Saved Weapon Search ---
    search_return_route = "/"
    search_root: Path | None = None
    search_weapon_dropdown = ft.Dropdown(
        hint_text=ui_text('label_022'),
        hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        tooltip=ui_text('tooltip_030'),
        options=[],
        expand=True,
        border_color=ft.Colors.GREY_500,
    )
    search_element_dropdown = ft.Dropdown(
        hint_text=ui_text('label_023'),
        hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        tooltip=ui_text('tooltip_031'),
        options=[],
        disabled=True,
        expand=True,
        border_color=ft.Colors.GREY_500,
    )
    search_target_rows = ft.Column(spacing=10)
    search_target_fields: list[tuple[ft.Dropdown, ft.Dropdown]] = []
    search_results = ft.Column(spacing=10)
    search_status = ft.Text(
        ui_text('status_030'),
        color=ft.Colors.GREY_500,
    )
    search_scopes: set[tuple[str, str]] = set()

    def clear_search_results(e=None):
        search_results.controls.clear()
        search_status.value = "Search saved results for an exact primary and/or secondary skill combination."
        search_status.color = ft.Colors.GREY_500
        if e is not None:
            page.update()

    def update_search_elements(e=None):
        weapon = search_weapon_dropdown.value
        available = {
            element for weapon_name, element in search_scopes
            if weapon == weapon_name
        }
        search_element_dropdown.options = [
            element_option(element) for element in ELEMENTS if element in available
        ]
        search_element_dropdown.disabled = not available
        if (
            not weapon
            or search_element_dropdown.value not in available
        ):
            search_element_dropdown.value = None
        clear_search_results()
        page.update()

    def refresh_search_scopes(e=None):
        search_scopes.clear()
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            profile = ProfileStore(root).get(profile_selector.value)
            search_scopes.update(available_profile_scopes(profile.output_dir(root), profile.folder))
        except (OSError, ValueError) as ex:
            search_weapon_dropdown.options = []
            search_weapon_dropdown.value = None
            update_search_elements()
            show_error(ui_text('error_089', ex=ex))
            return
        available = {weapon for weapon, _ in search_scopes}
        search_weapon_dropdown.options = [
            weapon_option(weapon) for weapon in WEAPONS if weapon in available
        ]
        if search_weapon_dropdown.value not in available:
            search_weapon_dropdown.value = None
            search_element_dropdown.value = None
        update_search_elements()

    def clear_search_weapon(e=None):
        search_weapon_dropdown.value = None
        update_search_elements()

    def clear_search_element(e=None):
        search_element_dropdown.value = None
        clear_search_results()
        page.update()

    search_weapon_dropdown.on_change = update_search_elements
    search_element_dropdown.on_change = clear_search_results
    def refresh_search_profiles(e=None):
        refresh_search_scopes(e)

    def add_search_target(e=None):
        primary = ft.Dropdown(
            hint_text=ui_text('label_033'),
            tooltip=ui_text('tooltip_032'),
            options=[ft.dropdown.Option(skill) for skill in SERIES_SKILLS],
            expand=True,
            border_color=ft.Colors.GREY_500,
            hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        )
        secondary = ft.Dropdown(
            hint_text=ui_text('label_034'),
            tooltip=ui_text('tooltip_033'),
            options=[ft.dropdown.Option(skill) for skill in GROUP_SKILLS],
            expand=True,
            border_color=ft.Colors.GREY_500,
            hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        )
        row = ft.Row([primary, secondary], spacing=10)
        search_target_fields.append((primary, secondary))
        search_target_rows.controls.append(row)
        page.update()

    def preview_search_result(
        profile_output: Path, key: str, record: dict, weapon: str, element: str,
    ):
        index = record["index"]
        try:
            preview = read_capture_image(
                profile_output, key, record["sha256"], record["primary"], record["secondary"],
            )
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_090', index=index, ex=ex))
            return

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(
                ui_text('title_009', index=index, weapon=weapon, element=element)
            ),
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Image(
                            src_base64=base64.b64encode(preview.png).decode("ascii"),
                            fit=ft.ImageFit.CONTAIN,
                            expand=True,
                        ),
                        *([] if preview.exact else [ft.Text(
                            ui_text('text_097', **{"record['primary']": record['primary']}, **{"record['secondary']": record['secondary']}),
                            color=ft.Colors.AMBER,
                        )]),
                    ],
                    tight=True,
                ),
                width=650,
                height=500,
            ),
            actions=[ft.TextButton(ui_text('button_038'), on_click=lambda _: page.close(dialog))],
        )
        page.open(dialog)

    targeted_list_lock = threading.Lock()

    def add_targeted_weapon(
        profile_output: Path, profile_code: str, weapon: str, element: str,
        key: str, record: SkillResult,
    ):
        try:
            with targeted_list_lock:
                added = TargetedWeaponList(profile_output, profile_code).add(
                    weapon, element, key, record,
                )
        except (OSError, ValueError) as ex:
            logging.getLogger(__name__).exception("Could not save targeted weapon")
            show_error(ui_text('error_091', ex=ex))
            return
        show_status(
            ui_text('status_031', **{"record['index']": record['index']}, weapon=weapon, element=element)
            + (ui_text('status_032') if added else ui_text('status_033'))
        )

    def on_find_weapons(e):
        search_results.controls.clear()
        try:
            weapon, element = search_weapon_dropdown.value, search_element_dropdown.value
            weapons = WEAPONS if not weapon else [weapon]
            elements = ELEMENTS if not element else [element]
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            profile = ProfileStore(root).get(profile_selector.value)
            profile_output = profile.output_dir(root)
            targets = [
                (primary.value or "", secondary.value or "")
                for primary, secondary in search_target_fields
                if primary.value or secondary.value
            ]
            matches = [
                (weapon_name, element_name, key, record)
                for weapon_name in weapons for element_name in elements
                for key, record in WeaponResults(
                    profile_output, profile.folder, weapon_name, element_name,
                ).find_combinations(targets)
            ]
            matches.sort(key=lambda match: (match[3]["index"], match[0], match[1]))
        except (OSError, ValueError) as ex:
            search_status.value = str(ex)
            search_status.color = ft.Colors.RED
            show_error(str(ex))
            page.update()
            return

        if not matches:
            search_status.value = ui_text('status_034')
            search_status.color = ft.Colors.GREY_500
            search_results.controls.append(
                ft.Container(
                    content=ft.Text(ui_text('text_098'), color=ft.Colors.GREY_500),
                    alignment=ft.alignment.center,
                    padding=20,
                )
            )
        else:
            search_status.value = ui_text('status_035', **{'len(matches)': len(matches)})
            search_status.color = ft.Colors.GREEN
            for weapon, element, key, record in matches:
                search_results.controls.append(
                    ft.Card(
                        content=ft.Container(
                            content=ft.Column(
                                [
                                    ft.Column(
                                        [
                                            ft.Text(
                                                ui_text('text_099', **{"record['index']": record['index']}),
                                                size=18,
                                                weight=ft.FontWeight.BOLD,
                                                color=ft.Colors.AMBER,
                                            ),
                                            ft.Text(
                                                ui_text('text_100', **{"record['primary']": record['primary']}, **{"record['secondary']": record['secondary']}),
                                                selectable=True,
                                            ),
                                            ft.Row(
                                                [
                                                    *scope_icons(weapon, element),
                                                    ft.Text(
                                                        ui_text('label_029', weapon=weapon, element=element),
                                                        selectable=True, expand=True,
                                                    ),
                                                ],
                                                spacing=6,
                                            ),
                                        ],
                                    ),
                                    ft.Row(
                                        [
                                            ft.ElevatedButton(
                                                ui_text('button_039'),
                                                icon=ft.Icons.PLAYLIST_ADD,
                                                tooltip=ui_text('tooltip_034'),
                                                on_click=lambda _, path=profile_output, code=profile.folder,
                                                weapon_name=weapon, element_name=element, match_key=key,
                                                result=record: add_targeted_weapon(
                                                    path, code, weapon_name, element_name, match_key, result,
                                                ),
                                            ),
                                            ft.ElevatedButton(
                                                ui_text('button_040'),
                                                icon=ft.Icons.IMAGE_SEARCH,
                                                on_click=lambda _, path=profile_output, match_key=key,
                                                result=record, weapon_name=weapon,
                                                element_name=element: preview_search_result(
                                                    path, match_key, result, weapon_name, element_name,
                                                ),
                                            ),
                                        ],
                                        alignment=ft.MainAxisAlignment.END,
                                    ),
                                ],
                            ),
                            padding=15,
                        ),
                        margin=ft.margin.only(bottom=8),
                    )
                )
        page.update()

    def open_search(return_route: str):
        nonlocal search_return_route
        search_return_route = return_route
        page.go("/search")

    add_search_target()
    search_find_button = ft.ElevatedButton(
        ui_text('button_041'),
        icon=ft.Icons.SEARCH,
        on_click=on_find_weapons,
        tooltip=ui_text('tooltip_035'),
    )
    add_search_target_button = ft.TextButton(
        ui_text('button_042'),
        icon=ft.Icons.ADD,
        on_click=add_search_target,
    )

    def search_view():
        return ft.View(
            "/search",
            [
                ft.AppBar(
                    title=ft.Text(ui_text('title_010')),
                    center_title=True,
                    bgcolor="surfaceVariant",
                    leading=ft.IconButton(
                        ft.Icons.ARROW_BACK,
                        tooltip=ui_text('tooltip_036'),
                        on_click=lambda _: page.go(search_return_route),
                    ),
                ),
                ft.Container(
                    content=ft.ListView(
                        controls=[
                            ft.Text(
                                ui_text('text_101'),
                                color=ft.Colors.GREY_500,
                            ),
                            ft.Row(
                                [
                                    ft.Row([
                                        search_weapon_dropdown,
                                        ft.IconButton(ft.Icons.CLEAR, tooltip=ui_text('tooltip_037'),
                                                      on_click=clear_search_weapon),
                                    ], expand=True, spacing=0),
                                    ft.Row([
                                        search_element_dropdown,
                                        ft.IconButton(ft.Icons.CLEAR, tooltip=ui_text('tooltip_038'),
                                                      on_click=clear_search_element),
                                    ], expand=True, spacing=0),
                                ],
                                spacing=10,
                            ),
                            ft.Text(
                                ui_text('text_102'),
                                size=16,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.PRIMARY,
                            ),
                            search_target_rows,
                            add_search_target_button,
                            search_find_button,
                            search_status,
                            search_results,
                        ],
                        spacing=15,
                        padding=20,
                    ),
                    width=760,
                    expand=True,
                    alignment=ft.alignment.top_center,
                ),
            ],
            padding=0,
        )

    refresh_search_profiles()

    pending_scope: Path | None = None
    pending_checks: dict[tuple[str, str], ft.Checkbox] = {}
    pending_list = ft.Column(spacing=4)

    def update_process_button(_=None):
        report_button.disabled = not any(check.value for check in pending_checks.values())
        page.update()

    def refresh_pending_captures():
        nonlocal pending_scope
        previous = {group: check.value for group, check in pending_checks.items()}
        pending_checks.clear()
        pending_list.controls.clear()
        report_button.disabled = True
        if not profile_selector.value:
            pending_scope = None
            pending_list.controls.append(ft.Text(ui_text('text_103')))
            return
        try:
            folder = selected_profile_output()
            counts = pending_profile_captures(folder)
        except (OSError, ValueError) as ex:
            pending_scope = None
            pending_list.controls.append(ft.Text(ui_text('error_092', ex=ex), color=ft.Colors.RED))
            return
        if folder != pending_scope:
            previous.clear()
        pending_scope = folder
        for (weapon, element), count in counts.items():
            group = (weapon, element)
            pending_checks[group] = ft.Checkbox(
                label=ui_text('label_039', weapon=weapon, element=element, count=count),
                value=previous.get(group, True),
                on_change=update_process_button,
                expand=True,
            )
        pending_list.controls.extend(
            ft.Row([*scope_icons(weapon, element), check], spacing=6)
            for (weapon, element), check in pending_checks.items()
        )
        if not pending_checks:
            pending_list.controls.append(ft.Text(ui_text('text_104')))
        report_button.disabled = not any(check.value for check in pending_checks.values())

    def offer_result_archive(folder: Path, candidates: dict[Path, bytes]):
        def archive(_):
            if not work_lock.acquire(blocking=False):
                show_error(ui_text('error_250'))
                return
            try:
                page.close(dialog)
                archived, kept = archive_compacted_results(folder, candidates)
                message = ui_text('text_105', archived=archived)
                if kept:
                    message += ui_text('error_093', kept=kept)
                show_status(message, ft.Colors.AMBER if kept else ft.Colors.GREEN)
            except (OSError, ValueError) as ex:
                show_error(ui_text('error_094', ex=ex))
            finally:
                work_lock.release()
                page.update()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_011')),
            content=ft.Text(
                ui_text('text_106', **{'folder.name': folder.name}, **{'len(candidates)': len(candidates)})
            ),
            actions=[
                ft.TextButton(ui_text('button_043'), on_click=lambda _: page.close(dialog)),
                ft.ElevatedButton(ui_text('button_044'), on_click=archive),
            ],
        )
        page.open(dialog)
        page.update()

    def offer_master_update(update: MasterUpdate, profile_code: str):
        def save(_):
            if not work_lock.acquire(blocking=False):
                show_error(ui_text('error_250'))
                return
            try:
                page.close(dialog)
                update.apply()
                master_finder_status.visible = False
                report_status.value = ui_text('status_036', **{'update.added': update.added}, **{'update.path.name': update.path.name})
                show_status(ui_text('status_037'))
            except (OSError, ValueError, RuntimeError) as ex:
                logging.getLogger(__name__).exception("Could not update the master ledger")
                report_status.value = ui_text('error_095', ex=ex)
                show_error(report_status.value)
            finally:
                work_lock.release()
                page.update()

        assert update.alignment is not None
        shift = (
            ui_text('text_107', **{'update.shift': update.shift})
            if update.shift else ""
        )
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_012')),
            content=ft.Text(
                ui_text('text_108', profile_code=profile_code, **{'update.alignment.columns': update.alignment.columns}, **{'update.added': update.added}, **{'update.alignment.disagreements': update.alignment.disagreements}, shift=shift)
            ),
            actions=[
                ft.TextButton(ui_text('button_014'), on_click=lambda _: page.close(dialog)),
                ft.ElevatedButton(ui_text('button_045'), on_click=save),
            ],
        )
        page.open(dialog)
        page.update()

    def on_profile_report(e, *, export=None):
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            profile = ProfileStore(root).get(profile_selector.value)
            migrate_profile(root, profile)
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return
        selected_groups = {group for group, check in pending_checks.items() if check.value}
        if export is None and (pending_scope != profile.output_dir(root) or not selected_groups):
            show_error(ui_text('error_096'))
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_250'))
            return
        locked = [
            report_button, generate_report_button, master_parquet_button, profile_cleanup_button,
            profile_selector, output_path, folder_picker_button,
            submit_master_button, master_folder_input, link_master_button,
            *pending_checks.values(),
        ]
        for control in locked:
            control.disabled = True
        report_progress.visible = True
        report_bar.value = 0.0
        report_bar.color = ft.Colors.PRIMARY
        report_status.value = ui_text('status_038')
        page.update()
        last_update = 0.0

        def progress(value: float, message: str):
            nonlocal last_update
            report_bar.value = value
            report_status.value = ui_text('status_039', value=value, message=message)
            now = monotonic()
            if now - last_update >= 0.1 or value in (0.95, 1.0) or "Waiting for OCR review:" in message:
                last_update = now
                page.update()

        def run_report():
            folder = profile.output_dir(root)
            compacted = {}
            update = None
            try:
                if export == "link":
                    progress(0.3, ui_text('text_109'))
                    update = preview_master_update(folder, MASTER_LEDGER_PATH)
                    if update.status == "linked":
                        message = (
                            ui_text('text_110', **{'update.added': update.added})
                            if update.added else ui_text('text_111')
                        )
                    elif update.status == "review" and update.alignment is not None:
                        message = (
                            ui_text('text_112', **{'update.alignment.columns': update.alignment.columns}, MIN_LINK_COLUMNS=MIN_LINK_COLUMNS)
                        )
                    else:
                        message = {
                            "pending": "Not linked: no matching sequence of six consecutive rolls.",
                            "ambiguous": "Not linked: multiple offsets pass the overlap check.",
                            "conflicting": "Not linked: too many overlapping results disagree.",
                        }[update.status]
                    progress(1.0, message)
                elif export == "submit":
                    store = MasterStore(Path(
                        (master_folder_input.value or "").strip() or root / "master"
                    ))
                    progress(0.3, ui_text('text_113'))
                    profile_parquet = generate_master_parquet(folder)
                    submission = store.submit(profile.id, profile_parquet)
                    compacted = compactable_result_files(folder)
                    progress(1.0, ui_text('text_114', submission=submission))
                    show_status(ui_text('status_040'))
                elif export:
                    generate = generate_master_parquet if export == "parquet" else generate_profile_report
                    path = generate(folder)
                    if export == "parquet":
                        compacted = compactable_result_files(folder)
                    files = ui_text('text_115', **{'path.name': path.name}, **{"path.with_suffix('.csv').name": path.with_suffix('.csv').name}) if export == "parquet" else path.name
                    progress(1.0, ui_text('text_116', files=files))
                    show_status(ui_text('status_041', files=files, **{'path.parent': path.parent}))
                else:
                    imported, skipped = process_profile_captures(
                        profile.output_dir(root),
                        review_uncertain=review_uncertain_capture,
                        on_progress=progress,
                        selected_groups=selected_groups,
                    )
                    show_status(
                        ui_text('status_042', imported=imported, skipped=skipped),
                        ft.Colors.AMBER if skipped else ft.Colors.GREEN,
                    )
            except (OSError, ValueError, RuntimeError) as ex:
                logging.getLogger(__name__).exception("Could not export profile report")
                report_bar.color = ft.Colors.RED
                report_status.value = ui_text('status_043', ex=ex)
                show_error(ui_text('error_097', ex=ex))
            finally:
                for control in locked:
                    control.disabled = False
                try:
                    if export is None:
                        refresh_pending_captures()
                    else:
                        report_button.disabled = not any(check.value for check in pending_checks.values())
                finally:
                    work_lock.release()
                    page.update()
            if compacted:
                offer_result_archive(folder, compacted)
            if update is not None and update.added and page.route == "/process":
                offer_master_update(update, profile.folder)

        threading.Thread(target=run_report, daemon=True).start()

    report_button = ft.ElevatedButton(
        ui_text('button_046'),
        icon=ft.Icons.PLAY_ARROW,
        on_click=on_profile_report,
        tooltip=ui_text('tooltip_039'),
        disabled=True,
    )
    generate_report_button = ft.ElevatedButton(
        ui_text('button_047'), icon=ft.Icons.DOWNLOAD,
        on_click=lambda e: on_profile_report(e, export="csv"),
        tooltip=ui_text('tooltip_040'),
    )
    master_parquet_button = ft.ElevatedButton(
        ui_text('button_048'), icon=ft.Icons.TABLE_VIEW,
        on_click=lambda e: on_profile_report(e, export="parquet"),
        tooltip=ui_text('tooltip_041'),
    )
    master_folder_input = ft.TextField(
        label=ui_text('label_040'), hint_text=ui_text('hint_001'),
        tooltip=ui_text('tooltip_042'),
        expand=True,
    )
    submit_master_button = ft.ElevatedButton(
        ui_text('button_049'), icon=ft.Icons.UPLOAD_FILE,
        on_click=lambda e: on_profile_report(e, export="submit"),
        tooltip=ui_text('tooltip_043'),
    )
    link_master_button = ft.ElevatedButton(
        ui_text('button_050'), icon=ft.Icons.LINK,
        on_click=lambda e: on_profile_report(e, export="link"),
        tooltip=ui_text('tooltip_044'),
    )
    master_section = ft.Card(
        content=ft.Container(
            content=ft.Column([
                ft.Text(ui_text('text_117'), size=18, weight=ft.FontWeight.BOLD),
                ft.Text(
                    ui_text('text_118')
                ),
                master_folder_input,
                ft.Row([master_parquet_button, link_master_button, submit_master_button], spacing=10, wrap=True),
            ], spacing=15),
            padding=20,
        ),
    )
    report_bar = ft.ProgressBar(value=0.0)
    report_status = ft.Text("", selectable=True)
    report_progress = ft.Column([report_bar, report_status], visible=False)
    report_section = ft.Card(
        content=ft.Container(
            content=ft.Column([
                ft.Text(ui_text('text_119'), size=18, weight=ft.FontWeight.BOLD),
                ft.Text(
                    ui_text('text_120')
                ),
                pending_list,
                report_button,
                profile_cleanup_button,
                generate_report_button,
                report_progress,
            ], spacing=15),
            padding=20,
        ),
    )

    finder = None
    finder_context = None
    finder_failed = False
    finder_scopes: list[tuple[str, str]] = []
    finder_results = ft.Column(spacing=10)
    master_finder_status = ft.Text("", selectable=True, visible=False)
    finder_status = ft.Text(ui_text('warning_007'))
    finder_weapon = ft.Dropdown(
        label=ui_text('label_022'), options=[weapon_option(w) for w in WEAPONS],
        value=weapon_dropdown.value, expand=True,
    )
    finder_element = ft.Dropdown(
        label=ui_text('label_023'), options=[element_option(e) for e in ELEMENTS],
        value=element_dropdown.value, expand=True,
    )
    finder_available_scopes: set[tuple[str, str]] = set()

    def update_finder_elements(e=None):
        available = {
            element for weapon, element in finder_available_scopes if weapon == finder_weapon.value
        }
        finder_element.options = [
            element_option(element) for element in ELEMENTS if element in available
        ]
        if finder_element.value not in available:
            finder_element.value = None
        if not finder_element.value:
            finder_results.controls.clear()
        else:
            change_finder_table()
        update_finder_actions()
        page.update()

    def refresh_finder_scopes():
        finder_available_scopes.clear()
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            profile = ProfileStore(root).get(profile_selector.value)
            finder_available_scopes.update(available_profile_scopes(profile.output_dir(root), profile.folder))
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_098', ex=ex))
        available = {weapon for weapon, _ in finder_available_scopes}
        finder_weapon.options = [weapon_option(weapon) for weapon in WEAPONS if weapon in available]
        if finder_weapon.value not in available:
            finder_weapon.value = None
        update_finder_elements()

    def reset_finder(e=None):
        nonlocal finder, finder_context, finder_failed
        finder, finder_context, finder_failed = None, None, False
        finder_scopes.clear()
        master_finder_status.visible = False
        finder_results.controls.clear()
        finder_status.value = ui_text('warning_008')
        finder_capture.disabled = False
        finder_batch_capture.disabled = False
        update_finder_actions()
        page.update()

    def update_finder_actions():
        selected = (finder_weapon.value, finder_element.value) in finder_available_scopes
        finder_capture.disabled = (
            work_lock.locked() or not selected or finder_failed
            or (finder is not None and not finder.candidates)
        )
        finder_batch_capture.disabled = finder_capture.disabled
        scope_matches = finder_context is not None and finder_context[:2] == (
            Path((output_path.value or "").strip() or OUTPUT_DIR), profile_selector.value,
        )
        finder_master.disabled = work_lock.locked() or not (scope_matches and finder_scopes)
        finder_reset.disabled = work_lock.locked() or finder is None
        if not scope_matches:
            master_finder_status.visible = False

    def check_master_ledger(_):
        if finder_master.disabled or work_lock.locked() or finder is None:
            return
        try:
            comparison = finder.compare_master(MASTER_LEDGER_PATH, finder_scopes)
        except (OSError, ValueError) as ex:
            master_finder_status.value = ui_text('error_099', ex=ex)
            master_finder_status.color = ft.Colors.RED
        else:
            count = len(comparison.candidates)
            lines = [ui_text('text_121', count=count, **{'len(comparison.observations)': len(comparison.observations)})]
            for current in comparison.candidates[:20]:
                unknown = comparison.unknown_count(current)
                lines.append(
                    ui_text('text_122', current=current, **{'comparison.starting_count(current)': comparison.starting_count(current)})
                    + (ui_text('text_123', unknown=unknown) if unknown else "")
                )
            if count > 20:
                lines.append(ui_text('text_124', count=count))
            master_finder_status.value = ui_join("\n", lines)
            master_finder_status.color = None
        master_finder_status.visible = True
        page.update()

    def change_finder_table(e=None):
        if e is not None:
            update_finder_actions()
        if finder is None or finder_context is None:
            if e is not None:
                page.update()
            return
        root, profile_id, _, _ = finder_context
        try:
            if (
                Path((output_path.value or "").strip() or OUTPUT_DIR), profile_selector.value,
            ) != (root, profile_id):
                raise ValueError(ui_text('error_100'))
            profile = ProfileStore(root).get(profile_id)
            finder.set_records(WeaponResults(
                profile.output_dir(root), profile.folder, finder_weapon.value, finder_element.value,
            ).records)
            render_finder()
        except (OSError, ValueError) as ex:
            finder_results.controls.clear()
            finder_status.value = str(ex)
            show_error(str(ex))
        page.update()

    finder_weapon.on_change = update_finder_elements
    finder_element.on_change = change_finder_table

    def select_finder_candidate(current):
        nonlocal pending_iterator
        if work_lock.locked() or finder is None or finder_context is None or finder_failed:
            show_error(ui_text('error_101'))
            return
        root, profile_id, _, _ = finder_context
        try:
            if (
                Path((output_path.value or "").strip() or OUTPUT_DIR),
                profile_selector.value,
            ) != finder_context[:2]:
                raise ValueError(ui_text('error_102'))
            start = finder.starting_count(current)
            store = ProfileStore(root)
            store.save_resolved_count(profile_id, start)
            if pending_iterator is not None and pending_profile == iterator_profile():
                pending_iterator = (start, current)
                update_return_warning()
            finder_iterator.value = str(start)
            if profile_selector.value == profile_id and Path(output_path.value or OUTPUT_DIR) == root:
                confirmed_count_input.value = str(start)
                resume_index_input.value = ""
                reset_manual_index()
            show_status(
                ui_text('warning_009', start=start, current=current, **{'len(finder.observations)': len(finder.observations)})
            )
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_103', ex=ex))
        page.update()

    def render_finder():
        finder_results.controls.clear()
        count = len(finder.observations)
        finder_status.value = (
            ui_text('status_044', count=count, **{'len(finder.candidates)': len(finder.candidates)}, **{'finder_weapon.value': finder_weapon.value}, **{'finder_element.value': finder_element.value})
        )
        if not finder.candidates:
            finder_results.controls.append(ft.Text(
                ui_text('warning_010'),
                color=ft.Colors.RED,
            ))
        for current in finder.candidates:
            row = finder.rows.get(current)
            current_text = ui_text('text_125', **{"row['primary']": row['primary']}, **{"row['secondary']": row['secondary']}) if row else "Unknown"
            following = finder.rows.get(current + 1)
            next_text = (
                ui_text('text_126', **{"following['primary']": following['primary']}, **{"following['secondary']": following['secondary']}) if following else "Unknown"
            )
            unknown = finder.unknown_count(current)
            finder_results.controls.append(ft.ElevatedButton(
                ui_text('button_051', current=current, **{'finder.starting_count(current)': finder.starting_count(current)}, current_text=current_text, **{'current + 1': current + 1}, next_text=next_text)
                + (ui_text('button_052', unknown=unknown) if unknown else ""),
                on_click=lambda _, index=current: select_finder_candidate(index),
            ))

    def capture_finder(e, rolls=1):
        nonlocal finder, finder_context, finder_failed
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            profile = ProfileStore(root).get(profile_selector.value)
            if (finder_weapon.value, finder_element.value) not in finder_available_scopes:
                raise ValueError(ui_text('error_104'))
            context = (root, profile.id, finder_weapon.value, finder_element.value)
            if finder_failed:
                raise ValueError(ui_text('error_105'))
            if finder_context is not None and context[:2] != finder_context[:2]:
                raise ValueError(ui_text('error_106'))
            if finder is None:
                finder = PositionFinder(WeaponResults(
                    profile.output_dir(root), profile.folder, finder_weapon.value, finder_element.value,
                ).records)
                finder_context = context
            else:
                finder.set_records(WeaponResults(
                    profile.output_dir(root), profile.folder, context[2], context[3],
                ).records)
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_250'))
            return
        locked = [
            finder_batch_capture, finder_capture, finder_reset, finder_master, finder_weapon, finder_element,
            output_path, folder_picker_button, profile_selector,
        ]
        for control in locked:
            control.disabled = True
        master_finder_status.visible = False
        finder_status.value = ui_text('status_045', rolls=rolls)
        page.update()

        def run_finder():
            nonlocal finder_failed
            try:
                with TemporaryDirectory(prefix="artian-position-") as temp:
                    game = GameLogic(
                        max_attempts=rolls, target_combination=[], stop_on_match=False,
                        return_to_title=False, weapon_name=context[2], weapon_element=context[3],
                        output_dir=Path(temp), capture_start_index=1, profile_suffix=profile.folder,
                        on_reroll_started=lambda: track_reroll(profile.current_confirmed_count),
                    )
                    game.input_manager.focus_window(required=True)
                    game.run()
                    if game.captures_saved == 0:
                        raise RuntimeError(ui_text('error_107'))
                    paths = sorted(
                        capture_folder(Path(temp), context[2], context[3]).glob("*.png"),
                        key=lambda path: int(path.stem.rsplit("_", 1)[1]),
                    )
                    if len(paths) != game.captures_saved:
                        raise RuntimeError(ui_text('error_108'))
                    for path in paths:
                        image = cv2.imread(str(path))
                        if image is None:
                            raise OSError(ui_text('error_109'))
                        texts = OCRHandler().extract_text(image, skill_lines=True)
                        pair = (
                            (confident_skill(texts[0], SERIES_SKILLS), confident_skill(texts[1], GROUP_SKILLS))
                            if len(texts) == 2 else (None, None)
                        )
                        skills = (
                            (pair[0], pair[1]) if pair[0] is not None and pair[1] is not None
                            else review_uncertain_capture(path, texts)
                        )
                        finder.observe(skills)
                        finder_scopes.append((context[2], context[3]))
                        render_finder()
                        page.update()
                    if game.captures_saved < rolls:
                        finder_status.value += (
                            ui_text('text_127', **{'game.captures_saved': game.captures_saved}, rolls=rolls)
                        )
            except Exception as ex:
                finder_failed = True
                logging.getLogger(__name__).exception("Position finder capture failed")
                finder_status.value = ui_text('warning_011', ex=ex)
                show_error(finder_status.value)
            finally:
                for control in locked:
                    control.disabled = False
                finder_capture.disabled = finder_failed or not finder.candidates
                finder_batch_capture.disabled = finder_capture.disabled
                work_lock.release()
                update_finder_actions()
                page.update()

        threading.Thread(target=run_finder, daemon=True).start()

    finder_batch_capture = ft.ElevatedButton(
        ui_text('button_053'), on_click=lambda e: capture_finder(e, 5),
    )
    finder_capture = ft.ElevatedButton(ui_text('button_054'), on_click=capture_finder)
    finder_master = ft.ElevatedButton(ui_text('button_055'), on_click=check_master_ledger, disabled=True)
    finder_reset = ft.TextButton(ui_text('button_056'), on_click=reset_finder, disabled=True)

    # --- Routing ---
    def suite_home():
        home_resolved_count.visible = False
        if profile_selector.value is not None:
            try:
                root = Path((output_path.value or "").strip() or OUTPUT_DIR)
                profile = ProfileStore(root).get(profile_selector.value)
                home_resolved_count.value = f"GP: {profile.current_confirmed_count}"
                home_resolved_count.visible = True
            except (OSError, ValueError) as ex:
                show_error(ui_text('error_110', ex=ex))
        profile_workspace = ft.Card(
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Text(ui_text('text_128'), size=18, weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER),
                        ft.Row(
                            [
                                ft.Text(ui_text('text_129')),
                            ],
                            spacing=10,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        home_resolved_count,
                    ],
                    spacing=12,
                ),
                padding=20,
            ),
            color=ft.Colors.SURFACE,
        )

        def tool_button(title, icon, description, on_click=None):
            return ft.ElevatedButton(
                title, icon=icon, tooltip=description, on_click=on_click,
                disabled=on_click is None, expand=True, height=85,
            )

        journey = ft.Column(
            [
                ft.Row([
                    tool_button(
                        ui_text('text_130'), ft.Icons.ADD_A_PHOTO,
                        ui_text('text_131'),
                        lambda _: page.go("/reroll"),
                    ),
                    tool_button(
                        ui_text('text_132'), ft.Icons.TRAVEL_EXPLORE,
                        ui_text('text_133'),
                        lambda _: page.go("/position"),
                    ),
                ], spacing=10),
                ft.Row([
                    tool_button(
                        ui_text('text_134'), ft.Icons.SEARCH,
                        ui_text('text_135'),
                        lambda _: open_search("/"),
                    ),
                    tool_button(
                        ui_text('text_136'), ft.Icons.EDIT_NOTE,
                        ui_text('text_137'),
                    ),
                ], spacing=10),
                ft.Row([
                    tool_button(
                        ui_text('text_164'), ft.Icons.STORAGE,
                        ui_text('text_138'),
                        lambda _: page.go("/process"),
                    ),
                    tool_button(
                        ui_text('text_139'), ft.Icons.VIEW_LIST,
                        ui_text('text_140'),
                        lambda _: page.go("/visualize"),
                    ),
                ], spacing=10),
                ft.Row([
                    tool_button(
                        ui_text('text_165'), ft.Icons.INVENTORY_2_OUTLINED,
                        ui_text('text_141'),
                        lambda _: page.go("/armory"),
                    ),
                ], spacing=10),
            ],
            spacing=10,
        )

        return ft.View(
            "/",
            [
                ft.AppBar(
                    title=ft.Text(ui_text('title_002')),
                    center_title=True,
                    bgcolor="surfaceVariant",
                    actions=[ft.IconButton(
                        ft.Icons.SETTINGS, tooltip=ui_text('tooltip_045'),
                        on_click=lambda _: page.go("/settings"),
                    )],
                ),
                ft.Container(
                    content=ft.ListView(
                        controls=[
                            ft.Text(
                                ui_text('text_142'),
                                size=16,
                                color=ft.Colors.GREY_400,
                            ),
                            profile_workspace,
                            ft.Text(
                                ui_text('text_143'),
                                size=12,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.AMBER,
                            ),
                            journey,
                            ft.Container(
                                content=ft.Row(
                                    [
                                        ft.Icon(ft.Icons.INFO_OUTLINE, color=ft.Colors.AMBER, size=18),
                                        ft.Text(
                                            ui_text('text_144'),
                                            color=ft.Colors.GREY_400,
                                            size=13,
                                            expand=True,
                                        ),
                                    ],
                                    spacing=10,
                                    vertical_alignment=ft.CrossAxisAlignment.START,
                                ),
                                padding=ft.padding.symmetric(vertical=4, horizontal=8),
                            ),
                        ],
                        spacing=16,
                        padding=20,
                    ),
                    expand=True,
                    alignment=ft.alignment.top_center,
                ),
            ],
            padding=0,
        )

    def open_feedback(_):
        if work_lock.locked():
            show_error(ui_text('error_111'))
            return

        recipient = FEEDBACK_EMAIL.strip() if isinstance(FEEDBACK_EMAIL, str) else ""
        recipient_valid = bool(re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", recipient))
        comment = ft.TextField(
            label=ui_text('label_041'), multiline=True, min_lines=3, max_lines=5, autofocus=True,
        )
        status = ft.Text(
            ui_text('status_046')
            if recipient_valid else
            ui_text('status_047'),
            size=12,
        )

        def get_comment() -> str:
            text = (comment.value or "").strip()
            comment.error_text = None if text else ui_text('text_145')
            if not text:
                page.update()
            return text

        def copy_feedback(_):
            text = get_comment()
            if not text:
                return
            page.set_clipboard(text)
            status.value = ui_text('status_048')
            page.update()

        def open_draft(_):
            text = get_comment()
            if not text or not recipient_valid:
                return
            body = "\r\n".join(text.splitlines())
            query = urlencode({"subject": ui_text('text_146'), "body": body}, quote_via=quote)
            url = f"mailto:{quote(recipient, safe='@')}?{query}"
            if not page.can_launch_url(url):
                status.value = ui_text('status_049')
                page.update()
                return
            page.launch_url(url)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_013')),
            content=ft.Column([comment, status], width=420, tight=True, scroll=ft.ScrollMode.AUTO),
            actions=[
                ft.TextButton(ui_text('button_038'), on_click=lambda _: page.close(dialog)),
                ft.TextButton(ui_text('button_057'), on_click=copy_feedback),
                ft.ElevatedButton(ui_text('button_058'), on_click=open_draft, disabled=not recipient_valid),
            ],
        )
        page.open(dialog)

    def background_decoration(choice: str) -> ft.BoxDecoration | None:
        if choice == "off":
            return None
        if choice not in BACKGROUNDS:
            raise ValueError(ui_text('error_112', choice=choice))
        return ft.BoxDecoration(
            bgcolor="#101216",
            image=ft.DecorationImage(
                src_base64=base64.b64encode((BACKGROUND_DIR / choice).read_bytes()).decode("ascii"),
                fit=ft.ImageFit.COVER,
            ),
        )

    background_choice = "off"
    background = None
    try:
        try:
            saved_choice = BACKGROUND_PREFERENCE.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            saved_choice = "off"
        background = background_decoration(saved_choice)
        background_choice = saved_choice
    except (OSError, ValueError) as ex:
        logging.getLogger(__name__).warning("Could not load background preference: %s", ex)

    def apply_background(view: ft.View):
        view.decoration = background
        # Flet paints the view's scaffold on top of its decoration.
        view.bgcolor = ft.Colors.TRANSPARENT if background is not None else None

    def change_background(e):
        nonlocal background_choice, background
        choice = e.control.value
        if not isinstance(choice, str):
            show_error(ui_text('error_113'))
            return
        temporary = None
        try:
            decoration = background_decoration(choice)
            BACKGROUND_PREFERENCE.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=BACKGROUND_PREFERENCE.parent, delete=False,
            ) as file:
                temporary = Path(file.name)
                file.write(choice + "\n")
            temporary.replace(BACKGROUND_PREFERENCE)
        except (OSError, ValueError) as ex:
            e.control.value = background_choice
            show_error(ui_text('error_114', ex=ex))
            page.update()
            return
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        background_choice, background = choice, decoration
        apply_background(page.views[-1])
        page.update()

    def mount_view(view: ft.View):
        def prepare_lists(control: ft.Control):
            if isinstance(control, ft.ListView):
                # Flet 0.28's lazy list count includes hidden children and can overrun its visible items.
                control.build_controls_on_demand = False
            for child in getattr(control, "controls", None) or []:
                prepare_lists(child)
            content = getattr(control, "content", None)
            if isinstance(content, ft.Control):
                prepare_lists(content)

        prepare_lists(view)
        app_bar = view.appbar or next(control for control in view.controls if isinstance(control, ft.AppBar))
        app_bar.actions = [
            *(app_bar.actions or []),
            profile_icon,
            ft.IconButton(ft.Icons.FEEDBACK_OUTLINED, tooltip=ui_text('title_013'), on_click=open_feedback),
        ]
        if developer is not None:
            app_bar.actions.insert(0, ft.IconButton(
                ft.Icons.CODE, tooltip=ui_text('tooltip_049'),
                on_click=lambda _: developer.open(page),
            ))
        profile_selector.label = ui_text('label_024')
        if profile_selector.value is not None:
            try:
                mounted_profile = ProfileStore(
                    Path((output_path.value or "").strip() or OUTPUT_DIR)
                ).get(profile_selector.value)
                update_profile_icon(mounted_profile)
            except (OSError, ValueError):
                update_profile_icon()
        else:
            update_profile_icon()
        hidden_profile_toolbar = ft.Container(
            content=profile_selector,
            visible=False,
            height=0,
        )
        if app_bar in view.controls:
            app_bar_index = view.controls.index(app_bar)
            view.controls.insert(app_bar_index + 1, hidden_profile_toolbar)
        else:
            view.controls.insert(0, hidden_profile_toolbar)
        view.controls.append(return_warning_panel)
        apply_background(view)
        page.views.append(view)
        page.update()

    def route_change(route):
        active_route = page.views[0].route if page.views else "/reroll"
        if work_lock.locked() and page.route != active_route:
            show_error(ui_text('error_115'))
            page.go(active_route)
            return
        page.views.clear()
        armory_refresh["callback"] = None
        profile_selector.label = ui_text('label_024')

        if page.route not in (
            "/reroll", "/search", "/process", "/position", "/settings", "/visualize", "/armory",
        ):
            mount_view(suite_home())
            return

        if page.route == "/settings":
            output_folder_input.value = output_path.value
            mount_view(environment_view(
                page, work_lock, show_error, show_status,
                save_reroll_delay=save_profile_reroll_delay,
                on_reroll_started=lambda: track_reroll(int(confirmed_count_input.value or "0")),
                storage=ft.Column([
                    path_row,
                    ft.ElevatedButton(ui_text('button_059'), on_click=save_output_folder),
                    ft.TextButton(
                        ui_text("button_078"), disabled=not PATHS.installed,
                        on_click=lambda _: legacy_picker.get_directory_path(),
                    ),
                ]),
                updates=update_view.controls,
                appearance=ft.Dropdown(
                    label=ui_text('label_042'),
                    value=background_choice,
                    options=[ft.dropdown.Option("off", ui_text('option_010')), *(
                        ft.dropdown.Option(key, ui_text(label)) for key, label in BACKGROUNDS.items()
                    )],
                    on_change=change_background,
                ),
            ))
            return

        if page.route == "/visualize":
            view, visualizer_refresh["callback"] = weapon_table_visualizer_view(
                page,
                lambda: Path((output_path.value or "").strip() or OUTPUT_DIR),
                lambda: profile_selector.value,
                show_error,
                (),
                add_targeted_weapon=add_targeted_weapon,
            )
            mount_view(view)
            return

        if page.route == "/armory":
            view, armory_refresh["callback"] = armory_view(
                page,
                lambda: Path((output_path.value or "").strip() or OUTPUT_DIR),
                lambda: profile_selector.value,
                (),
            )
            mount_view(view)
            return

        if page.route == "/position":
            refresh_finder_scopes()
            update_finder_actions()
            finder_iterator.value = ""
            if profile_selector.value is not None:
                try:
                    store = ProfileStore(Path((output_path.value or "").strip() or OUTPUT_DIR))
                    finder_iterator.value = str(store.get(profile_selector.value).current_confirmed_count)
                except (OSError, ValueError) as ex:
                    show_error(ui_text('error_116', ex=ex))
            mount_view(ft.View("/position", [
                ft.AppBar(
                    title=ft.Text(ui_text('text_132')),
                    leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda _: page.go("/")),
                ),
                ft.ListView(controls=[
                    ft.Text(
                        ui_text('warning_012')
                    ),
                    finder_iterator, ft.Row([finder_weapon, finder_element]),
                    finder_batch_capture, finder_capture, finder_master, finder_reset,
                    master_finder_status, finder_status, finder_results,
                ], spacing=15, padding=20, expand=True),
            ]))
            return

        if page.route == "/process":
            refresh_pending_captures()
            mount_view(ft.View(
                "/process",
                [
                    ft.AppBar(
                        title=ft.Text(ui_text('text_119')),
                        leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda _: page.go("/")),
                    ),
                    ft.ListView(
                        controls=[report_section, master_section],
                        spacing=15, padding=20, expand=True,
                    ),
                ],
            ))
            return

        if page.route == "/search":
            refresh_search_profiles()
            mount_view(search_view())
            return

        # Results may have been processed elsewhere since this was last shown.
        update_known_progress()
        mount_view(
            ft.View(
                "/reroll",
                [
                    ft.AppBar(
                        title=ft.Text(ui_text('title_014')),
                        center_title=True,
                        bgcolor=reroll_header_bgcolor,
                        leading=ft.IconButton(
                            ft.Icons.ARROW_BACK,
                            tooltip=ui_text('tooltip_046'),
                            on_click=lambda _: page.go("/"),
                        ),
                        actions=[
                            ft.TextButton(
                                ui_text('button_060'),
                                icon=ft.Icons.SEARCH,
                                on_click=lambda _: open_search("/reroll"),
                            ),
                            ft.Container(
                                content=reload_table_button,
                                margin=ft.margin.only(right=10),
                            )
                        ],
                    ),
                    ft.Container(
                        content=main_container,
                        expand=True,
                        alignment=ft.alignment.top_center,
                    ),
                ],
                padding=0,
            )
        )

    def view_pop(view):
        if work_lock.locked():
            show_error(ui_text('error_252'))
            return
        page.go(search_return_route if page.route == "/search" else "/")

    page.on_route_change = route_change
    page.on_view_pop = view_pop
    refresh_profiles()
    if developer is not None:
        developer.set_controls([value for value in locals().values() if isinstance(value, ft.Control)])
    page.go(page.route)
    from .maintenance import mark_ready

    mark_ready()
    update_view.start()
