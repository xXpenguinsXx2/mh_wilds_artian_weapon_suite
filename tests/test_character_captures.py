import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import cv2

from src.skill_reroller.capture_batch import (
    capture_folder,
    capture_path,
    character_table_filename,
    process_captures,
    save_capture,
    validate_character_name,
)
from src.skill_reroller.game_logic import GameLogic
from src.skill_reroller.table_manager import TableManager


class CharacterCaptureTests(unittest.TestCase):
    def test_validation_preserves_names_and_rejects_unsafe_paths(self):
        self.assertEqual(validate_character_name(" Hunter One "), "Hunter One")
        for name in ["", "../Hunter", "Hunter\\Other", "Hunter?", "Hunter.", "x" * 101]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_character_name(name)

    def test_processing_keeps_characters_and_legacy_separate(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            for name in ["Hunter One", "Hunter Two", None]:
                save_capture(folder, 897, image, name)
            save_capture(folder, 899, image, "Hunter One")
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = [
                    "Jin Dahaad's Revolt", "Buttery Leathercraft"
                ]
                self.assertEqual(process_captures(root, "Bow", "Ice", "Hunter One"), (2, 0))
                self.assertEqual(ocr.return_value.extract_text.call_count, 2)
                self.assertFalse((root / character_table_filename("Hunter Two")).exists())
                self.assertFalse((root / character_table_filename()).exists())
                self.assertEqual(process_captures(root, "Bow", "Ice", "Hunter Two"), (1, 0))
                self.assertEqual(process_captures(root, "Bow", "Ice"), (1, 0))
            first = TableManager(root, character_table_filename("Hunter One"))
            second = TableManager(root, character_table_filename("Hunter Two"))
            self.assertEqual(set(first.data), {897, 899})
            self.assertEqual(set(second.data), {897})
            self.assertTrue((folder / "Hunter One_Idx_897.png").exists())
            replacement = np.full_like(image, 255)
            path = save_capture(folder, 897, replacement, "Hunter One")
            np.testing.assert_array_equal(cv2.imread(str(path)), replacement)

    def test_named_run_uses_character_prefix_and_allows_other_character_index(self):
        image = np.zeros((90, 512, 3), dtype=np.uint8)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            save_capture(folder, 897, image, "Other")
            with (
                patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
                patch("src.skill_reroller.game_logic.InputManager") as inputs,
                patch("src.skill_reroller.game_logic.ScreenReader") as reader,
                patch.object(GameLogic, "_calculate_available_attempts", return_value=2),
                patch.object(GameLogic, "_check_stop_key", return_value=False),
                patch.object(GameLogic, "_sleep_with_check", return_value=False),
            ):
                ocr.return_value.has_unrevealed_skills.return_value = False
                reader.return_value.get_skill_area_image.return_value = image
                game = GameLogic(
                    max_attempts=2, return_to_title=False, weapon_name="Bow",
                    weapon_element="Ice", output_dir=root, capture_start_index=897,
                    character_name="Hunter",
                )
                game.run()
                self.assertTrue(capture_path(folder, 897, "Hunter").exists())
                self.assertTrue(capture_path(folder, 898, "Hunter").exists())
                self.assertEqual(game.captures_saved, 2)
                inputs.return_value.execute_reroll_sequence.reset_mock()
                replacement = np.full_like(image, 255)
                reader.return_value.get_skill_area_image.return_value = replacement
                game.run()
                self.assertEqual(inputs.return_value.execute_reroll_sequence.call_count, 2)
                np.testing.assert_array_equal(
                    cv2.imread(str(capture_path(folder, 897, "Hunter"))), replacement
                )


if __name__ == "__main__":
    unittest.main()
