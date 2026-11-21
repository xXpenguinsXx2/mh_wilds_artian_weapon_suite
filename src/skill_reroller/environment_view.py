import base64
import logging
import threading
import time
from dataclasses import dataclass

import cv2
import flet as ft
import keyboard

from .capture_environment import CaptureEnvironment, SKILL_PRESETS, load_environment, save_environment
from .capture_region import select_skill_region
from .config import COORDINATES, GROUP_SKILLS, SERIES_SKILLS, STOP_KEY
from .input_manager import InputManager
from .ocr_handler import OCRHandler
from .profiles import MIN_REROLL_DELAY
from .screen_reader import ScreenReader
from .utils import closest_skill, confident_skill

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
        result = DelayStep(delay, revealed, note or ("" if revealed else "????? still showing"))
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
):
    preset = ft.Dropdown(
        label="Skill capture preset",
        options=[ft.dropdown.Option(value) for value in (*SKILL_PRESETS, "Custom")],
    )
    coordinates = [
        ft.TextField(label=label, expand=True)
        for label in ("Left (0-1)", "Top (0-1)", "Right (0-1)", "Bottom (0-1)")
    ]
    status = ft.Text("Open the skill result screen in-game before selecting or testing. No reroll inputs are sent.")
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
            show_error("Wait for the current operation to finish.")
            return
        try:
            save_environment(read_fields())
            show_status("Global capture settings saved. New captures use this skill region immediately.")
        except (OSError, ValueError, TypeError) as ex:
            show_error(f"Could not save capture settings: {ex}")

    def background(action):
        try:
            settings = read_fields() if action == "test" else None
        except (ValueError, TypeError) as ex:
            show_error(f"Invalid skill region: {ex}")
            return
        if not work_lock.acquire(blocking=False):
            show_error("Wait for the current operation to finish.")
            return
        locked = [preset, *coordinates, select_button, test_button, save_button, delay_test_button, save_delay_button]
        for control in locked:
            control.disabled = True
        clear_test()
        status.value = "Focusing the game and capturing the primary screen..."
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
                        status.value = "Selection cancelled. No settings changed."
                    else:
                        set_fields(CaptureEnvironment("Custom", area))
                        status.value = "Custom region selected. Test OCR, then Save settings to apply."
                else:
                    crop = reader.crop_from_rect(image, settings.skill_area)
                    if crop.size <= 3:
                        raise ValueError("Skill region is empty or too small on this screen.")
                    ok, data = cv2.imencode(".png", crop)
                    if not ok:
                        raise OSError("Could not encode the capture preview.")
                    preview.src_base64 = base64.b64encode(data.tobytes()).decode("ascii")
                    preview.visible = True
                    texts = OCRHandler().extract_text(crop, skill_lines=True)
                    lines = [f"OCR read: {texts!r}", "OCR Likeness %:"]
                    for index, (label, skills) in enumerate((
                        ("Primary", SERIES_SKILLS), ("Secondary", GROUP_SKILLS),
                    )):
                        match, score = closest_skill(texts[index], skills) if len(texts) > index else (None, 0)
                        lines.append(f"    {label}: {score:.2%} ({match})" if match else f"    {label}: N/A")
                    accepted = len(texts) == 2 and all(
                        confident_skill(text, skills) is not None
                        for text, skills in zip(texts, (SERIES_SKILLS, GROUP_SKILLS))
                    )
                    lines.append(
                        "Both skills meet the current auto-accept rule (>90% likeness). Verify the image."
                        if accepted else "Uncertain / unreadable: adjust the region or verify skills manually."
                    )
                    ocr_result.value = "\n".join(lines)
                    height, width = image.shape[:2]
                    status.value = (
                        f"Tested on {width} x {height}; skill crop {crop.shape[1]} x {crop.shape[0]}. "
                        "Test uses the displayed settings, not necessarily the saved settings."
                    )
            except Exception as ex:
                logging.getLogger(__name__).exception("Capture calibration failed")
                status.value = f"Calibration failed: {ex}"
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
            show_error("Wait for the current operation to finish.")
            return
        locked = [preset, *coordinates, select_button, test_button, save_button, delay_test_button, save_delay_button]
        for control in locked:
            control.disabled = True
        found_delay["value"] = None
        save_delay_button.text = "Save minimum delay to profile"
        delay_results.value = ""
        delay_status.value = (
            f"Rerolling from {DELAY_TEST_START:g} s down in {DELAY_TEST_STEP:g} s steps. "
            f"Press {STOP_KEY.title()} to stop after the current step."
        )
        delay_status.color = None
        page.update()
        lines = []

        def show_step(result: DelayStep):
            outcome = "revealed" if result.revealed else f"FAILED ({result.note})"
            lines.append(f"{result.delay:.1f} s: {outcome}")
            delay_results.value = "\n".join(lines)
            page.update()

        def run():
            stopped = False

            def should_stop():
                nonlocal stopped
                stopped = stopped or keyboard.is_pressed(STOP_KEY)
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
                        f"Skills were not revealed even at {DELAY_TEST_START:g} s. "
                        "Check the skill region with Test OCR readability."
                        if results else "Delay test stopped before any reroll."
                    )
                    delay_status.color = ft.Colors.RED if results else ft.Colors.AMBER
                else:
                    reached_floor = results[-1].revealed and not stopped
                    delay_status.value = (
                        f"Minimum workable delay: {lowest:g} s"
                        + (f" (the lowest allowed value)." if reached_floor else ".")
                        + (" Stopped early." if stopped else "")
                        + " Timing can vary; adding 0.5 s gives a safety margin."
                    )
                    delay_status.color = ft.Colors.GREEN
                    save_delay_button.text = f"Save {lowest:g} s to profile"
                delay_status.value += (
                    f" {len(results)} real reroll(s) were used: reload your save without "
                    "saving before capturing."
                )
            except Exception as ex:
                logging.getLogger(__name__).exception("Reroll delay test failed")
                delay_status.value = f"Delay test failed: {ex}"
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
            show_status(f"Reroll delay {found_delay['value']:g} s saved to profile {name}.")
        except (OSError, ValueError) as ex:
            show_error(f"Could not save reroll delay: {ex}")

    delay_test_button = ft.ElevatedButton(
        "Run delay test", icon=ft.Icons.TIMER, on_click=run_delay_test,
        tooltip="Reroll repeatedly, lowering the wait each time, until the skills are still "
        "unrevealed (?????) when the screenshot is taken.",
    )
    save_delay_button = ft.ElevatedButton(
        "Save minimum delay to profile", icon=ft.Icons.SAVE, on_click=save_found_delay,
        disabled=True, visible=save_reroll_delay is not None,
        tooltip="Save the minimum workable delay as the selected profile's Reroll delay.",
    )

    select_button = ft.ElevatedButton("Select custom region", on_click=lambda _: background("select"))
    test_button = ft.ElevatedButton("Test OCR readability", on_click=lambda _: background("test"))
    save_button = ft.ElevatedButton("Save settings", on_click=save)
    try:
        set_fields(load_environment(COORDINATES["SKILL_AREA"]))
    except (OSError, ValueError) as ex:
        # Leave fields editable so a damaged settings file can be repaired explicitly.
        preset.value = "Custom"
        show_error(str(ex))

    return ft.View("/settings", [
        ft.AppBar(
            title=ft.Text("Environment Settings"),
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda _: page.go("/")),
        ),
        ft.ListView(controls=[
            *(
                [ft.Text("Storage", size=22, weight=ft.FontWeight.BOLD), storage, ft.Divider()]
                if storage is not None else []
            ),
            *(
                [ft.Text("Appearance", size=22, weight=ft.FontWeight.BOLD), appearance, ft.Divider()]
                if appearance is not None else []
            ),
            ft.Text("Global skill capture settings", size=22, weight=ft.FontWeight.BOLD),
            ft.Text(
                "Applies to OCR Auto Capture, manual capture, and Find My Position for every profile. "
                "Only the two-line weapon skill region is configured here; material-count areas are unchanged. "
                "Capture uses the primary display, not a game-window-relative crop."
            ),
            preset,
            ft.Text(
                "1080p (1920 x 1080) and 1440p (2560 x 1440) use the same normalized 16:9 layout. "
                "These are scaled starting points, not independently verified game/HUD layouts. "
                "Use borderless/fullscreen on the primary display and Test OCR. Custom regions also "
                "scale with the screen, but must be recalibrated if HUD scale or window placement changes."
            ),
            ft.Row(coordinates[:2]), ft.Row(coordinates[2:]),
            select_button,
            ft.Text("Custom selection: drag around BOTH skill lines on the frozen screenshot. "
                    "Enter/Space accepts; C/Esc cancels. Selecting or testing does not save settings."),
            test_button, save_button, status, preview, ocr_result,
            ft.Divider(),
            ft.Text("Reroll delay test", size=22, weight=ft.FontWeight.BOLD),
            ft.Text(
                f"Finds the shortest wait after a reroll before the skills are readable. Starting at "
                f"{DELAY_TEST_START:g} s, it rerolls, waits, and checks the skill region, lowering the "
                f"wait by {DELAY_TEST_STEP:g} s each time until the screenshot still shows ????? "
                f"(or {MIN_REROLL_DELAY:g} s is reached). Each result is discarded with No."
            ),
            ft.Text(
                "This uses REAL rerolls: each step consumes reroll materials and advances the weapon's "
                "in-game reroll sequence. Open the Artian reroll screen (where Capture Rerolls starts) "
                "on a save you can reload, then reload without saving afterwards so your Current "
                "Position (GP) still matches the game.",
                color=ft.Colors.AMBER,
            ),
            ft.Row([delay_test_button, save_delay_button], spacing=10),
            delay_status, delay_results,
        ], spacing=15, padding=20, expand=True),
    ])
