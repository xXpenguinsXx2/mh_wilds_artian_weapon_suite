import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import flet as ft
import numpy as np

from src.skill_reroller.gui import create_app
from src.skill_reroller.input_manager import InputManager
from src.skill_reroller.profiles import ProfileStore


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class ManualCaptureTests(unittest.TestCase):
    def test_required_focus_rejects_missing_or_unfocused_game(self):
        with (
            patch("src.skill_reroller.input_manager.require_automation"),
            patch("src.skill_reroller.input_manager.ctypes.windll", create=True) as native,
            patch.object(InputManager, "_force_focus") as focus,
        ):
            windows = native.user32
            manager = InputManager()
            windows.FindWindowW.return_value = 0
            with self.assertLogs(level="ERROR"), self.assertRaisesRegex(RuntimeError, "not found"):
                manager.focus_window(required=True)
            focus.assert_not_called()
            windows.FindWindowW.return_value = 123
            windows.GetForegroundWindow.return_value = 456
            with self.assertLogs(level="ERROR"), self.assertRaisesRegex(RuntimeError, "Could not focus"):
                manager.focus_window(required=True)
            windows.GetForegroundWindow.return_value = 123
            manager.focus_window(required=True)
            focus.assert_called_with(123)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = ProfileStore(self.root).create("Hunter")
        output = patch("src.skill_reroller.gui.OUTPUT_DIR", str(self.root))
        output.start()
        self.addCleanup(output.stop)
        self.page = Mock(views=[], route="/reroll")
        create_app(self.page)
        self.page.on_route_change(None)
        self.controls = list(walk(self.page.views[0]))
        self.manual = next(c for c in self.controls if isinstance(c, ft.ElevatedButton) and c.text == "Manual Capture")
        self.resume = self.field("Temporary Position (TP)")
        self.resolved = self.field("Global Position (GP)")
        for label, value in (("Weapon type", "Bow"), ("Element / status", "Fire")):
            control = next(c for c in self.controls if isinstance(c, ft.Dropdown) and c.label == label)
            control.value = value

    def field(self, label):
        return next(c for c in self.controls if isinstance(c, ft.TextField) and c.label == label)

    def test_exact_index_fallback_overwrite_and_next_auto_index(self):
        image = np.full((90, 512, 3), 123, dtype=np.uint8)
        with (
            patch("src.skill_reroller.gui.InputManager") as inputs,
            patch("src.skill_reroller.gui.ScreenReader") as reader,
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            reader.return_value.get_skill_area_image.return_value = image
            self.resolved.value = "896"
            for resume, expected in (("", 896), ("897", 897), ("897", 897)):
                self.resume.value = resume
                self.manual.on_click(None)
                path = self.profile.output_dir(self.root) / "Bow" / "Fire" / f"{self.profile.folder}_Bo_Fi_{expected}.png"
                self.assertTrue(path.is_file())
                np.testing.assert_array_equal(cv2.imread(str(path)), image)
                self.assertEqual(self.resume.value, str(expected + 1))
                self.assertEqual(self.resolved.value, "896")
                self.assertFalse(self.manual.disabled)
                self.assertEqual(self.manual.text, "Manual Capture")
            inputs.return_value.focus_window.assert_called_with(required=True)
            inputs.return_value.execute_reroll_sequence.assert_not_called()
            inputs.return_value.select_no_and_confirm.assert_not_called()
            inputs.return_value.return_to_title.assert_not_called()

    def test_invalid_indices_do_not_capture(self):
        with patch("src.skill_reroller.gui.ScreenReader") as reader:
            for resume, resolved in (("0", "896"), ("-1", "896"), ("bad", "896"), ("", "0")):
                self.resume.value = resume
                self.resolved.value = resolved
                self.manual.on_click(None)
                self.assertEqual(self.resume.value, resume)
            reader.assert_not_called()

    def test_failed_focus_crop_or_save_preserves_index_and_unlocks(self):
        for stage in ("focus", "empty", "save"):
            with (
                self.subTest(stage=stage),
                patch("src.skill_reroller.gui.InputManager") as inputs,
                patch("src.skill_reroller.gui.ScreenReader") as reader,
                patch("src.skill_reroller.gui.save_capture") as save,
                patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
            ):
                self.resume.value = "897"
                reader.return_value.get_skill_area_image.return_value = np.zeros((90, 512, 3), dtype=np.uint8)
                if stage == "focus":
                    inputs.return_value.focus_window.side_effect = RuntimeError("game not found")
                elif stage == "empty":
                    reader.return_value.get_skill_area_image.return_value = np.zeros((1, 1, 3), dtype=np.uint8)
                else:
                    save.side_effect = OSError("disk full")
                with self.assertLogs(level="ERROR"):
                    self.manual.on_click(None)
                self.assertEqual(self.resume.value, "897")
                self.assertFalse(self.manual.disabled)
                if stage != "save":
                    save.assert_not_called()
                self.assertIn("Manual capture failed", self.page.open.call_args.args[0].content.value)

    def test_manual_capture_is_exclusive_with_other_workers(self):
        threads = []
        with (
            patch("src.skill_reroller.gui.ScreenReader") as reader,
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: threads.append(target) or Mock()),
        ):
            self.resume.value = "897"
            self.manual.on_click(None)
            self.assertTrue(self.manual.disabled)
            run = next(c for c in self.controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
            process = next(c for c in self.controls if isinstance(c, ft.ElevatedButton) and c.text == "Process Captured Images")
            self.assertTrue(run.disabled)
            self.assertTrue(process.disabled)
            self.manual.on_click(None)
            self.assertEqual(len(threads), 1)
            reader.assert_not_called()
            game.assert_not_called()


if __name__ == "__main__":
    unittest.main()
