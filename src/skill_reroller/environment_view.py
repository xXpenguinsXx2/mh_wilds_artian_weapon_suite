import base64
import logging
import threading
import time
from dataclasses import dataclass

import cv2
import flet as ft

from .capture_environment import CaptureEnvironment, SKILL_PRESETS, load_environment, save_environment
from .capture_region import select_skill_region
from .config import COORDINATES, GROUP_SKILLS, SERIES_SKILLS, STOP_KEY
from .input_manager import InputManager
from .ocr_handler import OCRHandler
from .platform_support import stop_key_pressed
from .profiles import MIN_REROLL_DELAY
from .screen_reader import ScreenReader
from .utils import closest_skill, confident_skill
from .ui_strings import ui_join, ui_text

DELAY_TEST_START = 5.0
DELAY_TEST_STEP = 0.5


@dataclass(frozen=True)
class DelayStep:
    delay: float
    revealed: bool
    note: str = ""


def measure_reroll_delay(
    inputs, reader, ocr, *, on_step=None, on_reroll_started=None, should_stop=lambda: False, sleep=time.sleep,
    start=DELAY_TEST_START, step=DELAY_TEST_STEP, minimum=MIN_REROLL_DELAY,
) -> tuple[list[DelayStep], float | None]:
    # Reroll at decreasing delays until the skills are still unrevealed ("?????").
    # Returns every step and the lowest delay that revealed both skills, or None.
    results: list[DelayStep] = []
    lowest = None
    delay = start
    while delay >= minimum - 1e-9:
        if should_stop():
            break
        inputs.execute_reroll_sequence()
        if on_reroll_started is not None:
            on_reroll_started()
        sleep(delay)
        image = reader.get_skill_area_image()
        try:
            revealed, note = not ocr.has_unrevealed_skills(image), ""
        except RuntimeError as ex:
            revealed, note = False, str(ex)
        result = DelayStep(delay, revealed, note or ("" if revealed else ui_text('text_023')))
        results.append(result)
        if on_step is not None:
            on_step(result)
        if not revealed:
            # Let the animation finish so "No" dismisses a fully revealed result.
            sleep(max(0.0, start - delay))
            inputs.select_no_and_confirm()
            break
        lowest = delay
        inputs.select_no_and_confirm()
        delay = round(delay - step, 3)
    return results, lowest


def environment_view(
    page, work_lock, show_error, show_status, *, save_reroll_delay=None, on_reroll_started=None,
    appearance: ft.Control | None = None, storage: ft.Control | None = None,
    updates: ft.Control | None = None,
):
    preset_labels = {
        "1080p": ui_text("option_005"),
        "1440p": ui_text("option_006"),
        "Custom": ui_text("text_028"),
    }
    preset = ft.Dropdown(
        label=ui_text('label_020'),
        options=[ft.dropdown.Option(value, preset_labels[value]) for value in (*SKILL_PRESETS, "Custom")],
    )
    coordinates = [
        ft.TextField(label=label, expand=True)
        for label in (ui_text('text_024'), ui_text('text_025'), ui_text('text_026'), ui_text('text_027'))
    ]
    status = ft.Text(ui_text('status_001'))
    preview = ft.Image(visible=False, fit=ft.ImageFit.CONTAIN)
    ocr_result = ft.Text("", selectable=True)

    def clear_test():
        preview.visible = False
        preview.src_base64 = None
        ocr_result.value = ""

    def set_fields(settings):
        preset.value = settings.preset
        for field, value in zip(coordinates, settings.skill_area):
            field.value = str(value)
        clear_test()

    def read_fields():
        return CaptureEnvironment(preset.value, tuple(float(field.value) for field in coordinates))

    def change_preset(e):
        if preset.value in SKILL_PRESETS:
            set_fields(CaptureEnvironment(preset.value, SKILL_PRESETS[preset.value]))
        else:
            clear_test()
        page.update()

    def change_coordinate(e):
        preset.value = "Custom"
        clear_test()
        page.update()

    preset.on_change = change_preset
    for field in coordinates:
        field.on_change = change_coordinate

    def save(e):
        if work_lock.locked():
            show_error(ui_text('error_045'))
            return
        try:
            save_environment(read_fields())
            show_status(ui_text('status_002'))
        except (OSError, ValueError, TypeError) as ex:
            show_error(ui_text('error_046', ex=ex))

    def background(action):
        try:
            settings = read_fields() if action == "test" else None
        except (ValueError, TypeError) as ex:
            show_error(ui_text('error_047', ex=ex))
            return
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_250'))
            return
        locked = [preset, *coordinates, select_button, test_button, save_button, delay_test_button, save_delay_button]
        for control in locked:
            control.disabled = True
        clear_test()
        status.value = ui_text('status_003')
        page.update()

        def run():
            try:
                InputManager().focus_window(required=True)
                reader = ScreenReader(
                    skill_area=settings.skill_area if settings is not None else COORDINATES["SKILL_AREA"],
                )
                image = reader.capture_screen()
                if action == "select":
                    area = select_skill_region(image)
                    if area is None:
                        status.value = ui_text('status_004')
                    else:
                        set_fields(CaptureEnvironment("Custom", area))
                        status.value = ui_text('status_005')
                else:
                    crop = reader.crop_from_rect(image, settings.skill_area)
                    if crop.size <= 3:
                        raise ValueError(ui_text('error_048'))
                    ok, data = cv2.imencode(".png", crop)
                    if not ok:
                        raise OSError(ui_text('error_049'))
                    preview.src_base64 = base64.b64encode(data.tobytes()).decode("ascii")
                    preview.visible = True
                    texts = OCRHandler().extract_text(crop, skill_lines=True)
                    lines = [ui_text('text_030', texts=texts), ui_text('text_031')]
                    for index, (label, skills) in enumerate((
                        ("Primary", SERIES_SKILLS), ("Secondary", GROUP_SKILLS),
                    )):
                        match, score = closest_skill(texts[index], skills) if len(texts) > index else (None, 0)
                        lines.append(ui_text('text_032', label=label, score=score, match=match) if match else ui_text('text_033', label=label))
                    accepted = len(texts) == 2 and all(
                        confident_skill(text, skills) is not None
                        for text, skills in zip(texts, (SERIES_SKILLS, GROUP_SKILLS))
                    )
                    lines.append(
                        ui_text('text_034')
                        if accepted else ui_text('text_035')
                    )
                    ocr_result.value = ui_join("\n", lines)
                    height, width = image.shape[:2]
                    status.value = (
                        ui_text('status_006', width=width, height=height, **{'crop.shape[1]': crop.shape[1]}, **{'crop.shape[0]': crop.shape[0]})
                    )
            except Exception as ex:
                logging.getLogger(__name__).exception("Capture calibration failed")
                status.value = ui_text('error_050', ex=ex)
                show_error(status.value)
            finally:
                for control in locked:
                    control.disabled = False
                work_lock.release()
                page.update()

        threading.Thread(target=run, daemon=True).start()

    delay_status = ft.Text("")
    delay_results = ft.Text("", selectable=True)
    found_delay = {"value": None}

    def run_delay_test(e):
        if not work_lock.acquire(blocking=False):
            show_error(ui_text('error_250'))
            return
        locked = [preset, *coordinates, select_button, test_button, save_button, delay_test_button, save_delay_button]
        for control in locked:
            control.disabled = True
        found_delay["value"] = None
        save_delay_button.text = ui_text('button_008')
        delay_results.value = ""
        delay_status.value = (
            ui_text('status_007', DELAY_TEST_START=DELAY_TEST_START, DELAY_TEST_STEP=DELAY_TEST_STEP, **{'STOP_KEY.title()': STOP_KEY.title()})
        )
        delay_status.color = None
        page.update()
        lines = []

        def show_step(result: DelayStep):
            outcome = "revealed" if result.revealed else ui_text('error_051', **{'result.note': result.note})
            lines.append(ui_text('text_036', **{'result.delay': result.delay}, outcome=outcome))
            delay_results.value = ui_join("\n", lines)
            page.update()

        def run():
            stopped = False

            def should_stop():
                nonlocal stopped
                stopped = stopped or stop_key_pressed(STOP_KEY)
                return stopped

            try:
                inputs = InputManager()
                inputs.focus_window(required=True)
                results, lowest = measure_reroll_delay(
                    inputs, ScreenReader(), OCRHandler(),
                    on_step=show_step, on_reroll_started=on_reroll_started, should_stop=should_stop,
                )
                found_delay["value"] = lowest
                if lowest is None:
                    delay_status.value = (
                        ui_text('status_008', DELAY_TEST_START=DELAY_TEST_START)
                        if results else ui_text('status_009')
                    )
                    delay_status.color = ft.Colors.RED if results else ft.Colors.AMBER
                else:
                    reached_floor = results[-1].revealed and not stopped
                    delay_status.value = (
                        ui_text('status_010', lowest=lowest)
                        + (ui_text('status_011') if reached_floor else ".")
                        + (ui_text('status_012') if stopped else "")
                        + ui_text('status_013')
                    )
                    delay_status.color = ft.Colors.GREEN
                    save_delay_button.text = ui_text('button_009', lowest=lowest)
                delay_status.value += (
                    ui_text('warning_001', **{'len(results)': len(results)})
                )
            except Exception as ex:
                logging.getLogger(__name__).exception("Reroll delay test failed")
                delay_status.value = ui_text('error_052', ex=ex)
                delay_status.color = ft.Colors.RED
                show_error(delay_status.value)
            finally:
                for control in locked:
                    control.disabled = False
                save_delay_button.disabled = found_delay["value"] is None
                work_lock.release()
                page.update()

        threading.Thread(target=run, daemon=True).start()

    def save_found_delay(e):
        if found_delay["value"] is None or save_reroll_delay is None:
            return
        try:
            name = save_reroll_delay(found_delay["value"])
            show_status(ui_text('status_014', **{"found_delay['value']": found_delay['value']}, name=name))
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_053', ex=ex))

    delay_test_button = ft.ElevatedButton(
        ui_text('button_010'), icon=ft.Icons.TIMER, on_click=run_delay_test,
        tooltip=ui_text('tooltip_002'),
    )
    save_delay_button = ft.ElevatedButton(
        ui_text('button_008'), icon=ft.Icons.SAVE, on_click=save_found_delay,
        disabled=True, visible=save_reroll_delay is not None,
        tooltip=ui_text('tooltip_003'),
    )

    select_button = ft.ElevatedButton(ui_text('button_011'), on_click=lambda _: background("select"))
    test_button = ft.ElevatedButton(ui_text('button_012'), on_click=lambda _: background("test"))
    save_button = ft.ElevatedButton(ui_text('button_013'), on_click=save)
    try:
        set_fields(load_environment(COORDINATES["SKILL_AREA"]))
    except (OSError, ValueError) as ex:
        # Leave fields editable so a damaged settings file can be repaired explicitly.
        preset.value = "Custom"
        show_error(str(ex))

    return ft.View("/settings", [
        ft.AppBar(
            title=ft.Text(ui_text('title_001')),
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda _: page.go("/")),
        ),
        ft.ListView(controls=[
            *([updates, ft.Divider()] if updates is not None else []),
            *(
                [ft.Text(ui_text('text_037'), size=22, weight=ft.FontWeight.BOLD), storage, ft.Divider()]
                if storage is not None else []
            ),
            *(
                [ft.Text(ui_text('text_038'), size=22, weight=ft.FontWeight.BOLD), appearance, ft.Divider()]
                if appearance is not None else []
            ),
            ft.Text(ui_text('text_039'), size=22, weight=ft.FontWeight.BOLD),
            ft.Text(
                ui_text('text_040')
            ),
            preset,
            ft.Text(
                ui_text('text_041')
            ),
            ft.Row(coordinates[:2]), ft.Row(coordinates[2:]),
            select_button,
            ft.Text(ui_text('text_042')),
            test_button, save_button, status, preview, ocr_result,
            ft.Divider(),
            ft.Text(ui_text('text_043'), size=22, weight=ft.FontWeight.BOLD),
            ft.Text(
                ui_text('text_044', DELAY_TEST_START=DELAY_TEST_START, DELAY_TEST_STEP=DELAY_TEST_STEP, MIN_REROLL_DELAY=MIN_REROLL_DELAY)
            ),
            ft.Text(
                ui_text('warning_002'),
                color=ft.Colors.AMBER,
            ),
            ft.Row([delay_test_button, save_delay_button], spacing=10),
            delay_status, delay_results,
        ], spacing=15, padding=20, expand=True),
    ])
