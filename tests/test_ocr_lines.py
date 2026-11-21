import logging
import unittest
from unittest.mock import Mock

import numpy as np

from src.skill_reroller.ocr_handler import OCRHandler


class SkillLineTests(unittest.TestCase):
    def setUp(self):
        self.handler = OCRHandler.__new__(OCRHandler)
        self.handler.logger = logging.getLogger(__name__)
        self.handler.ocr = Mock()
        self.image = np.zeros((90, 512, 3), dtype=np.uint8)

    def predict(self, texts, boxes):
        self.handler.ocr.predict.return_value = [{
            "rec_texts": texts,
            "rec_boxes": np.array(boxes),
        }]

    def test_fragmented_rows_are_joined_in_reading_order(self):
        self.predict(
            ["Prowess", "Tyranny", "Scaling", "Gore", "Magala's"],
            [
                [350, 55, 460, 84], [350, 15, 460, 48],
                [220, 57, 340, 82], [100, 17, 170, 45],
                [180, 15, 340, 48],
            ],
        )
        self.assertEqual(
            self.handler.extract_text(self.image, skill_lines=True),
            ["Gore Magala's Tyranny", "Scaling Prowess"],
        )
        self.handler.ocr.predict.assert_called_once()

    def test_complete_names_remain_unchanged(self):
        self.predict(
            ["Jin Dahaad's Revolt", "Buttery Leathercraft"],
            [[100, 10, 450, 40], [100, 55, 450, 85]],
        )
        self.assertEqual(
            self.handler.extract_text(self.image, skill_lines=True),
            ["Jin Dahaad's Revolt", "Buttery Leathercraft"],
        )

    def test_missing_row_is_not_reported_as_two_skills(self):
        self.predict(
            ["Scaling", "Prowess"],
            [[100, 55, 220, 85], [230, 55, 450, 85]],
        )
        with self.assertLogs(level="WARNING"):
            self.assertEqual(
                self.handler.extract_text(self.image, skill_lines=True), []
            )

    def test_material_ocr_does_not_join_numbers(self):
        self.predict(["250", "119"], [[10, 5, 50, 25], [70, 5, 110, 25]])
        self.assertEqual(self.handler.extract_text(self.image), ["250", "119"])

    def test_mismatched_metadata_is_reported(self):
        self.predict(["Scaling", "Prowess"], [[100, 55, 220, 85]])
        with self.assertLogs(level="ERROR"):
            self.assertEqual(
                self.handler.extract_text(self.image, skill_lines=True), []
            )

    def test_placeholder_in_either_skill_stops_capture(self):
        for texts in [
            ["?????", "Scaling Prowess"],
            ["Gore Magala's Tyranny", "? ? ? ? ?"],
            ["\uff1f\uff1f\uff1f\uff1f\uff1f", "Scaling Prowess"],
        ]:
            with self.subTest(texts=texts):
                self.predict(texts, [])
                self.assertTrue(self.handler.has_unrevealed_skills(self.image))

    def test_fewer_than_five_question_marks_do_not_trigger(self):
        self.predict(["????", "Scaling Prowess"], [])
        self.assertFalse(self.handler.has_unrevealed_skills(self.image))

    def test_repeated_valid_results_are_allowed(self):
        self.predict(["Gore Magala's Tyranny", "Scaling Prowess"], [])
        self.assertFalse(self.handler.has_unrevealed_skills(self.image))
        self.assertFalse(self.handler.has_unrevealed_skills(self.image))

    def test_empty_safety_read_fails_explicitly(self):
        self.predict([], [])
        with self.assertRaisesRegex(RuntimeError, "safety check"):
            self.handler.has_unrevealed_skills(self.image)


if __name__ == "__main__":
    unittest.main()
