import unittest
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.skill_reroller.config import KEYBINDS
from src.skill_reroller.input_manager import InputManager, ReturnToTitleError
from src.skill_reroller.screen_reader import (
    has_return_without_saving_highlight, menu_cursor_text_regions,
)


class InputFocusTests(unittest.TestCase):
    def setUp(self):
        for target in ("require_automation", "pydirectinput", "ctypes.windll"):
            hardware = patch("src.skill_reroller.input_manager." + target, create=True)
            hardware.start()
            self.addCleanup(hardware.stop)
        screenshots = patch("src.skill_reroller.input_manager.save_error_screenshot", create=True)
        self.error_screenshot = screenshots.start()
        self.addCleanup(screenshots.stop)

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

    def test_cursor_text_regions_follow_dot_and_never_exceed_quarter_width(self):
        color = cv2.cvtColor(np.uint8([[[32, 150, 255]]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()
        for h, w in ((720, 1280), (1080, 1920), (1440, 2560)):
            for fraction in (0.04, 0.4, 0.9):
                with self.subTest(height=h, x=fraction):
                    image = np.full((h, w, 3), (100, 50, 20), dtype=np.uint8)
                    center = (round(w * fraction), round(h * 0.4))
                    radius = round(h * 0.009)
                    cv2.circle(image, center, radius, color, -1)
                    cv2.circle(image, center, radius // 3, (255, 255, 255), -1)
                    cv2.rectangle(image, (w // 2, h // 8), (w // 2 + 80, h // 8 + 5), color, -1)
                    regions = menu_cursor_text_regions(image)
                    self.assertEqual(len(regions), 1)
                    x1, y1, x2, y2 = regions[0]
                    self.assertGreater(x1, center[0] + radius)
                    self.assertLessEqual(x2 - x1, w // 4)
                    self.assertLess(y1, center[1] - radius)
                    self.assertGreater(y2, center[1] + radius)
                    self.assertLessEqual(y2 - y1, h * 0.08)
                    self.assertLessEqual(x2, w)
        self.assertEqual(menu_cursor_text_regions(np.zeros((400, 800, 3), dtype=np.uint8)), [])

    def test_menu_selection_requires_one_valid_label_at_a_stable_cursor(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        rect = (65, 215, 385, 250)
        cases = (
            ("crafting", [[rect]], [["Crafting List"]], False),
            ("return", [[rect], [rect]], [[" Return to  Title Screen "], ["RETURN TO TITLE SCREEN"]], True),
            ("unknown", [[rect]], [["Check Pouches"]], False),
            ("empty_ocr", [[rect]], [[]], False),
            ("no_dot", [[]], [], False),
            ("ambiguous", [[rect, (65, 260, 385, 295)]],
             [["Return to Title Screen"], ["Return to Title Screen"]], False),
            ("changed_label", [[rect], [rect]],
             [["Return to Title Screen"], ["Check Pouches"]], False),
            ("moved_dot", [[rect], [(65, 270, 385, 305)]], [["Return to Title Screen"]] * 2, False),
        )
        for name, regions, texts, expected in cases:
            manager = InputManager()
            with (
                self.subTest(case=name),
                patch.object(manager, "_require_foreground"),
                patch("src.skill_reroller.input_manager.menu_cursor_text_regions", side_effect=regions),
            ):
                screen = Mock()
                screen.capture_screen.return_value = image
                ocr = Mock()
                ocr.extract_text.side_effect = texts
                self.assertEqual(manager._verify_menu_selection(screen, ocr), expected)
                for crop_call in ocr.extract_text.call_args_list:
                    self.assertEqual(crop_call.args[0].shape, (35, 320, 3))

    def test_return_routes_from_cursor_label_and_rechecks_after_navigation(self):
        for initial, second_check in (
            (False, True),
            (False, False),
            (True, None),
        ):
            manager = InputManager()
            with (
                self.subTest(initial=initial, after_navigation=second_check),
                patch.object(manager, "_press") as press,
                patch("src.skill_reroller.input_manager.ScreenReader"),
                patch("src.skill_reroller.ocr_handler.OCRHandler"),
                patch.object(manager, "_verify_menu_selection",
                             side_effect=[initial, second_check]) as identify,
                patch.object(manager, "_verify_return_without_saving") as no_save,
            ):
                if second_check is False:
                    with self.assertRaisesRegex(ReturnToTitleError, "Expected Return to Title Screen"):
                        manager.return_to_title()
                    no_save.assert_not_called()
                    expected = [KEYBINDS["MENU"]] * 5 + [KEYBINDS["TAB_LEFT"]] + [KEYBINDS["UP"]] * 2
                else:
                    manager.return_to_title()
                    expected = [KEYBINDS["MENU"]] * 5
                    if not initial:
                        expected += [KEYBINDS["TAB_LEFT"]] + [KEYBINDS["UP"]] * 2
                    expected += [KEYBINDS["CONFIRM"], KEYBINDS["DOWN"]] + [KEYBINDS["CONFIRM"]] * 2
                    no_save.assert_called_once()
                self.assertEqual([c.args[0] for c in press.call_args_list], expected)
                self.assertEqual(identify.call_count, 1 if initial else 2)
                self.assertTrue(all(c.kwargs["refocus"] is False for c in press.call_args_list))

    def test_unknown_initial_label_navigates_then_checks_actual_cursor(self):
        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        rect = (65, 215, 385, 250)
        for second_label in ("Return to Title Screen", "Check Pouches"):
            manager = InputManager()
            with (
                self.subTest(second_label=second_label),
                patch.object(manager, "_press") as press,
                patch.object(manager, "_require_foreground"),
                patch("src.skill_reroller.input_manager.ScreenReader") as screen,
                patch("src.skill_reroller.input_manager.menu_cursor_text_regions", return_value=[rect]),
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                patch.object(manager, "_verify_return_without_saving") as no_save,
            ):
                screen.return_value.capture_screen.return_value = image
                ocr.return_value.extract_text.side_effect = [
                    ["Check Pouches"], [second_label], [second_label],
                ]
                if second_label == "Check Pouches":
                    with self.assertRaisesRegex(ReturnToTitleError, "Expected Return to Title Screen"):
                        manager.return_to_title()
                    no_save.assert_not_called()
                    expected = [KEYBINDS["MENU"]] * 5 + [KEYBINDS["TAB_LEFT"]] + [KEYBINDS["UP"]] * 2
                else:
                    manager.return_to_title()
                    no_save.assert_called_once()
                    expected = ([KEYBINDS["MENU"]] * 5 + [KEYBINDS["TAB_LEFT"]] + [KEYBINDS["UP"]] * 2
                                + [KEYBINDS["CONFIRM"], KEYBINDS["DOWN"]] + [KEYBINDS["CONFIRM"]] * 2)
                self.assertEqual([c.args[0] for c in press.call_args_list], expected)

    def test_failed_return_saves_diagnostic_without_sending_exit_keys(self):
        manager = InputManager()
        with (
            patch.object(manager, "_press") as press,
            patch("src.skill_reroller.ocr_handler.OCRHandler"),
            patch.object(manager, "_verify_menu_selection", side_effect=ReturnToTitleError("Menu mismatch")),
            self.assertRaisesRegex(ReturnToTitleError, "Menu mismatch"),
        ):
            manager.return_to_title()
        self.assertEqual([c.args[0] for c in press.call_args_list], [KEYBINDS["MENU"]] * 5)
        self.error_screenshot.assert_called_once_with("return_to_title")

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
                patch.object(manager, "_verify_menu_selection",
                             side_effect=[False, True]),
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
