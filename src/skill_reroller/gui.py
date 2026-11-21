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
from .game_logic import GameLogic
from .capture_batch import (
    capture_folder,
    indexed_captures, profile_capture_prefix, save_capture,
)
from .input_manager import InputManager, ReturnToTitleError
from .screen_reader import ScreenReader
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


def setup_logging(timestamp: str):
    log_dir = Path("data/logs")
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
BACKGROUND_PREFERENCE = MASTER_LEDGER_PATH.parent / "background.txt"
BACKGROUNDS = {
    "white-sands.jpg": "White Sands (Windward Plains)",
    "hoh-rainforest.jpg": "Hoh Rain Forest (Scarlet Forest)",
    "kilauea.jpg": "Kilauea (Oilwell Basin)",
}


def create_app(page: ft.Page):
    page.title = "MH Wilds Artian Weapon Suite"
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
        label="Output folder",
        value=OUTPUT_DIR,
        read_only=False,
        expand=True,
        border_color=ft.Colors.GREY_500,
        tooltip="Root folder for profiles.json and each profile's captures and weapon JSON files. "
        "Saving a different folder loads its profiles and clears the capture TP.",
    )

    folder_picker_button = ft.IconButton(
        icon=ft.Icons.FOLDER_OPEN,
        tooltip="Choose an output folder",
        on_click=lambda _: get_directory_dialog.get_directory_path(),
    )

    path_row = ft.Row(
        [output_folder_input, folder_picker_button],
        alignment=ft.MainAxisAlignment.CENTER,
    )

    # --- Weapon Selection ---
    weapon_dropdown = ft.Dropdown(
        label="Weapon type",
        options=[ft.dropdown.Option(w) for w in WEAPONS],
        value=(
            LAST_WEAPON if LAST_WEAPON in WEAPONS else (WEAPONS[0] if WEAPONS else None)
        ),
        expand=True,
        border_color=ft.Colors.GREY_500,
        tooltip="Select the weapon shown in-game. This determines the capture folder, "
        "filename alias, and weapon JSON; it does not select a weapon in the game.",
    )

    element_dropdown = ft.Dropdown(
        label="Element / status",
        options=[ft.dropdown.Option(e) for e in ELEMENTS],
        value=(
            LAST_ELEMENT
            if LAST_ELEMENT in ELEMENTS
            else (ELEMENTS[0] if ELEMENTS else None)
        ),
        expand=True,
        border_color=ft.Colors.GREY_500,
        tooltip="Select the weapon's element or status effect. This determines the "
        "capture folder and filename code; it does not change the game.",
    )

    profile_selector = ft.Dropdown(
        label="Character Profile",
        options=[],
        expand=True,
        tooltip="Keep each character's captures and weapon results separate. The code beside "
        "the name is the last six characters of its UUID. Loads that character's last capture counts.",
    )
    NEW_PROFILE_SENTINEL = "__new_profile__"
    visualizer_refresh = {"callback": None}
    armory_refresh = {"callback": None}
    home_resolved_count = ft.Text(
        "", visible=False,
        tooltip="Global Position (GP): this profile's saved position, not unsaved scouting progress.",
    )
    finder_iterator = ft.TextField(
        label="GP",
        value="",
        read_only=True,
        disabled=True,
        color=ft.Colors.GREY_500,
        border_color=ft.Colors.GREY_500,
        tooltip="Global Position (GP): the saved position. Select a finder result to update it.",
    )

    def load_profile_setup(profile: Profile):
        finder_iterator.value = str(profile.current_confirmed_count)
        home_resolved_count.value = f"GP: {profile.current_confirmed_count}"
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
                ft.dropdown.Option(p.id, f"{p.name} ({p.folder})") for p in store.profiles
            ]
            profile_selector.options.append(ft.dropdown.Option(
                NEW_PROFILE_SENTINEL,
                "New Profile",
                content=ft.Text("New Profile", color=ft.Colors.GREY_500),
            ))
            profile_selector.value = store.selected_id
            if store.selected_id is not None:
                load_profile_setup(store.get(store.selected_id))
        except (OSError, ValueError) as ex:
            profile_selector.value = None
            show_error(f"Could not load profiles: {ex}")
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
                show_error(f"Could not restore the selected profile: {ex}")
                page.update()
                return
        if work_lock.locked():
            show_error("Wait for capture or processing to finish before changing profiles.")
            page.update()
            return
        if selected == NEW_PROFILE_SENTINEL:
            page.update()
            on_new_profile(e)
            return
        if not selected:
            return
        resume_index_input.value = ""
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            store = ProfileStore(root)
            profile = store.select(selected)
            migrate_profile(root, profile)
            load_profile_setup(profile)
        except (OSError, ValueError) as ex:
            profile_selector.value = None
            home_resolved_count.visible = False
            finder_iterator.value = ""
            update_known_progress()
            show_error(f"Could not select profile: {ex}")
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
            label="Profile name",
            helper_text="Choose a unique name for this character. A UUID is assigned automatically.",
            tooltip="If older named captures exist in this output folder, using the same "
            "character name moves them into the new profile's folder.",
        )
        error = ft.Text("", color=ft.Colors.RED)

        def create_profile(e):
            if work_lock.locked():
                error.value = "Wait for capture or processing to finish before creating a profile."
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
            modal=True, title=ft.Text("New Character Profile"),
            content=ft.Column([name, error], tight=True),
            actions=[
                ft.TextButton("Cancel", on_click=lambda e: page.close(dialog)),
                ft.ElevatedButton("Create profile", on_click=create_profile),
            ],
        )
        page.open(dialog)


    confirmed_count_input = ft.TextField(
        label="Global Position (GP)",
        value="0",
        expand=True,
        read_only=True,
        disabled=True,
        text_align=ft.TextAlign.RIGHT,
        color=ft.Colors.GREY_500,
        border_color=ft.Colors.GREY_500,
        tooltip="Number of rerolls already completed at your saved in-game position (read-only). "
        "Set it with Find My Position. "
        "Auto capture starts at GP + 1 unless a TP is entered. "
        "Manual Capture uses GP exactly when TP is blank.",
    )

    resume_index_input = ft.TextField(
        label="Temporary Position (TP)",
        value="",
        visible=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(
            allow=True, regex_string=r"^\d*$", replacement_string=""
        ),
        helper_text="Next capture position. If blank: Auto uses GP + 1; Manual uses GP.",
        tooltip="Temporary Position (TP): the position to record in the next PNG. "
        "This does not advance or rewind the game. "
        "After a successful manual capture, or an auto run stopped with Alt+Q or completed "
        "without returning to title, this becomes the last saved index + 1. "
        "Cleared when the profile, output folder, weapon, element, or GP changes. "
        "Check the in-game position before continuing.",
    )

    known_details_text = ft.Text("", size=12)
    known_details_section = ft.Card(
        content=ft.Container(
            content=ft.Column([
                ft.Text("Recorded results", weight=ft.FontWeight.BOLD),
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
        known_details_section.visible = not no_ocr_switch.value
        label = f"{weapon} / {element}"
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
            known_details_text.value = f"Could not read {label} results: {ex}"
            known_details_text.color = ft.Colors.RED
            return
        known_indices.extend(indices)
        highest = indices[-1] if indices else 0
        resolved = int(confirmed_count_input.value or "0")
        ahead = len(indices)
        known_details_text.color = ft.Colors.GREEN
        if highest > resolved or pending:
            known_details_text.value = (
                f"{len(indices)} results successfully resolved for the selected profile "
                f"({ahead} ahead | {pending} unprocessed). "
                "Make sure this is the proper weapon you'd like to re-roll before proceeding."
            )
            known_details_text.color = ft.Colors.AMBER
        elif indices:
            known_details_text.value = (
                f"{label}: known through position {highest} ({len(indices)} processed "
                f"results). Nothing is recorded beyond your GP of {resolved}."
            )
        else:
            known_details_text.value = f"{label}: no captures or processed results for this combination."

    def clear_resume_index(e):
        resume_index_input.value = ""
        update_known_progress()
        reset_manual_index()
        page.update()

    for control in (weapon_dropdown, element_dropdown):
        control.on_change = clear_resume_index

    reload_table_button = ft.IconButton(
        icon=ft.Icons.REFRESH,
        tooltip="Validate this profile's ledger and weapon result JSON files. No CSV files are created.",
        on_click=lambda e: reload_table_action(e),
    )

    def reload_table_action(e):
        try:
            output, _, _, _ = selected_capture_location()
            load_profile_results(output)
            show_status("The profile's saved results loaded successfully.")
        except (OSError, ValueError) as ex:
            show_error(f"Could not reload the table: {ex}")

    selection_row = ft.Row(
        [weapon_dropdown, element_dropdown],
        spacing=10,
    )

    confirmed_count_row = ft.Row(
        [confirmed_count_input],
        alignment=ft.MainAxisAlignment.CENTER,
    )

    max_attempts_input = ft.TextField(
        label="Rerolls to capture",
        value="10",
        expand=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(
            allow=True, regex_string=r"^\d*$", replacement_string=""
        ),
        text_align=ft.TextAlign.RIGHT,
        border_color=ft.Colors.GREY_500,
        tooltip="Total rerolls to capture after GP; the run ends at GP + this value. "
        "When resuming at a later TP, only the "
        "remaining rerolls up to that final index are captured. Enter 0 to use "
        "the available materials estimated from the game screen. Larger values "
        "are capped at that estimate. Saved for this profile when automatic capture starts. "
        "This does not affect Manual Capture.",
    )

    reroll_delay_input = ft.TextField(
        label="Reroll delay (s)",
        value=f"{DEFAULT_REROLL_DELAY:g}",
        width=150,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(
            allow=True, regex_string=r"^\d*\.?\d*$", replacement_string=""
        ),
        text_align=ft.TextAlign.RIGHT,
        border_color=ft.Colors.GREY_500,
        tooltip="Seconds to wait after each reroll before taking the screenshot, so the skill "
        f"reveal animation can finish. Allowed range {MIN_REROLL_DELAY:g}-{MAX_REROLL_DELAY:g}. "
        "Lower values capture faster; if the animation has not finished, the question-mark "
        "safety check stops the run. Locked while a capture is running. Saved for this profile "
        "when automatic capture starts; Environment Settings can measure the lowest working delay.",
    )

    def parse_reroll_delay() -> float:
        text = (reroll_delay_input.value or "").strip()
        try:
            value = float(text)
        except ValueError:
            value = -1.0
        return validate_reroll_delay(value)

    return_title_checkbox = ft.Checkbox(
        label="Return to title without saving after completion",
        value=True,
        expand=True,
        tooltip="After normal completion, return to title without saving in-game changes. "
        "Saved PNGs remain on disk. Skipped after Alt+Q or an error. "
        "Applies to all automatic captures and is saved separately for this profile.",
    )

    run_button = ft.Button(
        "Capture Rerolls",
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
        tooltip="Start automatic rerolls and save each skill-area PNG. Use Process Profile Captures "
        "afterward to update the weapon JSON. Alt+Q finishes any started capture before stopping.",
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

            with open(config_path, "w", encoding="utf-8") as f:
                toml.dump(config_data, f)

            logging.getLogger(__name__).info("Settings saved to config.toml")
            return True

        except (OSError, ValueError, KeyError) as e:
            error_msg = f"Failed to save settings: {e}"
            logging.getLogger(__name__).error(error_msg)
            show_error(error_msg)
            return False

    def save_output_folder(_):
        if work_lock.locked():
            show_error("Wait for the current operation to finish before changing the output folder.")
            return
        folder = (output_folder_input.value or "").strip()
        if not folder:
            show_error("Enter or choose an output folder.")
            return
        try:
            root = Path(folder)
            if root.exists() and not root.is_dir():
                raise ValueError("The output path must be a folder, not a file.")
            ProfileStore(root)
        except (OSError, ValueError) as ex:
            show_error(f"Could not use that output folder: {ex}")
            return
        if save_settings(output_folder=folder):
            output_folder_input.value = folder
            if folder != output_path.value:
                output_path.value = folder
                refresh_profiles()
            show_status("Output folder saved.")

    work_lock = threading.Lock()

    pending_iterator: tuple[int, int] | None = None
    pending_profile: tuple[Path, str | None] | None = None
    return_failure: str | None = None
    auto_capture_state = "idle"
    return_warning = ft.Text("", color=ft.Colors.WHITE, expand=True)
    return_warning_panel = ft.Container(
        bgcolor=ft.Colors.RED_900,
        padding=12,
        visible=False,
    )

    def update_return_warning():
        ahead = pending_iterator is not None and pending_iterator[1] > pending_iterator[0]
        running = auto_capture_state == "running"
        return_warning_panel.visible = running or ahead or return_failure is not None
        lines = []
        if return_failure is not None:
            lines.append(f"Could not return to title without saving after the last run: {return_failure}")
        elif running:
            stop_shortcut = STOP_KEY.upper().replace("+", " + ").replace("ALT", "Alt")
            lines.append(
                "Capture in progress. Please don't use the keyboard, mouse, or controller while capture is running. "
                f"Press {stop_shortcut} at any time to pause after the current capture, "
                "then click Resume Capture when you're ready."
            )
        elif ahead and auto_capture_state == "paused":
            lines.append("Automatic capture paused.")
        if ahead and pending_iterator is not None:
            resolved, temporary = pending_iterator
            lines.append(f"TP: {temporary} (+{temporary - resolved})")
        if return_warning_panel.visible:
            if auto_capture_state == "paused" and return_failure is None:
                lines.append(
                    "Resume automatic capture, or return to title without saving and reload your character."
                )
            elif auto_capture_state != "running" or return_failure is not None:
                lines.append(
                    "Return to title without saving and reload your character before resetting to GP."
                )
        return_warning.value = "\n".join(lines)

    def iterator_profile() -> tuple[Path, str | None]:
        return Path((output_path.value or "").strip() or OUTPUT_DIR).resolve(), profile_selector.value

    def track_reroll(resolved: int, minimum_before: int | None = None):
        nonlocal pending_iterator, pending_profile
        scope = iterator_profile()
        if pending_profile != scope:
            pending_iterator = None
            pending_profile = scope
        base, temporary = pending_iterator if pending_iterator is not None else (resolved, resolved)
        if minimum_before is not None:
            temporary = max(temporary, minimum_before)
        pending_iterator = (base, temporary + 1)
        update_return_warning()
        page.update()

    def show_return_warning(error: Exception):
        nonlocal return_failure
        return_failure = str(error)
        update_return_warning()

    def clear_temporary_iterator(*, clear_resume: bool = True):
        nonlocal pending_iterator, pending_profile, return_failure, auto_capture_state
        pending_iterator = None
        pending_profile = None
        return_failure = None
        if auto_capture_state == "paused":
            run_button.text = "Capture Rerolls"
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
            tooltip="Reset TP to GP after reloading",
            on_click=reset_return_warning,
        ),
    ])

    def selected_profile_output() -> Path:
        output = (output_path.value or "").strip()
        if not output:
            raise ValueError("Select an output folder and profile.")
        profile = ProfileStore(Path(output)).get(profile_selector.value)
        migrate_profile(Path(output), profile)
        return profile.output_dir(Path(output))

    def selected_capture_location() -> tuple[Path, str, str, str | None]:
        output = (output_path.value or "").strip()
        weapon, element = weapon_dropdown.value, element_dropdown.value
        if not output or not weapon or not element:
            raise ValueError("Select an output folder, weapon type, and element.")
        profile = ProfileStore(Path(output)).get(profile_selector.value)
        migrate_profile(Path(output), profile)
        return profile.output_dir(Path(output)), weapon, element, None

    def on_run_click(e, confirmed_known_ahead=False):
        nonlocal auto_capture_state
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
                    raise ValueError("Capture TP must be at least 1.")
            if max_attempts > 0 and starting_index != confirmed_count + 1:
                final_index = confirmed_count + max_attempts
                max_attempts = final_index - starting_index + 1
                if max_attempts < 1:
                    raise ValueError(
                        f"This run already reached its final index {final_index} "
                        f"(GP {confirmed_count} + Rerolls to capture "
                        f"{capture_settings.max_attempts}). Increase Rerolls to capture to continue."
                    )
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return

        update_known_progress()
        already_known = sum(index >= starting_index for index in known_indices)
        if already_known > KNOWN_AHEAD_CONFIRM_LIMIT and not confirmed_known_ahead:
            def answer(start):
                page.close(dialog)
                if start:
                    on_run_click(e, confirmed_known_ahead=True)

            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text("Results already recorded"),
                content=ft.Text(
                    f"{already_known} processed results are already recorded at or after "
                    f"index {starting_index}. Check that {weapon} / {element} is correct. "
                    "You can still reroll to verify previous results."
                ),
                actions=[
                    ft.TextButton("Cancel", on_click=lambda _: answer(False)),
                    ft.ElevatedButton("Start capture anyway", on_click=lambda _: answer(True)),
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
            show_error(f"Could not save profile capture settings: {ex}")
            return

        auto_capture_state = "running"
        update_return_warning()
        run_button.text = f"Stop capture: {STOP_KEY.title()}"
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
            alt_q_pressed.set()
            run_button.text = "Stopping after current capture..."
            run_button.icon = ft.Icons.HOURGLASS_TOP
            show_status(
                f"{STOP_KEY.title()} pressed. Capture will stop once the current roll "
                "has been captured.",
                ft.Colors.AMBER,
            )
            page.update()

        # Run in a separate thread (prevents GUI freezing)
        def run_game():
            nonlocal auto_capture_state
            game = None
            rerolls_tracked = 0

            def track_capture_reroll():
                nonlocal rerolls_tracked
                track_reroll(confirmed_count, starting_index - 1 + rerolls_tracked)
                rerolls_tracked += 1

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
                    reroll_delay=reroll_delay,
                )
                game.run()

                if return_to_title and not game.stop_requested:
                    clear_temporary_iterator(clear_resume=False)
                show_status(f"Saved {game.captures_saved} capture(s). Use Process Profile Captures to run OCR.")
                logger.info("Tool finished.")

            except ReturnToTitleError as ex:
                logger.exception("Automatic return to title failed")
                show_return_warning(ex)
            except Exception as ex:
                logger = logging.getLogger(__name__)
                logger.critical(f"Unhandled exception: {ex}", exc_info=True)
                show_error(f"An error has occurred: {ex}")
            finally:
                auto_capture_state = "paused" if alt_q_pressed.is_set() else "idle"
                update_return_warning()
                if (
                    game is not None
                    and starting_index is not None
                    and game.captures_saved > 0
                    and (game.stop_requested or not return_to_title)
                    and (
                        output,
                        weapon_dropdown.value, element_dropdown.value,
                        None,
                    ) == (output, weapon, element, character)
                ):
                    resume_index_input.value = str(starting_index + game.captures_saved)
                run_button.text = "resume capture" if auto_capture_state == "paused" else "Capture Rerolls"
                run_button.icon = ft.Icons.PLAY_ARROW
                run_button.style.bgcolor = ft.Colors.PRIMARY
                run_button.disabled = return_failure is not None
                return_title_button.disabled = return_failure is not None or not alt_q_pressed.is_set()
                manual_capture_button.disabled = return_failure is not None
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
        if return_title_button.disabled or return_failure is not None:
            return
        if not work_lock.acquire(blocking=False):
            show_error("Wait for the current capture or processing operation to finish.")
            return
        locked_controls = [
            run_button, manual_capture_button, return_title_button, open_processing_button,
            profile_selector, output_path, folder_picker_button,
        ]
        for control in locked_controls:
            control.disabled = True
        return_title_button.text = "Returning to title..."
        page.update()

        def return_to_title():
            try:
                inputs = InputManager()
                inputs.focus_window(required=True)
                inputs.return_to_title()
                clear_temporary_iterator()
                show_status("Returned to title without saving. Reload your save before capturing again.")
            except Exception as ex:
                logging.getLogger(__name__).exception("Return to title failed")
                show_return_warning(ex)
            finally:
                return_title_button.text = "Return to Title (no save)"
                for control in locked_controls:
                    control.disabled = False
                return_title_button.disabled = True
                run_button.disabled = return_failure is not None
                manual_capture_button.disabled = return_failure is not None
                work_lock.release()
                page.update()

        threading.Thread(target=return_to_title, daemon=True).start()

    return_title_button = ft.ElevatedButton(
        "Return to Title (no save)", icon=ft.Icons.LOGOUT, on_click=on_return_title_click,
        disabled=True, expand=True,
        tooltip=f"Available after an auto capture is stopped with {STOP_KEY.title()}. Focuses "
        "Monster Hunter Wilds and plays the same return-to-title macro a completed run uses, so "
        "you exit without saving. Start from the reroll menu where the run stopped.",
    )

    def on_manual_capture_click(e):
        if return_failure is not None:
            return
        try:
            output, weapon, element, _ = selected_capture_location()
            index_text = (resume_index_input.value or "").strip()
            index = int(index_text if index_text else (confirmed_count_input.value or "0"))
            if index < 1:
                raise ValueError("Manual capture index must be at least 1.")
            prefix = profile_capture_prefix(output.name, weapon, element)
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return
        if not work_lock.acquire(blocking=False):
            show_error("Wait for the current capture or processing operation to finish.")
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
        manual_capture_button.text = "Capturing..."
        page.update()

        def capture_current_result():
            try:
                InputManager().focus_window(required=True)
                image = ScreenReader().get_skill_area_image()
                if image.size <= 3:
                    raise ValueError("Skill-area screenshot is empty. Check capture coordinates.")
                folder = capture_folder(output, weapon, element)
                folder.mkdir(parents=True, exist_ok=True)
                path = save_capture(folder, index, image, filename_prefix=prefix)
                resume_index_input.value = str(index + 1)
                show_status(f"Saved {path.name}. Next capture index: {index + 1}.")
            except Exception as ex:
                logging.getLogger(__name__).exception("Manual capture failed")
                show_error(f"Manual capture failed: {ex}")
            finally:
                manual_capture_button.text = "Manual Capture"
                for control in locked_controls:
                    control.disabled = False
                return_title_button.disabled = return_title_was_disabled
                work_lock.release()
                page.update()

        threading.Thread(target=capture_current_result, daemon=True).start()

    manual_capture_button = ft.ElevatedButton(
        "Manual Capture", icon=ft.Icons.CAMERA_ALT, on_click=on_manual_capture_click,
        tooltip="Save the displayed skill area without rerolling. Uses TP, "
        "or GP exactly when blank (minimum 1), then advances the capture TP. "
        "Overwrites the same filename. Ensure skills are fully revealed; no OCR check is performed. "
        "Return to the reroll menu manually before auto capture.",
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
                f"{label}: {score:.2%} ({match})" if match is not None
                else f"{label}: N/A"
            )
        primary = ft.Dropdown(
            label="Primary Skill",
            tooltip="Choose the primary (top / series) skill shown in this screenshot.",
            options=[ft.dropdown.Option(skill) for skill in SERIES_SKILLS],
            value=suggest_skill(texts[0], SERIES_SKILLS) if texts else None,
        )
        secondary = ft.Dropdown(
            label="Secondary Skill",
            tooltip="Choose the secondary (bottom / group) skill shown in this screenshot.",
            options=[ft.dropdown.Option(skill) for skill in GROUP_SKILLS],
            value=suggest_skill(texts[1], GROUP_SKILLS) if len(texts) > 1 else None,
        )
        validation = ft.Text("", color=ft.Colors.RED)

        def finish(e):
            page.close(dialog)
            finished.set()

        def confirm(e):
            if primary.value not in SERIES_SKILLS or secondary.value not in GROUP_SKILLS:
                validation.value = "Select both skills before confirming."
                page.update()
                return
            selection.append((primary.value, secondary.value))
            finish(e)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Confirm OCR: {path.name}"),
            content=ft.Container(
                width=560,
                content=ft.Column(
                    [
                        ft.Image(
                            src_base64=base64.b64encode(path.read_bytes()).decode("ascii"),
                            width=540,
                            fit=ft.ImageFit.CONTAIN,
                        ),
                        ft.Text(f"OCR read: {texts!r}", selectable=True),
                        ft.Text(
                            "OCR Likeness %:\n    " + "\n    ".join(similarity_labels),
                            selectable=True,
                            tooltip="Text similarity to the closest valid skill, not OCR confidence. "
                            "Scores describe the original OCR read and do not change with your selections.",
                        ),
                        ft.Text(
                            "Closest matches at 75% similarity or higher are preselected as suggestions. "
                            "Check the screenshot and verify both skills before confirming. Confirm saves your "
                            "correction for this image; Skip leaves its saved result unchanged.",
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
                ft.TextButton("Skip image", on_click=finish),
                ft.ElevatedButton("Confirm skills", on_click=confirm),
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
                return "Match: not scored"
            return (
                f"Match: {picture.score:.1%} "
                f"(Primary {picture.primary_score:.1%}, Secondary {picture.secondary_score:.1%})"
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
                    ft.Text(f"{picture.source.upper()} · {picture.origin}", size=12, color=ft.Colors.GREY_400),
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
            title=ft.Text(f"Update skill picture: {current.primary} + {current.secondary}?"),
            content=ft.Column(
                [
                    ft.Text(
                        "A new screenshot of this skill pair read with a higher OCR match than the "
                        "Skill Picture Library reference. Choose which picture to keep as the reference."
                    ),
                    ft.Row(
                        [column("Current reference", current), column("New screenshot", candidate)],
                        spacing=20,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                ],
                tight=True,
                width=880,
            ),
            actions=[
                ft.TextButton("Keep current", on_click=lambda _: finish(False)),
                ft.ElevatedButton("Use new screenshot", on_click=lambda _: finish(True)),
            ],
            on_dismiss=lambda _: finished.set(),
        )
        page.open(dialog)
        finished.wait()
        return bool(chosen and chosen[0])

    def offer_capture_cleanup(output: Path):
        plan = plan_capture_cleanup(output)
        if not plan.eligible and not plan.kept:
            show_status(f"No PNGs found for profile {output.name}.", ft.Colors.AMBER)
            return
        finished = threading.Event()
        remove = []
        captures: list = []
        verification = ft.Text(
            "Not verified yet. Verify processed PNGs before deleting.",
            color=ft.Colors.AMBER,
        )
        delete_button = ft.ElevatedButton("Delete PNGs", disabled=True)

        def summary(current) -> str:
            counts: dict[tuple[str, str], int] = {}
            for capture in current.eligible:
                counts[(capture.weapon, capture.element)] = counts.get((capture.weapon, capture.element), 0) + 1
            lines = [f"  {weapon} / {element}: {count}" for (weapon, element), count in sorted(counts.items())]
            if current.kept:
                lines.append(f"{len(current.kept)} PNG(s) will be kept:")
                lines.extend(
                    f"  {path.parent.parent.name} / {path.parent.name} / {path.name} — {reason}"
                    for path, reason in current.kept[:8]
                )
                if len(current.kept) > 8:
                    lines.append(f"  …and {len(current.kept) - 8} more")
            return "\n".join(lines)

        def verify(e):
            captures.clear()
            delete_button.disabled = True
            try:
                current = plan_capture_cleanup(output)
                if not current.eligible:
                    raise ValueError("No processed PNGs are ready to delete.")
                captures.extend(current.eligible)
                verification.value = (
                    f"Verified: {len(captures)} PNG(s) match saved results and have a Skill Picture "
                    f"Library picture for their skill pair.\n{summary(current)}"
                )
                verification.color = ft.Colors.GREEN
                delete_button.disabled = False
            except (OSError, ValueError) as ex:
                logging.getLogger(__name__).exception("PNG cleanup verification failed")
                verification.value = f"Verification failed: {ex}"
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
            title=ft.Text("Clean up processed PNGs?"),
            content=ft.Column(
                [
                    ft.Text(
                        f"WARNING: This will permanently delete ALL {len(plan.eligible)} processed .png files "
                        f"for profile {output.name}, across every weapon and element:\n{summary(plan)}\n"
                        "Other profiles will not be changed. Results are kept. Previews will show the exact PNG "
                        "from an older image archive when one exists, otherwise the Skill Picture Library "
                        "reference for that skill pair (the same skills, not the original pixels). "
                        "Would you like to proceed?"
                    ),
                    verification,
                ], tight=True, width=620, scroll=ft.ScrollMode.AUTO,
            ),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: finish()),
                ft.TextButton("Verify PNG backups", on_click=verify),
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
                f"Removed {deleted} processed PNG(s); kept {kept} unprocessed or changed PNG(s). "
                "Results and the Skill Picture Library were kept."
            )
        else:
            show_status("PNG files kept. You can use Clean up processed PNGs later.")
    def on_cleanup_click(e):
        try:
            output = selected_profile_output()
        except (OSError, ValueError) as ex:
            show_error(str(ex))
            return
        if not work_lock.acquire(blocking=False):
            show_error("Wait for the current operation to finish.")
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
                show_error(f"Could not clean up captures: {ex}")
            finally:
                for control in locked:
                    control.disabled = False
                work_lock.release()
                page.update()

        threading.Thread(target=run_cleanup, daemon=True).start()

    profile_cleanup_button = ft.TextButton(
        "Clean up processed PNGs", on_click=on_cleanup_click,
        tooltip="Delete every processed, unchanged PNG in this profile (all weapons and elements). "
        "Unprocessed PNGs are kept.",
    )

    open_processing_button = ft.ElevatedButton(
        "Process Captured Images", icon=ft.Icons.IMAGE_SEARCH,
        on_click=lambda _: page.go("/process"),
        tooltip="Open the suite's Process Profile Captures tool to read saved PNGs with OCR, "
        "review uncertain reads, and clean up processed PNGs.",
        expand=True,
    )

    manual_index = 1
    no_ocr_switch = ft.Switch(label="No OCR", value=False)
    manual_index_label = ft.Text(weight=ft.FontWeight.BOLD)
    manual_entry_status = ft.Text(size=12)
    manual_primary = ft.Dropdown(
        label="Primary skill", options=[ft.dropdown.Option(skill) for skill in SERIES_SKILLS], expand=True,
    )
    manual_secondary = ft.Dropdown(
        label="Secondary skill", options=[ft.dropdown.Option(skill) for skill in GROUP_SKILLS], expand=True,
    )

    def manual_results() -> WeaponResults:
        output, weapon, element, _ = selected_capture_location()
        return WeaponResults(output, output.name, weapon, element)

    def load_manual_index():
        manual_index_label.value = f"Result index: {manual_index}"
        previous_index_button.disabled = manual_index == 1
        manual_primary.value = manual_secondary.value = None
        save_manual_button.disabled = True
        save_manual_button.text = "Save result"
        manual_entry_status.color = None
        if not profile_selector.value:
            manual_entry_status.value = "Select or create a character profile to enter results."
            return
        try:
            existing = manual_results().result_at(manual_index)
        except (OSError, ValueError) as ex:
            manual_entry_status.value = f"Could not read results: {ex}"
            manual_entry_status.color = ft.Colors.RED
            return
        save_manual_button.disabled = False
        if existing is None:
            manual_entry_status.value = "No saved result at this index."
        else:
            manual_primary.value, manual_secondary.value = existing["primary"], existing["secondary"]
            save_manual_button.text = "Update saved result"
            manual_entry_status.value = "Saved result. Change the skills only if you want to correct it."

    def reset_manual_index():
        nonlocal manual_index
        if not no_ocr_switch.value:
            return
        if pending_iterator is not None and pending_profile == iterator_profile():
            manual_index = max(1, pending_iterator[1])
        else:
            manual_index = max(1, int(confirmed_count_input.value or "0"))
        load_manual_index()

    def move_manual_index(step: int):
        nonlocal manual_index
        if not no_ocr_switch.value or work_lock.locked():
            return
        manual_index = max(1, manual_index + step)
        load_manual_index()
        page.update()

    def save_manual_result(_):
        primary, secondary = manual_primary.value, manual_secondary.value
        if not no_ocr_switch.value or save_manual_button.disabled:
            return
        if primary is None or secondary is None or primary not in SERIES_SKILLS or secondary not in GROUP_SKILLS:
            show_error("Select both a primary and a secondary skill.")
            return
        if not work_lock.acquire(blocking=False):
            show_error("Wait for the current capture or processing operation to finish.")
            return
        try:
            results = manual_results()
            results.set_manual_result(manual_index, primary, secondary)
            results.save()
            update_known_progress()
            save_manual_button.text = "Update saved result"
            manual_entry_status.value = f"Saved result at index {manual_index}. Use + for the next index."
            manual_entry_status.color = ft.Colors.GREEN
        except (OSError, ValueError) as ex:
            show_error(f"Could not save result: {ex}")
        finally:
            work_lock.release()
        page.update()

    previous_index_button = ft.OutlinedButton(
        "-", tooltip="Previous result index", on_click=lambda _: move_manual_index(-1),
    )
    save_manual_button = ft.ElevatedButton("Save result", on_click=save_manual_result)
    manual_entry = ft.Column([
        ft.Text("Reroll in the game yourself. Changing the index here does not move the game or save progress."),
        ft.Row([
            previous_index_button, manual_index_label,
            ft.OutlinedButton("+", tooltip="Next result index", on_click=lambda _: move_manual_index(1)),
        ]),
        ft.Row([manual_primary, manual_secondary]),
        save_manual_button,
        manual_entry_status,
    ], visible=False, spacing=12)

    def switch_capture_mode(_):
        if work_lock.locked():
            no_ocr_switch.value = manual_entry.visible
            show_error("Wait for the current operation before switching capture modes.")
        else:
            manual_entry.visible = bool(no_ocr_switch.value)
            for control in (ocr_setup, auto_capture_row, manual_capture_button, processing_section):
                control.visible = not manual_entry.visible
            update_known_progress()
            reset_manual_index()
        page.update()

    no_ocr_switch.on_change = switch_capture_mode

    # Build layout

    ocr_setup = ft.Column([
        ft.Row([max_attempts_input, reroll_delay_input], spacing=10),
        ft.Divider(height=1),
        ft.Text(
            "GP is your saved reroll position. Use Find My Position to change it. "
            "Auto capture starts at GP + 1 unless you enter a TP.",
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
                    "Capture setup",
                    size=14,
                    weight=ft.FontWeight.BOLD,
                    color=ft.Colors.PRIMARY,
                ),
                selection_row,
                no_ocr_switch,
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
            """
### How to use this tool

Capture reroll results first, then process the saved images into weapon/element JSON files.
Compile profile data to merge them into the profile ledger.
The profile, weapon, element, and index describe your results; selecting them here does not
change the weapon or reroll position in the game.

For hand entry, turn on **No OCR**. Choose both skills, save the result, and use **+** or **-**
to move between indices. This mode does not take screenshots or control the game.

#### 1. Prepare the game and profile

- Use Windowed or Windowed Fullscreen mode and open the weapon's **Reapply Skills** screen.
- Select the **Character Profile**, **Weapon type**, and **Element / status** that match the game.
  To change where data is stored, use **Settings → Storage** from the main menu.
  Use **New profile** for another character.
- Set **Rerolls to capture**. Enter `0` to estimate the available rerolls from your materials.
- **GP (Global Position)** is your saved position. Use **Find My Position** to set it.
  With the **TP (Temporary Position)** field blank, automatic capture starts at GP + 1.
  New profiles start with 10 rerolls and GP 0. Starting automatic capture saves these
  inputs along with the weapon, element, and return-to-title option in `profiles.json`;
  selecting the profile restores the last capture setup.
  GP is not automatically advanced after capture.
- **Return to title without saving after completion** is below the TP field and defaults
  to checked and is saved per profile.

#### 2. Capture automatically

- Click **Capture Rerolls**. Each result is saved as a lossless skill-area PNG before the next reroll.
  This step does not process skills into the weapon JSON.
- Keep the game visible and do not use other controls while capture is running.
  The tool waits for the reroll animation and checks for unrevealed skills before saving.
- Press **Alt+Q** to request a stop. A reroll already in progress finishes its wait, screenshot,
  and capture cycle before stopping. Releasing the keys does not cancel the stop request.
- After stopping, the **TP** field shows the next position after the last saved PNG.
  It also advances after normal completion without returning to title.
  Returning to title on normal completion leaves the TP field unchanged.
- The TP field controls filenames only. It cannot rewind or advance the game.
  Check your in-game position before starting again.

#### 3. Recover a missed screenshot

- Leave the missed result fully revealed on screen and click **Manual Capture**.
  It focuses the game and saves the same skill-area crop without rerolling or dismissing it.
- Manual capture uses **TP** when filled. When blank, it uses **GP exactly**, not GP + 1.
  The capture position must be at least `1`.
- A successful save advances the capture TP by one.
  Return to the reroll menu manually before continuing automatic capture.
- Manual capture does not run OCR or the unrevealed-skill check. Check the image before continuing.

#### 4. Process and review captures

- Click **Process Captured Images** (or open it from the main menu), check the weapon and element groups,
  and click **Process selected PNG's**. It processes new or changed PNGs without interacting with the game.
- If both OCR lines exceed 90% similarity to valid skills, they are accepted automatically.
  Otherwise **Confirm OCR** shows the screenshot for review.
  The closest valid skill is preselected for each line at 75% similarity or higher.
  Suggestions still require your confirmation and can be changed; weaker reads stay blank.
  Select both skills and confirm, or skip the image to leave its saved result unchanged.
- Successful reads and manual corrections are recorded with their SHA-256 in the weapon JSON.
  Unchanged results are reused without OCR.
- Results are saved in `[profile code]_[Weapon]_[Element].json`.
  The lowercase profile-relative screenshot path is each record's key.
  Each record contains only SHA-256, **Index**, primary skill, and secondary skill.
- Use **Clean up processed PNGs** there to delete processed PNGs once you are done with them.

#### 5. Search saved weapon results

- From the main menu, open **Search saved weapons** to search the selected profile's recorded
  weapon results without changing capture settings or interacting with the game.
- Choose a weapon and element, select one or more primary/secondary skill combinations, then
  click **Find weapons**. Leaving one side blank searches only the selected skill on the other side.
- Use **Preview** to open a matching screenshot. Preview is blocked with an error if its SHA-256
  no longer matches the saved result, so changed screenshots are not mistaken for verified reads.

#### Files and safety

- Each profile has a UUID. Its last six characters identify its folder under the output root.
  Captures are stored inside that folder by weapon and element.
- Example result file: `a1b2c3/Bow/Fire/a1b2c3_Bow_Fire.json`.
  Each file contains one element's results, with the profile, weapon, and element in metadata.
  Non-elemental filenames use `None - Non-elemental` instead of a slash.
  Skipped or unreadable images are not marked as successfully processed.
- Example: `a1b2c3/Bow/Fire/a1b2c3_Bo_Fi_897.png`.
  The filename contains the profile code, weapon alias, first two element letters, and index.
- Capturing the same filename overwrites its PNG. Run **Process selected PNG's** again to refresh the JSON;
  corrections for changed images are not reused.
- Automatic capture stops on a failed save or an unrevealed-skill safety error.
  Diagnostic images go in a separate `diagnostics` folder and are not imported as results.
  Check the game position before resuming after an error.
- Changing the profile, output folder, weapon, or element clears the TP field.
  Keep `profiles.json` with the profile folders when backing up your data.
""",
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
            "Hide workflow instructions" if description_container.visible
            else "Show workflow instructions"
        )
        page.update()

    help_button = ft.TextButton(
        "Help",
        icon=ft.Icons.HELP_OUTLINE,
        tooltip="Show workflow instructions",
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
                "Gogma Skills",
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.WHITE,
                semantics_label="Gogma Skills, selected",
            ),
            alignment=ft.alignment.center,
            bgcolor=reroll_header_bgcolor,
            border=ft.border.only(bottom=ft.BorderSide(3, ft.Colors.PRIMARY)),
            height=48,
            expand=True,
        ),
        ft.Container(
            content=ft.TextButton("Gog/Artian Reinforcements", disabled=True),
            tooltip="Coming soon",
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
        hint_text="Weapon type",
        hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        tooltip="Optional weapon filter. Leave blank to search all recorded weapons.",
        options=[],
        expand=True,
        border_color=ft.Colors.GREY_500,
    )
    search_element_dropdown = ft.Dropdown(
        hint_text="Element / status",
        hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        tooltip="Optional element filter. Select a weapon to see its recorded elements.",
        options=[],
        disabled=True,
        expand=True,
        border_color=ft.Colors.GREY_500,
    )
    search_target_rows = ft.Column(spacing=10)
    search_target_fields: list[tuple[ft.Dropdown, ft.Dropdown]] = []
    search_results = ft.Column(spacing=10)
    search_status = ft.Text(
        "Search saved results for an exact primary and/or secondary skill combination.",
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
            ft.dropdown.Option(element) for element in ELEMENTS if element in available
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
            show_error(f"Could not load search filters: {ex}")
            return
        available = {weapon for weapon, _ in search_scopes}
        search_weapon_dropdown.options = [
            ft.dropdown.Option(weapon) for weapon in WEAPONS if weapon in available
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
            hint_text="Primary Skill",
            tooltip="Optional primary skill filter.",
            options=[ft.dropdown.Option(skill) for skill in SERIES_SKILLS],
            expand=True,
            border_color=ft.Colors.GREY_500,
            hint_style=ft.TextStyle(color=ft.Colors.GREY_500),
        )
        secondary = ft.Dropdown(
            hint_text="Secondary Skill",
            tooltip="Optional secondary skill filter.",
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
            show_error(f"Could not preview index {index}: {ex}")
            return

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(
                f"Index {index} — {weapon} / {element}"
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
                            "Original PNG was cleaned up. Showing the Skill Picture Library reference for "
                            f"{record['primary']} + {record['secondary']}.",
                            color=ft.Colors.AMBER,
                        )]),
                    ],
                    tight=True,
                ),
                width=650,
                height=500,
            ),
            actions=[ft.TextButton("Close", on_click=lambda _: page.close(dialog))],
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
            show_error(f"Could not add weapon to Targeted Weapon List: {ex}")
            return
        show_status(
            f"Index {record['index']} ({weapon} / {element}) "
            + ("saved to Targeted Weapon List." if added else "is already in Targeted Weapon List.")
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
            search_status.value = "No saved weapon results match these skills."
            search_status.color = ft.Colors.GREY_500
            search_results.controls.append(
                ft.Container(
                    content=ft.Text("No matching weapon results.", color=ft.Colors.GREY_500),
                    alignment=ft.alignment.center,
                    padding=20,
                )
            )
        else:
            search_status.value = f"{len(matches)} matching result(s)"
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
                                                f"Index {record['index']}",
                                                size=18,
                                                weight=ft.FontWeight.BOLD,
                                                color=ft.Colors.AMBER,
                                            ),
                                            ft.Text(
                                                f"Primary: {record['primary']}  •  "
                                                f"Secondary: {record['secondary']}",
                                                selectable=True,
                                            ),
                                            ft.Text(f"{weapon} / {element}", selectable=True),
                                        ],
                                    ),
                                    ft.Row(
                                        [
                                            ft.ElevatedButton(
                                                "Add to Targeted Weapon List",
                                                icon=ft.Icons.PLAYLIST_ADD,
                                                tooltip="Save this weapon to this character's persistent target list.",
                                                on_click=lambda _, path=profile_output, code=profile.folder,
                                                weapon_name=weapon, element_name=element, match_key=key,
                                                result=record: add_targeted_weapon(
                                                    path, code, weapon_name, element_name, match_key, result,
                                                ),
                                            ),
                                            ft.ElevatedButton(
                                                "Preview",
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
        "Find weapons",
        icon=ft.Icons.SEARCH,
        on_click=on_find_weapons,
        tooltip="Find saved weapon results matching any selected skill combination.",
    )
    add_search_target_button = ft.TextButton(
        "Add combination",
        icon=ft.Icons.ADD,
        on_click=add_search_target,
    )

    def search_view():
        return ft.View(
            "/search",
            [
                ft.AppBar(
                    title=ft.Text("Weapon Results Search"),
                    center_title=True,
                    bgcolor="surfaceVariant",
                    leading=ft.IconButton(
                        ft.Icons.ARROW_BACK,
                        tooltip="Back",
                        on_click=lambda _: page.go(search_return_route),
                    ),
                ),
                ft.Container(
                    content=ft.ListView(
                        controls=[
                            ft.Text(
                                "Search this profile's saved weapon results. Searching and "
                                "previewing do not alter capture settings or registry data. "
                                "Leave weapon type and element blank to search every recorded table.",
                                color=ft.Colors.GREY_500,
                            ),
                            ft.Row(
                                [
                                    ft.Row([
                                        search_weapon_dropdown,
                                        ft.IconButton(ft.Icons.CLEAR, tooltip="Clear weapon filter",
                                                      on_click=clear_search_weapon),
                                    ], expand=True, spacing=0),
                                    ft.Row([
                                        search_element_dropdown,
                                        ft.IconButton(ft.Icons.CLEAR, tooltip="Clear element filter",
                                                      on_click=clear_search_element),
                                    ], expand=True, spacing=0),
                                ],
                                spacing=10,
                            ),
                            ft.Text(
                                "Target skill combinations",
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
            pending_list.controls.append(ft.Text("Select a character profile to see unprocessed PNGs."))
            return
        try:
            folder = selected_profile_output()
            counts = pending_profile_captures(folder)
        except (OSError, ValueError) as ex:
            pending_scope = None
            pending_list.controls.append(ft.Text(f"Could not list unprocessed PNGs: {ex}", color=ft.Colors.RED))
            return
        if folder != pending_scope:
            previous.clear()
        pending_scope = folder
        for (weapon, element), count in counts.items():
            group = (weapon, element)
            pending_checks[group] = ft.Checkbox(
                label=f"{weapon} / {element} ({count} pending)",
                value=previous.get(group, True),
                on_change=update_process_button,
            )
        pending_list.controls.extend(pending_checks.values())
        if not pending_checks:
            pending_list.controls.append(ft.Text("No unprocessed PNGs for this profile."))
        report_button.disabled = not any(check.value for check in pending_checks.values())

    def offer_result_archive(folder: Path, candidates: dict[Path, bytes]):
        def archive(_):
            if not work_lock.acquire(blocking=False):
                show_error("Wait for the current operation to finish.")
                return
            try:
                page.close(dialog)
                archived, kept = archive_compacted_results(folder, candidates)
                message = f"Archived {archived} compiled weapon result JSON file(s)."
                if kept:
                    message += f" Kept {kept} file(s) that changed or could not be verified."
                show_status(message, ft.Colors.AMBER if kept else ft.Colors.GREEN)
            except (OSError, ValueError) as ex:
                show_error(f"Could not finish archiving compiled JSON files: {ex}")
            finally:
                work_lock.release()
                page.update()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Archive compiled weapon result files?"),
            content=ft.Text(
                f"The profile ledger for {folder.name} contains the results in {len(candidates)} "
                "weapon/element JSON file(s). Archive these as numbered copies so only new or "
                "updated results go into the active JSON files. Other profile files are not changed."
            ),
            actions=[
                ft.TextButton("Keep JSON files active", on_click=lambda _: page.close(dialog)),
                ft.ElevatedButton("Archive compiled JSON files", on_click=archive),
            ],
        )
        page.open(dialog)
        page.update()

    def offer_master_update(update: MasterUpdate, profile_code: str):
        def save(_):
            if not work_lock.acquire(blocking=False):
                show_error("Wait for the current operation to finish.")
                return
            try:
                page.close(dialog)
                update.apply()
                master_finder_status.visible = False
                report_status.value = f"Added {update.added} skill pair(s) to {update.path.name}."
                show_status("Local master ledger updated.")
            except (OSError, ValueError, RuntimeError) as ex:
                logging.getLogger(__name__).exception("Could not update the master ledger")
                report_status.value = f"Could not update the master ledger: {ex}"
                show_error(report_status.value)
            finally:
                work_lock.release()
                page.update()

        assert update.alignment is not None
        shift = (
            f"\n\nEarlier rolls will move every existing master position forward by {update.shift}."
            if update.shift else ""
        )
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Update the local master ledger?"),
            content=ft.Text(
                f"Profile {profile_code} matches across {update.alignment.columns} weapon/element groups. "
                f"This adds {update.added} skill pair(s) and keeps existing master pairs, including "
                f"{update.alignment.disagreements} disagreement(s).{shift}\n\n"
                "The previous master Parquet will be backed up. Nothing is uploaded."
            ),
            actions=[
                ft.TextButton("Cancel", on_click=lambda _: page.close(dialog)),
                ft.ElevatedButton("Update master ledger", on_click=save),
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
            show_error("Select at least one weapon and element with unprocessed PNGs.")
            return
        if not work_lock.acquire(blocking=False):
            show_error("Wait for the current operation to finish.")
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
        report_status.value = "Finding profile captures..."
        page.update()
        last_update = 0.0

        def progress(value: float, message: str):
            nonlocal last_update
            report_bar.value = value
            report_status.value = f"{value:.0%} - {message}"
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
                    progress(0.3, "Comparing processed profile results with the local master...")
                    update = preview_master_update(folder, MASTER_LEDGER_PATH)
                    if update.status == "linked":
                        message = (
                            f"Link found: {update.added} new skill pair(s) available."
                            if update.added else "Link found, but there are no new skill pairs to add."
                        )
                    elif update.status == "review" and update.alignment is not None:
                        message = (
                            f"Not linked: only {update.alignment.columns} weapon/element group(s) "
                            f"match; {MIN_LINK_COLUMNS} are required."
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
                    progress(0.3, "Compiling profile data...")
                    profile_parquet = generate_master_parquet(folder)
                    submission = store.submit(profile.id, profile_parquet)
                    compacted = compactable_result_files(folder)
                    progress(1.0, f"Submission ready to share: {submission}")
                    show_status("Profile submission saved locally and ready to share.")
                elif export:
                    generate = generate_master_parquet if export == "parquet" else generate_profile_report
                    path = generate(folder)
                    if export == "parquet":
                        compacted = compactable_result_files(folder)
                    files = f"{path.name} and {path.with_suffix('.csv').name}" if export == "parquet" else path.name
                    progress(1.0, f"Saved {files}")
                    show_status(f"Saved {files} in {path.parent}.")
                else:
                    imported, skipped = process_profile_captures(
                        profile.output_dir(root),
                        review_uncertain=review_uncertain_capture,
                        on_progress=progress,
                        selected_groups=selected_groups,
                    )
                    show_status(
                        f"Processed {imported} pending PNG(s); skipped {skipped}.",
                        ft.Colors.AMBER if skipped else ft.Colors.GREEN,
                    )
            except (OSError, ValueError, RuntimeError) as ex:
                logging.getLogger(__name__).exception("Could not export profile report")
                report_bar.color = ft.Colors.RED
                report_status.value = f"Report stopped: {ex}"
                show_error(f"Could not export profile report: {ex}")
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
        "Process selected PNG's",
        icon=ft.Icons.PLAY_ARROW,
        on_click=on_profile_report,
        tooltip="Process new or changed PNGs in the checked weapon and element groups without exporting CSV.",
        disabled=True,
    )
    generate_report_button = ft.ElevatedButton(
        "Generate report", icon=ft.Icons.DOWNLOAD,
        on_click=lambda e: on_profile_report(e, export="csv"),
        tooltip="Export saved ledger and JSON results to CSV. No OCR is run.",
    )
    master_parquet_button = ft.ElevatedButton(
        "Compile profile data", icon=ft.Icons.TABLE_VIEW,
        on_click=lambda e: on_profile_report(e, export="parquet"),
        tooltip="Save all processed results as [6-Hash]_gl.parquet and a matching CSV for spot checks.",
    )
    master_folder_input = ft.TextField(
        label="Submission folder (optional)", hint_text="Defaults to [output folder]/master",
        tooltip="Where to save your submission locally.",
        expand=True,
    )
    submit_master_button = ft.ElevatedButton(
        "Prepare submission", icon=ft.Icons.UPLOAD_FILE,
        on_click=lambda e: on_profile_report(e, export="submit"),
        tooltip="Compile this profile and save a local copy ready to share with the maintainers.",
    )
    link_master_button = ft.ElevatedButton(
        "Link profile to master", icon=ft.Icons.LINK,
        on_click=lambda e: on_profile_report(e, export="link"),
        tooltip="Compare processed results against the local master and preview new skill pairs.",
    )
    master_section = ft.Card(
        content=ft.Container(
            content=ft.Column([
                ft.Text("Community Master Table", size=18, weight=ft.FontWeight.BOLD),
                ft.Text(
                    "Compile your profile data and share it to help build the community's "
                    "General Ledger. The table is still being documented."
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
                ft.Text("Process Profile Captures", size=18, weight=ft.FontWeight.BOLD),
                ft.Text(
                    "First process captures into the profile database. Then generate a report "
                    "from known results when needed. Report generation never runs OCR."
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
    finder_status = ft.Text("Start from your loaded save at the Reapply Skills screen. Do not save scouting rolls.")
    finder_weapon = ft.Dropdown(
        label="Weapon type", options=[ft.dropdown.Option(w) for w in WEAPONS],
        value=weapon_dropdown.value, expand=True,
    )
    finder_element = ft.Dropdown(
        label="Element / status", options=[ft.dropdown.Option(e) for e in ELEMENTS],
        value=element_dropdown.value, expand=True,
    )
    finder_available_scopes: set[tuple[str, str]] = set()

    def update_finder_elements(e=None):
        available = {
            element for weapon, element in finder_available_scopes if weapon == finder_weapon.value
        }
        finder_element.options = [
            ft.dropdown.Option(element) for element in ELEMENTS if element in available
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
            show_error(f"Could not load position finder tables: {ex}")
        available = {weapon for weapon, _ in finder_available_scopes}
        finder_weapon.options = [ft.dropdown.Option(weapon) for weapon in WEAPONS if weapon in available]
        if finder_weapon.value not in available:
            finder_weapon.value = None
        update_finder_elements()

    def reset_finder(e=None):
        nonlocal finder, finder_context, finder_failed
        finder, finder_context, finder_failed = None, None, False
        finder_scopes.clear()
        master_finder_status.visible = False
        finder_results.controls.clear()
        finder_status.value = "Session reset. Reload your original save before starting another sequence."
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
            master_finder_status.value = f"Could not check the master ledger: {ex}"
            master_finder_status.color = ft.Colors.RED
        else:
            count = len(comparison.candidates)
            lines = [f"Master ledger: {count} possible position(s) from {len(comparison.observations)} observation(s)."]
            for current in comparison.candidates[:20]:
                unknown = comparison.unknown_count(current)
                lines.append(
                    f"TP: {current} | Starting GP: {comparison.starting_count(current)}"
                    + (f" | Uncertain: {unknown} observation(s) lack recorded/confirmed data" if unknown else "")
                )
            if count > 20:
                lines.append(f"Showing the first 20 of {count}. Capture more rerolls to narrow the results.")
            master_finder_status.value = "\n".join(lines)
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
                raise ValueError("Profile changed. Reset and reload before continuing.")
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
            show_error("Finish the current operation before selecting a position.")
            return
        root, profile_id, _, _ = finder_context
        try:
            if (
                Path((output_path.value or "").strip() or OUTPUT_DIR),
                profile_selector.value,
            ) != finder_context[:2]:
                raise ValueError("The selected profile/table changed. Reset and reload before selecting a position.")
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
                f"GP saved as {start} ({current} - {len(finder.observations)} captures). "
                "Reload your original save without saving these scouting rolls."
            )
        except (OSError, ValueError) as ex:
            show_error(f"Could not save position: {ex}")
        page.update()

    def render_finder():
        finder_results.controls.clear()
        count = len(finder.observations)
        finder_status.value = (
            f"{count} screenshot(s) taken; {len(finder.candidates)} possible TP matches. "
            f"Showing {finder_weapon.value} / {finder_element.value}. "
            "Selecting a result saves GP as TP minus the screenshot count."
        )
        if not finder.candidates:
            finder_results.controls.append(ft.Text(
                "No candidates remain. Check the selected table/OCR and reload your save before resetting.",
                color=ft.Colors.RED,
            ))
        for current in finder.candidates:
            row = finder.rows.get(current)
            current_text = f"{row['primary']} + {row['secondary']}" if row else "Unknown"
            following = finder.rows.get(current + 1)
            next_text = (
                f"{following['primary']} + {following['secondary']}" if following else "Unknown"
            )
            unknown = finder.unknown_count(current)
            finder_results.controls.append(ft.ElevatedButton(
                f"TP: {current} | Starting GP: {finder.starting_count(current)}"
                f"\nCurrent: {current_text}"
                f"\nNext ({current + 1}): {next_text}"
                + (f"\nUncertain: {unknown} observation(s) lack recorded/confirmed data" if unknown else ""),
                on_click=lambda _, index=current: select_finder_candidate(index),
            ))

    def capture_finder(e, rolls=1):
        nonlocal finder, finder_context, finder_failed
        try:
            root = Path((output_path.value or "").strip() or OUTPUT_DIR)
            profile = ProfileStore(root).get(profile_selector.value)
            if (finder_weapon.value, finder_element.value) not in finder_available_scopes:
                raise ValueError("Select a weapon and element with saved profile results.")
            context = (root, profile.id, finder_weapon.value, finder_element.value)
            if finder_failed:
                raise ValueError("Reset this session and reload your original save after the failed capture.")
            if finder_context is not None and context[:2] != finder_context[:2]:
                raise ValueError("Profile changed. Reset and reload your original save first.")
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
            show_error("Wait for the current operation to finish.")
            return
        locked = [
            finder_batch_capture, finder_capture, finder_reset, finder_master, finder_weapon, finder_element,
            output_path, folder_picker_button, profile_selector,
        ]
        for control in locked:
            control.disabled = True
        master_finder_status.visible = False
        finder_status.value = f"Capturing {rolls} scouting reroll(s)..."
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
                        raise RuntimeError("No complete screenshot captured; reset and reload before retrying.")
                    paths = sorted(
                        capture_folder(Path(temp), context[2], context[3]).glob("*.png"),
                        key=lambda path: int(path.stem.rsplit("_", 1)[1]),
                    )
                    if len(paths) != game.captures_saved:
                        raise RuntimeError("Scouting screenshot count does not match completed rerolls.")
                    for path in paths:
                        image = cv2.imread(str(path))
                        if image is None:
                            raise OSError("Could not read the scouting screenshot.")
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
                            f" Batch ended early: captured {game.captures_saved} of {rolls} requested rerolls."
                        )
            except Exception as ex:
                finder_failed = True
                logging.getLogger(__name__).exception("Position finder capture failed")
                finder_status.value = f"Finder stopped: {ex}. Reload your save and reset the session."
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
        "Capture 5 Re-Rolls", on_click=lambda e: capture_finder(e, 5),
    )
    finder_capture = ft.ElevatedButton("Manual Re-Roll", on_click=capture_finder)
    finder_master = ft.ElevatedButton("Check master ledger", on_click=check_master_ledger, disabled=True)
    finder_reset = ft.TextButton("Reset finder session", on_click=reset_finder, disabled=True)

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
                show_error(f"Could not load profile GP: {ex}")
        profile_workspace = ft.Card(
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Text("Hunter Profile", size=18, weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER),
                        ft.Row(
                            [
                                ft.Text("Current Profile:"),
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
                        "OCR Auto Capture", ft.Icons.ADD_A_PHOTO,
                        "Automatically Re-Roll weapons, Capture OCR and save confirmed results to your profile's upgrade tree.",
                        lambda _: page.go("/reroll"),
                    ),
                    tool_button(
                        "Find My Position", ft.Icons.TRAVEL_EXPLORE,
                        "Compare consecutive scouting rerolls with recorded data to locate your starting position.",
                        lambda _: page.go("/position"),
                    ),
                ], spacing=10),
                ft.Row([
                    tool_button(
                        "Search My Table", ft.Icons.SEARCH,
                        "Search known skills, preview screenshots, and save targeted upgrades.",
                        lambda _: open_search("/"),
                    ),
                    tool_button(
                        "Plan My Upgrades", ft.Icons.EDIT_NOTE,
                        "Coming next: plan cross-weapon targets and explicitly confirm saved progress.",
                    ),
                ], spacing=10),
                ft.Row([
                    tool_button(
                        "Process Profile Captures", ft.Icons.STORAGE,
                        "Process profile captures into JSON, then optionally generate a CSV report.",
                        lambda _: page.go("/process"),
                    ),
                    tool_button(
                        "Weapon Table Visualizer", ft.Icons.VIEW_LIST,
                        "Compare populated weapon and element tables by shared iterator, with the saved position highlighted.",
                        lambda _: page.go("/visualize"),
                    ),
                ], spacing=10),
                ft.Row([
                    tool_button(
                        "Armory", ft.Icons.INVENTORY_2_OUTLINED,
                        "Manually record acquired weapons and bonuses for this character.",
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
                    title=ft.Text("MH Wilds Artian Weapon Suite"),
                    center_title=True,
                    bgcolor="surfaceVariant",
                    actions=[ft.IconButton(
                        ft.Icons.SETTINGS, tooltip="Environment settings",
                        on_click=lambda _: page.go("/settings"),
                    )],
                ),
                ft.Container(
                    content=ft.ListView(
                        controls=[
                            ft.Text(
                                "The Monster Hunter Wilds endgame experience shouldn't just be "
                                "a Gogmazios simulator. This application suite was built to help "
                                "Hunters catalog weapon upgrade trees, plan their upgrade paths, "
                                "and snipe the best weapons.",
                                size=16,
                                color=ft.Colors.GREY_400,
                            ),
                            profile_workspace,
                            ft.Text(
                                "TOOLKIT",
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
                                            "Recording future results does not commit in-game progress. "
                                            "Only selecting a finder result updates GP, your saved position.",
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
            show_error("Wait for the current operation to finish before opening feedback.")
            return

        recipient = FEEDBACK_EMAIL.strip() if isinstance(FEEDBACK_EMAIL, str) else ""
        recipient_valid = bool(re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", recipient))
        comment = ft.TextField(
            label="Your feedback", multiline=True, min_lines=3, max_lines=5, autofocus=True,
        )
        status = ft.Text(
            "The draft opens in your default email app. Review it and press Send there."
            if recipient_valid else
            "No feedback inbox is configured. You can still copy your comment.",
            size=12,
        )

        def get_comment() -> str:
            text = (comment.value or "").strip()
            comment.error_text = None if text else "Enter a comment first."
            if not text:
                page.update()
            return text

        def copy_feedback(_):
            text = get_comment()
            if not text:
                return
            page.set_clipboard(text)
            status.value = "Comment copied."
            page.update()

        def open_draft(_):
            text = get_comment()
            if not text or not recipient_valid:
                return
            body = "\r\n".join(text.splitlines())
            query = urlencode({"subject": "Artian Weapon Suite feedback", "body": body}, quote_via=quote)
            url = f"mailto:{quote(recipient, safe='@')}?{query}"
            if not page.can_launch_url(url):
                status.value = "No default email app could open this draft. Copy your comment to send it manually."
                page.update()
                return
            page.launch_url(url)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Send feedback"),
            content=ft.Column([comment, status], width=420, tight=True, scroll=ft.ScrollMode.AUTO),
            actions=[
                ft.TextButton("Close", on_click=lambda _: page.close(dialog)),
                ft.TextButton("Copy comment", on_click=copy_feedback),
                ft.ElevatedButton("Open email draft", on_click=open_draft, disabled=not recipient_valid),
            ],
        )
        page.open(dialog)

    def background_decoration(choice: str) -> ft.BoxDecoration | None:
        if choice == "off":
            return None
        if choice not in BACKGROUNDS:
            raise ValueError(f"Unknown background: {choice}")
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
            show_error("Choose a background or select Off.")
            return
        temporary = None
        try:
            decoration = background_decoration(choice)
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=BACKGROUND_PREFERENCE.parent, delete=False,
            ) as file:
                temporary = Path(file.name)
                file.write(choice + "\n")
            temporary.replace(BACKGROUND_PREFERENCE)
        except (OSError, ValueError) as ex:
            e.control.value = background_choice
            show_error(f"Could not change background: {ex}")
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
            ft.IconButton(ft.Icons.FEEDBACK_OUTLINED, tooltip="Send feedback", on_click=open_feedback),
        ]
        profile_selector.label = "Character Profile"
        shared_toolbar = ft.Container(
            content=profile_selector,
            padding=ft.padding.symmetric(horizontal=20, vertical=8),
            border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.SURFACE_CONTAINER_HIGHEST)),
            bgcolor="surfaceVariant",
        )
        if app_bar in view.controls:
            app_bar_index = view.controls.index(app_bar)
            view.controls.insert(app_bar_index + 1, shared_toolbar)
        else:
            view.controls.insert(0, shared_toolbar)
        view.controls.append(return_warning_panel)
        apply_background(view)
        page.views.append(view)
        page.update()

    def route_change(route):
        active_route = page.views[0].route if page.views else "/reroll"
        if work_lock.locked() and page.route != active_route:
            show_error("Wait for capture or processing to finish before leaving the tool.")
            page.go(active_route)
            return
        page.views.clear()
        armory_refresh["callback"] = None
        profile_selector.label = "Character Profile"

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
                    ft.ElevatedButton("Save output folder", on_click=save_output_folder),
                ]),
                appearance=ft.Dropdown(
                    label="Background",
                    value=background_choice,
                    options=[ft.dropdown.Option("off", "Off"), *(
                        ft.dropdown.Option(key, label) for key, label in BACKGROUNDS.items()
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
                    show_error(f"Could not load profile iterator: {ex}")
            mount_view(ft.View("/position", [
                ft.AppBar(
                    title=ft.Text("Find My Position"),
                    leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda _: page.go("/")),
                ),
                ft.ListView(controls=[
                    ft.Text(
                        "Load your character, open Reapply Skills, and choose the matching recorded table. "
                        "Capture 5 Re-Rolls performs five rerolls; Manual Re-Roll performs one. "
                        "Do not reroll outside the tool between observations. "
                        "Skipped OCR counts as an unknown observation. Database gaps remain uncertain, "
                        "even if only one candidate survives. Selecting a candidate saves GP from before scouting, "
                        "not your current TP. Reload without saving before using it. "
                        "You may switch weapon/element between clicks to bridge database gaps; all share "
                        "the same iterator. Select the matching weapon in-game too. Switching alone does "
                        "not count as a reroll or reset candidates."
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
                        title=ft.Text("Process Profile Captures"),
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
                        title=ft.Text("Re-Roll Automation Tool"),
                        center_title=True,
                        bgcolor=reroll_header_bgcolor,
                        leading=ft.IconButton(
                            ft.Icons.ARROW_BACK,
                            tooltip="Main menu",
                            on_click=lambda _: page.go("/"),
                        ),
                        actions=[
                            ft.TextButton(
                                "Search saved weapons",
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
            show_error("Wait for capture or processing to finish before leaving the tool.")
            return
        page.go(search_return_route if page.route == "/search" else "/")

    page.on_route_change = route_change
    page.on_view_pop = view_pop
    refresh_profiles()
    page.go(page.route)
