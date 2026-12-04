import base64
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import flet as ft
import numpy as np

from src.skill_reroller.capture_environment import (
    CaptureEnvironment, SKILL_PRESETS, load_environment, save_environment,
)
from src.skill_reroller.capture_region import select_skill_region
from src.skill_reroller.config import COORDINATES
from src.skill_reroller.environment_view import DelayStep, environment_view, measure_reroll_delay
from src.skill_reroller.screen_reader import ScreenReader
from src.skill_reroller import screen_reader


class EnvironmentTests(unittest.TestCase):
    def test_error_screenshot_preserves_full_frame_in_local_logs(self):
        image = np.full((720, 1280, 3), (15, 30, 45), dtype=np.uint8)
        with (
            TemporaryDirectory() as temp,
            patch.object(screen_reader, "ERROR_SCREENSHOT_DIR", Path(temp), create=True),
            patch.object(ScreenReader, "capture_screen", return_value=image),
            self.assertLogs(level="ERROR"),
        ):
            path = screen_reader.save_error_screenshot("return_to_title")
            self.assertIsNotNone(path)
            self.assertEqual(path.parent, Path(temp))
            self.assertIn("return_to_title", path.name)
            np.testing.assert_array_equal(cv2.imread(str(path)), image)

    def test_failed_error_screenshot_reports_failure_without_masking_original_error(self):
        for stage in ("capture", "write"):
            with (
                self.subTest(stage=stage),
                TemporaryDirectory() as temp,
                patch.object(screen_reader, "ERROR_SCREENSHOT_DIR", Path(temp), create=True),
                patch.object(ScreenReader, "capture_screen") as capture,
                patch.object(screen_reader.cv2, "imwrite", return_value=False),
                self.assertLogs(level="ERROR") as logs,
            ):
                if stage == "capture":
                    capture.side_effect = OSError("screen unavailable")
                else:
                    capture.return_value = np.zeros((720, 1280, 3), dtype=np.uint8)
                self.assertIsNone(screen_reader.save_error_screenshot("capture"))
                self.assertIn("Could not save error screenshot", "\n".join(logs.output))

    def test_round_trip_and_new_readers_use_global_override(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "environment.json"
            original = COORDINATES["SKILL_AREA"]
            self.assertEqual(load_environment(original, path).skill_area, original)
            settings = CaptureEnvironment("Custom", (0.1, 0.2, 0.4, 0.6))
            save_environment(settings, path)
            self.assertEqual(load_environment(original, path), settings)
            with patch("src.skill_reroller.capture_environment.ENVIRONMENT_FILE", path):
                reader = ScreenReader()
                self.assertEqual(reader.skill_area, settings.skill_area)
                self.assertEqual(reader.crop_from_rect(
                    np.zeros((100, 200, 3), dtype=np.uint8), reader.skill_area,
                ).shape, (40, 60, 3))
            self.assertEqual(COORDINATES["SKILL_AREA"], original)

    def test_presets_scale_to_correct_resolution_without_changing_original_1440(self):
        self.assertEqual(SKILL_PRESETS["1440p"], COORDINATES["SKILL_AREA"])
        for key, width, height in (("1080p", 1920, 1080), ("1440p", 2560, 1440)):
            reader = ScreenReader(skill_area=SKILL_PRESETS[key])
            crop = reader.crop_from_rect(np.zeros((height, width, 3), dtype=np.uint8), reader.skill_area)
            self.assertEqual(crop.shape[:2], (68, 384) if key == "1080p" else (90, 512))

    def test_invalid_rectangles_and_malformed_settings_are_explicit(self):
        for area in ((0, 0, 0, 1), (-1, 0, 1, 1), (0, 1, 1, 0), (0, 0, float("nan"), 1)):
            with self.subTest(area=area), self.assertRaises(ValueError):
                CaptureEnvironment("Custom", area)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "environment.json"
            path.write_text("{broken")
            with self.assertRaisesRegex(ValueError, "Invalid capture environment"):
                load_environment(COORDINATES["SKILL_AREA"], path)

    def test_failed_atomic_save_preserves_previous_configuration(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "environment.json"
            first = CaptureEnvironment("1440p", SKILL_PRESETS["1440p"])
            save_environment(first, path)
            before = path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("locked")):
                with self.assertRaises(OSError):
                    save_environment(CaptureEnvironment("1080p", SKILL_PRESETS["1080p"]), path)
            self.assertEqual(path.read_bytes(), before)
            self.assertFalse(list(path.parent.glob("*.tmp")))

    def test_selector_scales_drag_and_cancels_without_saving(self):
        image = np.zeros((1440, 2560, 3), dtype=np.uint8)
        with (
            patch("src.skill_reroller.capture_region.cv2.selectROI", return_value=(640, 360, 320, 180)),
            patch("src.skill_reroller.capture_region.cv2.destroyWindow"),
        ):
            self.assertEqual(select_skill_region(image), (0.5, 0.5, 0.75, 0.75))
        with (
            patch("src.skill_reroller.capture_region.cv2.selectROI", return_value=(0, 0, 0, 0)),
            patch("src.skill_reroller.capture_region.cv2.destroyWindow"),
        ):
            self.assertIsNone(select_skill_region(image))


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class DelayTestTests(unittest.TestCase):
    def run_test(self, unrevealed, **kwargs):
        inputs, reader, ocr, sleep = Mock(), Mock(), Mock(), Mock()
        ocr.has_unrevealed_skills.side_effect = unrevealed
        results, lowest = measure_reroll_delay(inputs, reader, ocr, sleep=sleep, **kwargs)
        return results, lowest, inputs, sleep

    def test_lowers_delay_until_question_marks_and_dismisses_after_animation(self):
        results, lowest, inputs, sleep = self.run_test([False, False, True])
        self.assertEqual(results, [
            DelayStep(5.0, True), DelayStep(4.5, True), DelayStep(4.0, False, "????? still showing"),
        ])
        self.assertEqual(lowest, 4.5)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [5.0, 4.5, 4.0, 1.0])
        self.assertEqual(inputs.execute_reroll_sequence.call_count, 3)
        self.assertEqual(inputs.select_no_and_confirm.call_count, 3)

    def test_unreadable_first_step_fails_and_floor_and_stop_end_the_test(self):
        results, lowest, inputs, _ = self.run_test(RuntimeError("Could not read"))
        self.assertIsNone(lowest)
        self.assertEqual(results, [DelayStep(5.0, False, "Could not read")])
        results, lowest, inputs, _ = self.run_test(lambda image: False)
        self.assertEqual([r.delay for r in results], [5.0 - 0.5 * i for i in range(10)])
        self.assertEqual(lowest, 0.5)
        stops = iter([False, True])
        results, lowest, inputs, _ = self.run_test(lambda image: False, should_stop=lambda: next(stops))
        self.assertEqual((len(results), lowest), (1, 5.0))
        self.assertEqual(inputs.execute_reroll_sequence.call_count, 1)


class EnvironmentViewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "environment.json"
        override = patch("src.skill_reroller.capture_environment.ENVIRONMENT_FILE", self.path)
        override.start()
        self.addCleanup(override.stop)
        self.page, self.error, self.status = Mock(), Mock(), Mock()
        self.lock = threading.Lock()
        self.view = environment_view(self.page, self.lock, self.error, self.status)
        self.controls = list(walk(self.view))

    def button(self, text):
        return next(c for c in self.controls if isinstance(c, ft.ElevatedButton) and c.text == text)

    def test_delay_test_reports_minimum_and_saves_it_to_profile(self):
        save = Mock(return_value="Hunter")
        view = environment_view(self.page, self.lock, self.error, self.status, save_reroll_delay=save)
        controls = list(walk(view))
        run = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Run delay test")
        store = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Save minimum delay to profile")
        self.assertTrue(store.disabled)
        with (
            patch("src.skill_reroller.environment_view.InputManager") as inputs,
            patch("src.skill_reroller.environment_view.ScreenReader"),
            patch("src.skill_reroller.environment_view.OCRHandler") as ocr,
            patch("src.skill_reroller.environment_view.keyboard.is_pressed", return_value=False),
            patch("src.skill_reroller.environment_view.time.sleep"),
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            ocr.return_value.has_unrevealed_skills.side_effect = [False, False, False, True]
            run.on_click(None)
            inputs.return_value.focus_window.assert_called_once_with(required=True)
        text = "\n".join(c.value for c in controls if isinstance(c, ft.Text) and c.value)
        self.assertIn("Minimum workable delay: 4 s", text)
        self.assertIn("3.5 s: FAILED", text)
        self.assertIn("4 real reroll(s)", text)
        self.assertFalse(store.disabled)
        self.assertEqual(store.text, "Save 4 s to profile")
        self.assertFalse(self.lock.locked())
        store.on_click(None)
        save.assert_called_once_with(4.0)
        self.assertIn("saved to profile Hunter", self.status.call_args.args[0])

    def test_custom_selection_drafts_and_explicit_save_persists_globally(self):
        area = (0.1, 0.2, 0.5, 0.6)
        with (
            patch("src.skill_reroller.environment_view.InputManager"),
            patch("src.skill_reroller.environment_view.ScreenReader"),
            patch("src.skill_reroller.environment_view.select_skill_region", return_value=area),
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            self.button("Select custom region").on_click(None)
        self.assertFalse(self.path.exists())
        self.button("Save settings").on_click(None)
        self.assertEqual(load_environment(COORDINATES["SKILL_AREA"]).skill_area, area)
        self.error.assert_not_called()
        self.assertFalse(self.lock.locked())

    def test_test_ocr_shows_crop_and_likeness_without_persisting(self):
        crop = np.zeros((90, 512, 3), dtype=np.uint8)
        with (
            patch("src.skill_reroller.environment_view.InputManager") as inputs,
            patch("src.skill_reroller.environment_view.ScreenReader") as reader,
            patch("src.skill_reroller.environment_view.OCRHandler") as ocr,
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            reader.return_value.capture_screen.return_value = np.zeros((1440, 2560, 3), dtype=np.uint8)
            reader.return_value.crop_from_rect.return_value = crop
            ocr.return_value.extract_text.return_value = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]
            self.button("Test OCR readability").on_click(None)
            inputs.return_value.focus_window.assert_called_once_with(required=True)
            inputs.return_value.execute_reroll_sequence.assert_not_called()
        image = next(c for c in self.controls if isinstance(c, ft.Image))
        decoded = cv2.imdecode(np.frombuffer(base64.b64decode(image.src_base64), dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(decoded.shape, crop.shape)
        self.assertTrue(image.visible)
        text = "\n".join(c.value for c in self.controls if isinstance(c, ft.Text))
        self.assertIn("100.00%", text)
        self.assertIn("Both skills meet", text)
        self.assertFalse(self.path.exists())
        self.assertFalse(self.lock.locked())

    def test_failed_focus_unlocks_and_busy_save_is_rejected(self):
        with (
            patch("src.skill_reroller.environment_view.InputManager") as inputs,
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
            self.assertLogs(level="ERROR"),
        ):
            inputs.return_value.focus_window.side_effect = RuntimeError("game missing")
            self.button("Test OCR readability").on_click(None)
        self.assertIn("game missing", self.error.call_args.args[0])
        self.assertFalse(self.lock.locked())
        self.assertFalse(self.button("Test OCR readability").disabled)
        self.lock.acquire()
        self.button("Save settings").on_click(None)
        self.lock.release()
        self.assertFalse(self.path.exists())

    def test_cancelled_selection_does_not_change_fields_or_file(self):
        fields = [c for c in self.controls if isinstance(c, ft.TextField)]
        before = [field.value for field in fields]
        with (
            patch("src.skill_reroller.environment_view.InputManager"),
            patch("src.skill_reroller.environment_view.ScreenReader"),
            patch("src.skill_reroller.environment_view.select_skill_region", return_value=None),
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            self.button("Select custom region").on_click(None)
        self.assertEqual([field.value for field in fields], before)
        self.assertFalse(self.path.exists())
        self.assertFalse(self.lock.locked())

    def test_unreadable_ocr_is_explicit_not_success(self):
        with (
            patch("src.skill_reroller.environment_view.InputManager"),
            patch("src.skill_reroller.environment_view.ScreenReader") as reader,
            patch("src.skill_reroller.environment_view.OCRHandler") as ocr,
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            reader.return_value.capture_screen.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
            reader.return_value.crop_from_rect.return_value = np.zeros((68, 384, 3), dtype=np.uint8)
            ocr.return_value.extract_text.return_value = []
            self.button("Test OCR readability").on_click(None)
        text = "\n".join(c.value for c in self.controls if isinstance(c, ft.Text))
        self.assertIn("Uncertain / unreadable", text)
        self.assertIn("Primary: N/A", text)
        self.assertNotIn("Both skills meet", text)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
