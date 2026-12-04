import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import cv2
import numpy as np

from src.skill_reroller.capture_batch import save_capture
from src.skill_reroller.game_logic import GameLogic


class CaptureTimingTests(unittest.TestCase):
    def test_alt_q_finishes_started_capture_before_stopping(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        for stage in ("reroll", "animation", "animation_end", "screenshot"):
            for attempts in (1, 3):
                with self.subTest(stage=stage, attempts=attempts), TemporaryDirectory() as temp:
                    clock = [0.0]
                    pressed = [False]
                    folder = Path(temp) / "Bow" / "Fire"
                    path = folder / "abcdef_Bo_Fi_897.png"

                    def sleep(duration):
                        clock[0] += duration
                        if stage == "animation":
                            pressed[0] = 0.1 <= clock[0] < 0.3
                        elif stage == "animation_end" and clock[0] >= 5:
                            pressed[0] = True
                        elif stage == "reroll" and clock[0] >= 0.3:
                            pressed[0] = False

                    def reroll():
                        if stage == "reroll":
                            pressed[0] = True

                    def screenshot():
                        self.assertGreaterEqual(clock[0], 5.0)
                        if stage == "screenshot":
                            pressed[0] = True
                        return image

                    def dismiss():
                        self.assertTrue(path.is_file())
                        self.assertEqual(game.captures_saved, 1)

                    with (
                        patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                        patch("src.skill_reroller.game_logic.InputManager") as inputs,
                        patch("src.skill_reroller.game_logic.ScreenReader") as reader,
                        patch("src.skill_reroller.game_logic.time.time", side_effect=lambda: clock[0]),
                        patch("src.skill_reroller.game_logic.time.sleep", side_effect=sleep),
                        patch("src.skill_reroller.game_logic.keyboard.is_pressed", side_effect=lambda key: pressed[0]),
                    ):
                        ocr.return_value.has_unrevealed_skills.return_value = False
                        inputs.return_value.execute_reroll_sequence.side_effect = reroll
                        inputs.return_value.select_no_and_confirm.side_effect = dismiss
                        reader.return_value.get_skill_area_image.side_effect = screenshot
                        game = GameLogic(
                            max_attempts=attempts, weapon_name="Bow", weapon_element="Fire",
                            output_dir=temp, capture_start_index=897, profile_suffix="abcdef",
                            return_to_title=True,
                        )
                        game.run()
                        self.assertTrue(game.stop_requested)
                        self.assertEqual(game.captures_saved, 1)
                        self.assertTrue(path.is_file())
                        self.assertEqual(len(list(folder.glob("*.png"))), 1)
                        inputs.return_value.execute_reroll_sequence.assert_called_once()
                        inputs.return_value.select_no_and_confirm.assert_called_once()
                        inputs.return_value.return_to_title.assert_not_called()

    def test_alt_q_before_reroll_does_not_start_capture(self):
        with (
            TemporaryDirectory() as temp,
            patch("src.skill_reroller.game_logic.OCRHandler"),
            patch("src.skill_reroller.game_logic.InputManager") as inputs,
            patch("src.skill_reroller.game_logic.ScreenReader") as reader,
            patch("src.skill_reroller.game_logic.keyboard.is_pressed", return_value=True),
        ):
            game = GameLogic(
                max_attempts=2, weapon_name="Bow", weapon_element="Fire",
                output_dir=temp, capture_start_index=897,
            )
            game.run()
            self.assertTrue(game.stop_requested)
            self.assertEqual(game.captures_saved, 0)
            inputs.return_value.execute_reroll_sequence.assert_not_called()
            reader.return_value.get_skill_area_image.assert_not_called()
            inputs.return_value.return_to_title.assert_not_called()

    def test_target_search_saves_every_capture_and_stops_before_dismissal(self):
        for stop_on_match in (False, True):
            with self.subTest(stop_on_match=stop_on_match), TemporaryDirectory() as temp:
                with (
                    patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                    patch("src.skill_reroller.game_logic.InputManager") as inputs,
                    patch("src.skill_reroller.game_logic.ScreenReader") as reader,
                    patch.object(GameLogic, "_check_stop_key", return_value=False),
                    patch.object(GameLogic, "_sleep_with_check", return_value=False),
                ):
                    ocr.return_value.has_unrevealed_skills.return_value = False
                    skills = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]
                    ocr.return_value.extract_text.return_value = skills
                    reader.return_value.get_skill_area_image.return_value = np.zeros((90, 512, 3), dtype=np.uint8)
                    game = GameLogic(
                        max_attempts=2, weapon_name="Bow", weapon_element="Ice",
                        output_dir=temp, capture_start_index=897,
                        target_combination=[skills],
                        stop_on_match=stop_on_match, return_to_title=True,
                        profile_suffix="abcdef",
                    )
                    game.run()
                    expected = 1 if stop_on_match else 2
                    self.assertEqual(game.captures_saved, expected)
                    self.assertEqual(len(list((Path(temp) / "Bow" / "Ice").glob("*.png"))), expected)
                    self.assertTrue((Path(temp) / "Bow" / "Ice" / "abcdef_Bo_Ic_897.png").exists())
                    self.assertEqual(inputs.return_value.select_no_and_confirm.call_count, 0 if stop_on_match else 2)
                    self.assertEqual(inputs.return_value.return_to_title.call_count, 0 if stop_on_match else 1)

    def test_requested_count_runs_without_reading_materials(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        with (
            TemporaryDirectory() as temp,
            patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
            patch("src.skill_reroller.game_logic.InputManager") as inputs,
            patch("src.skill_reroller.game_logic.ScreenReader") as reader,
            patch.object(GameLogic, "_check_stop_key", return_value=False),
            patch.object(GameLogic, "_sleep_with_check", return_value=False),
        ):
            ocr.return_value.has_unrevealed_skills.return_value = False
            reader.return_value.get_skill_area_image.return_value = image
            reader.return_value.capture_screen.side_effect = AssertionError("Material scan")
            verified = []
            game = GameLogic(
                max_attempts=3, weapon_name="Bow", weapon_element="Fire",
                output_dir=temp, capture_start_index=897,
                on_capture_saved=verified.append,
            )
            game.run()
            self.assertEqual(game.max_attempts, 3)
            self.assertEqual(verified, [897, 898, 899])
            self.assertEqual(game.captures_saved, 3)
            self.assertEqual(inputs.return_value.execute_reroll_sequence.call_count, 3)
            inputs.return_value.return_to_title.assert_called_once()
            reader.return_value.capture_screen.assert_not_called()
            ocr.return_value.extract_text.assert_not_called()

    def test_runtime_error_keeps_target_and_completed_captures(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        for attempts in (3, 0):
            with (
                self.subTest(attempts=attempts),
                TemporaryDirectory() as temp,
                patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                patch("src.skill_reroller.game_logic.InputManager") as inputs,
                patch("src.skill_reroller.game_logic.ScreenReader") as reader,
                patch.object(GameLogic, "_check_stop_key", return_value=False),
                patch.object(GameLogic, "_sleep_with_check", return_value=False),
            ):
                ocr.return_value.has_unrevealed_skills.return_value = False
                reader.return_value.get_skill_area_image.side_effect = [
                    image, RuntimeError("reroll failed"),
                ]
                verified = []
                game = GameLogic(
                    max_attempts=attempts, weapon_name="Bow", weapon_element="Fire",
                    output_dir=temp, capture_start_index=897,
                    on_capture_saved=verified.append,
                )
                with self.assertLogs(level="ERROR"), self.assertRaisesRegex(
                    RuntimeError, "reroll failed",
                ):
                    game.run()
                self.assertEqual(game.max_attempts, attempts)
                self.assertEqual(verified, [897])
                self.assertEqual(game.captures_saved, 1)
                self.assertTrue(game.stop_requested)
                self.assertTrue((Path(temp) / "Bow" / "Fire" / "Run_Index897.png").is_file())
                self.assertEqual(inputs.return_value.execute_reroll_sequence.call_count, 2)
                inputs.return_value.select_no_and_confirm.assert_called_once()
                inputs.return_value.return_to_title.assert_not_called()

    def test_zero_attempts_runs_until_stop_requested(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        with (
            TemporaryDirectory() as temp,
            patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
            patch("src.skill_reroller.game_logic.InputManager") as inputs,
            patch("src.skill_reroller.game_logic.ScreenReader") as reader,
            patch("src.skill_reroller.game_logic.keyboard.is_pressed", return_value=False),
            patch.object(GameLogic, "_sleep_with_check", return_value=False),
        ):
            ocr.return_value.has_unrevealed_skills.return_value = False
            reader.return_value.get_skill_area_image.return_value = image
            game = GameLogic(
                max_attempts=0, weapon_name="Bow", weapon_element="Fire",
                output_dir=temp, capture_start_index=897,
            )

            def stop_after_two():
                if game.captures_saved == 2:
                    game.stop_requested = True

            inputs.return_value.select_no_and_confirm.side_effect = stop_after_two
            game.run()
            self.assertEqual(game.max_attempts, 0)
            self.assertEqual(game.captures_saved, 2)
            self.assertEqual(inputs.return_value.execute_reroll_sequence.call_count, 2)
            inputs.return_value.return_to_title.assert_not_called()

    def test_live_outputs_do_not_create_dated_directories(self):
        with TemporaryDirectory() as temp:
            with (
                patch("src.skill_reroller.game_logic.OCRHandler"),
                patch("src.skill_reroller.game_logic.InputManager"),
                patch("src.skill_reroller.game_logic.ScreenReader") as reader,
            ):
                reader.return_value.capture_screen.return_value = np.zeros((90, 512, 3), dtype=np.uint8)
                game = GameLogic(
                    weapon_name="Bow", weapon_element="Fire", output_dir=temp,
                    character_name="Hunter", timestamp="20261118",
                )
                game._save_screenshot(["Skill"])
                game._generate_report()
                self.assertEqual([p.name for p in Path(temp).iterdir()], ["Bow"])
                folder = Path(temp) / "Bow" / "Fire"
                self.assertTrue(list(folder.glob("Hunter_20261118_*.jpg")))
                self.assertTrue(list(folder.glob("Hunter_20261118_*.md")))
                self.assertFalse(any(p.is_dir() for p in folder.iterdir()))

    def test_alt_q_preserves_saved_count_and_skips_return_to_title(self):
        with TemporaryDirectory() as temp:
            with (
                patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                patch("src.skill_reroller.game_logic.InputManager") as inputs,
                patch("src.skill_reroller.game_logic.ScreenReader") as reader,
                patch.object(GameLogic, "_sleep_with_check", return_value=False),
                patch("src.skill_reroller.game_logic.keyboard.is_pressed", return_value=False) as pressed,
            ):
                ocr.return_value.has_unrevealed_skills.return_value = False
                reader.return_value.get_skill_area_image.return_value = np.zeros((90, 512, 3), dtype=np.uint8)
                inputs.return_value.select_no_and_confirm.side_effect = lambda: setattr(pressed, "return_value", True)
                game = GameLogic(
                    max_attempts=3, weapon_name="Bow", weapon_element="Ice",
                    output_dir=temp, capture_start_index=897,
                )
                game.run()
                self.assertTrue(game.stop_requested)
                self.assertEqual(game.captures_saved, 1)
                self.assertTrue((Path(temp) / "Bow" / "Ice" / "Run_Index897.png").exists())
                inputs.return_value.return_to_title.assert_not_called()

    def test_capture_waits_for_animation_and_proceeds_after_save(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        verified = []
        steps = []
        with TemporaryDirectory() as temp:
            with (
                patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                patch("src.skill_reroller.game_logic.InputManager") as inputs,
                patch.object(GameLogic, "_check_stop_key", return_value=False),
                patch.object(GameLogic, "_sleep_with_check", return_value=False) as wait,
                patch(
                    "src.skill_reroller.game_logic.ScreenReader"
                ) as reader,
            ):
                ocr.return_value.has_unrevealed_skills.return_value = False
                reader.return_value.get_skill_area_image.return_value = image
                game = GameLogic(
                    max_attempts=2, return_to_title=False,
                    weapon_name="Bow", weapon_element="Ice",
                    output_dir=temp, capture_start_index=897,
                    on_capture_saved=verified.append,
                    on_capture_step=steps.append,
                )

                def verify_save_before_next_input():
                    index = 896 + game.captures_saved
                    self.assertEqual(verified[-1], index)
                    self.assertEqual(steps[-1], "Acquiring")
                    path = Path(temp) / "Bow" / "Ice" / f"Run_Index{index}.png"
                    decoded = cv2.imdecode(
                        np.frombuffer(path.read_bytes(), dtype=np.uint8),
                        cv2.IMREAD_COLOR,
                    )
                    np.testing.assert_array_equal(decoded, image)

                inputs.return_value.select_no_and_confirm.side_effect = (
                    verify_save_before_next_input
                )
                game.run()
                self.assertEqual(verified, [897, 898])
                self.assertEqual(steps, [
                    "Acquiring", "Validating", "Acquiring",
                ] * 2)
                self.assertEqual(wait.call_args_list, [
                    call(5.0, finish_on_stop=True), call(5.0, finish_on_stop=True),
                ])
                self.assertEqual(game.captures_saved, 2)
                self.assertEqual(
                    inputs.return_value.select_no_and_confirm.call_count, 2
                )

    def test_failed_save_stops_before_next_input(self):
        verified = Mock()
        with TemporaryDirectory() as temp:
            with (
                patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                patch("src.skill_reroller.game_logic.InputManager") as inputs,
                patch.object(GameLogic, "_check_stop_key", return_value=False),
                patch.object(GameLogic, "_sleep_with_check", return_value=False),
                patch(
                    "src.skill_reroller.game_logic.save_capture",
                    side_effect=OSError("disk full"),
                ),
            ):
                ocr.return_value.has_unrevealed_skills.return_value = False
                game = GameLogic(
                    max_attempts=2, weapon_name="Bow", weapon_element="Ice",
                    output_dir=temp, capture_start_index=1,
                    on_capture_saved=verified,
                )
                with self.assertLogs(level="ERROR"), self.assertRaises(OSError):
                    game.run()
                inputs.return_value.select_no_and_confirm.assert_not_called()
                inputs.return_value.return_to_title.assert_not_called()
                self.assertEqual(game.captures_saved, 0)
                verified.assert_not_called()

    def test_question_marks_stop_run_and_keep_diagnostic_only(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        verified = Mock()
        with TemporaryDirectory() as temp:
            with (
                patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                patch("src.skill_reroller.game_logic.InputManager") as inputs,
                patch("src.skill_reroller.game_logic.ScreenReader") as reader,
                patch.object(GameLogic, "_check_stop_key", return_value=False),
                patch.object(GameLogic, "_sleep_with_check", return_value=False),
            ):
                ocr.return_value.has_unrevealed_skills.return_value = True
                reader.return_value.get_skill_area_image.return_value = image
                game = GameLogic(
                    max_attempts=2, weapon_name="Bow", weapon_element="Ice",
                    output_dir=temp, capture_start_index=897,
                    on_capture_saved=verified,
                )
                with self.assertLogs(level="ERROR"), self.assertRaisesRegex(
                    RuntimeError, "Question-mark"
                ):
                    game.run()
                inputs.return_value.execute_reroll_sequence.assert_called_once()
                inputs.return_value.select_no_and_confirm.assert_not_called()
                inputs.return_value.return_to_title.assert_not_called()
                folder = Path(temp) / "Bow" / "Ice"
                self.assertTrue((folder / "diagnostics" / "Run_Index897.png").is_file())
                self.assertFalse((folder / "Run_Index897.png").exists())
                self.assertEqual(game.captures_saved, 0)
                verified.assert_not_called()

    def test_short_write_removes_partial_png(self):
        with TemporaryDirectory() as temp:
            file = Mock()
            file.__enter__ = Mock(return_value=file)
            file.__exit__ = Mock(return_value=False)
            file.name = str(Path(temp) / ".capture-test.tmp")
            file.write.return_value = 1
            with patch("src.skill_reroller.capture_batch.NamedTemporaryFile", return_value=file):
                with self.assertRaises(OSError):
                    save_capture(
                        Path(temp), 1, np.zeros((90, 512, 3), dtype=np.uint8)
                    )
            self.assertFalse((Path(temp) / "Run_Index1.png").exists())

    def test_failed_replacement_preserves_old_snapshot(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            path = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8))
            original = path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("disk error")):
                with self.assertRaisesRegex(OSError, "disk error"):
                    save_capture(folder, 1, np.ones((90, 512, 3), dtype=np.uint8))
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(list(folder.glob(".capture-*.tmp")))

    def test_live_mode_keeps_animation_wait(self):
        with TemporaryDirectory() as temp:
            with (
                patch("src.skill_reroller.game_logic.OCRHandler"),
                patch("src.skill_reroller.game_logic.InputManager"),
                patch.object(GameLogic, "_check_stop_key", return_value=False),
                patch.object(GameLogic, "_sleep_with_check", return_value=True) as wait,
                patch.object(GameLogic, "_finalize"),
            ):
                game = GameLogic(max_attempts=1, output_dir=temp)
                game.run()
                wait.assert_called_once()


if __name__ == "__main__":
    unittest.main()
