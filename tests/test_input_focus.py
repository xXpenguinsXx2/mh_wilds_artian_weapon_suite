import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.skill_reroller.config import KEYBINDS
from src.skill_reroller.input_manager import InputManager, ReturnToTitleError
from src.skill_reroller.screen_reader import has_return_without_saving_highlight


class InputFocusTests(unittest.TestCase):
    def test_every_gameplay_key_requires_focus_before_sending(self):
        manager = InputManager()
        events = Mock()
        with (
            patch.object(manager, "focus_window", side_effect=lambda **kw: events.focus(**kw)),
            patch("src.skill_reroller.input_manager.pydirectinput.press", side_effect=events.press),
            patch("src.skill_reroller.input_manager.time.sleep"),
        ):
            manager.execute_reroll_sequence()
            manager.select_no_and_confirm()
            manager.cancel_selection()
        calls = events.mock_calls
        self.assertEqual(len(calls), 12)
        for offset in range(0, len(calls), 2):
            self.assertEqual(calls[offset], call.focus(required=True))
            self.assertEqual(calls[offset + 1][0], "press")
        self.assertEqual(calls[1], call.press(KEYBINDS["AUTO_SELECT"]))

    def test_return_requires_both_highlights_and_expected_labels_before_exit_keys(self):
        hsv = np.zeros((720, 1280, 3), dtype=np.uint8)
        tab, cursor, row = np.s_[146:179, 105:134], np.s_[229:239, 42:52], np.s_[217:250, 196:294]
        for area in (tab, cursor, row):
            hsv[area] = (32, 150, 210)

        for missing in (tab, cursor, row, "label", "changed", None):
            image = hsv.copy()
            if isinstance(missing, tuple):
                image[missing] = 0
            image = cv2.cvtColor(image, cv2.COLOR_HSV2BGR)
            manager = InputManager()
            with (
                self.subTest(missing=missing),
                patch.object(manager, "_require_foreground") as focus,
                patch("src.skill_reroller.input_manager.pydirectinput.press") as press,
                patch("src.skill_reroller.input_manager.time.sleep"),
                patch("src.skill_reroller.input_manager.ScreenReader") as screen,
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                patch.object(manager, "_verify_return_without_saving"),
            ):
                screen.return_value.capture_screen.side_effect = [
                    image, np.zeros_like(image) if missing == "changed" else image,
                ]
                ocr.return_value.extract_text.side_effect = [
                    ["Items & Equipment"], ["Check Pouches" if missing == "label" else "Crafting List"],
                ]
                if missing is not None:
                    with self.assertRaisesRegex(ReturnToTitleError, "could not both be verified"):
                        manager.return_to_title()
                    self.assertEqual(press.call_args_list, [call(KEYBINDS["MENU"])] * 5)
                else:
                    manager.return_to_title()
                    self.assertEqual(press.call_args_list[5], call(KEYBINDS["TAB_LEFT"]))
                    self.assertEqual(press.call_args_list[-1], call(KEYBINDS["CONFIRM"]))
                    self.assertEqual(focus.call_count, press.call_count + 2)

    def test_final_no_save_guard_requires_both_frames_and_exact_dialog_labels(self):
        expected = [["Return to the title screen?"], ["Return without Saving"]] * 2
        for failure in ("highlight", "save", "prompt", "second_frame", "changed_after_ocr", "focus", None):
            manager = InputManager()
            labels = [line.copy() for line in expected]
            if failure == "save":
                labels[1] = ["Save and Return"]
            if failure == "prompt":
                labels[0] = ["Save your progress?"]
            with (
                self.subTest(failure=failure),
                patch.object(manager, "_verify_default_menu"),
                patch.object(manager, "_press") as press,
                patch.object(manager, "_require_foreground") as focus,
                patch("src.skill_reroller.input_manager.ScreenReader") as screen,
                patch("src.skill_reroller.input_manager.has_return_without_saving_highlight") as highlight,
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
            ):
                highlight.side_effect = [
                    failure != "highlight", failure != "second_frame", failure != "changed_after_ocr",
                ]
                ocr.return_value.extract_text.side_effect = labels
                if failure == "focus":
                    focus.side_effect = [None, None, ReturnToTitleError("Game lost focus")]
                if failure is None:
                    manager.return_to_title()
                    self.assertEqual(press.call_count, 12)
                    self.assertEqual([c.args[0] for c in press.call_args_list[-2:]],
                                     [KEYBINDS["CONFIRM"]] * 2)
                    self.assertEqual(screen.return_value.capture_screen.call_count, 3)
                    self.assertEqual(ocr.return_value.extract_text.call_count, 4)
                else:
                    with self.assertRaises(ReturnToTitleError):
                        manager.return_to_title()
                    self.assertEqual(press.call_count, 10)
                    self.assertEqual(press.call_args.args[0], KEYBINDS["DOWN"])

    def test_no_save_highlight_rejects_neighbors_missing_border_and_unsupported_screen(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        color = cv2.cvtColor(np.uint8([[[32, 150, 210]]]), cv2.COLOR_HSV2BGR)[0, 0]

        def fill(rect):
            x1, y1, x2, y2 = rect
            image[round(y1 * 720):round(y2 * 720), round(x1 * 1280):round(x2 * 1280)] = color

        fill((0.354, 0.598, 0.646, 0.606))
        self.assertFalse(has_return_without_saving_highlight(image))
        fill((0.354, 0.645, 0.646, 0.653))
        self.assertTrue(has_return_without_saving_highlight(image))
        for rect in ((0.354, 0.540, 0.646, 0.548), (0.354, 0.659, 0.646, 0.667)):
            with self.subTest(neighbor=rect):
                clean = image.copy()
                fill(rect)
                self.assertFalse(has_return_without_saving_highlight(image))
                image[:] = clean
        for invalid in (image[:400], image[:, :1000], image[:, :, 0]):
            self.assertFalse(has_return_without_saving_highlight(invalid))

    def test_focus_loss_between_keys_is_recovered_and_verified(self):
        with (
            patch("src.skill_reroller.input_manager.ctypes.windll.user32") as windows,
            patch("src.skill_reroller.input_manager.pydirectinput.press") as press,
            patch("src.skill_reroller.input_manager.time.sleep"),
        ):
            windows.FindWindowW.return_value = 123
            windows.GetForegroundWindow.side_effect = [123, 123, 456, 123]
            manager = InputManager()
            with patch.object(manager, "_force_focus") as focus:
                manager._press("g")
                focus.assert_not_called()
                manager._press("space")
                focus.assert_called_once_with(123)
            self.assertEqual(press.call_args_list, [call("g"), call("space")])

    def test_missing_or_unfocusable_window_blocks_keys(self):
        for handle in (0, 123):
            with (
                self.subTest(handle=handle),
                patch("src.skill_reroller.input_manager.ctypes.windll.user32") as windows,
                patch("src.skill_reroller.input_manager.pydirectinput.press") as press,
                patch.object(InputManager, "_force_focus"),
            ):
                windows.FindWindowW.return_value = handle
                windows.GetForegroundWindow.return_value = 456
                with self.assertLogs(level="ERROR"), self.assertRaises(RuntimeError):
                    InputManager().execute_reroll_sequence()
                press.assert_not_called()

    def test_key_failure_aborts_sequence_instead_of_continuing(self):
        with (
            patch.object(InputManager, "focus_window"),
            patch("src.skill_reroller.input_manager.pydirectinput.press", side_effect=OSError("input failed")) as press,
        ):
            with self.assertLogs(level="ERROR"), self.assertRaisesRegex(OSError, "input failed"):
                InputManager().execute_reroll_sequence()
            press.assert_called_once()
