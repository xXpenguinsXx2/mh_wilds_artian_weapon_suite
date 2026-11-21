import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from src.skill_reroller.capture_batch import (
    capture_folder, character_table_filename, process_captures, save_capture,
)
from src.skill_reroller.table_manager import TableManager


class CaptureReviewTests(unittest.TestCase):
    def test_root_confirmation_migration_preserves_other_folders(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            records = {}
            for element in ("Ice", "Fire"):
                folder = capture_folder(root, "Bow", element)
                folder.mkdir(parents=True)
                path = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8), "Hunter")
                records[path.relative_to(root).as_posix().casefold()] = {
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "primary": "Jin Dahaad's Revolt", "secondary": "Buttery Leathercraft",
                }
            old_path = root / "Hunter_confirmations.json"
            old_path.write_text(json.dumps(records), encoding="utf-8")
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                for element in ("Ice", "Fire"):
                    self.assertEqual(process_captures(root, "Bow", element, "Hunter"), (1, 0))
                    destination = root / "Bow" / element / "Hunter_OCR_Overides.json"
                    self.assertEqual(len(json.loads(destination.read_text())), 1)
                    if element == "Ice":
                        self.assertEqual(set(json.loads(old_path.read_text())), {
                            "bow/fire/hunter_idx_1.png",
                        })
                ocr.assert_not_called()
            self.assertFalse(old_path.exists())

    def test_one_file_per_character_preserves_multiple_folders(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                for character, element in (("Hunter", "Ice"), ("Hunter", "Fire"), ("Alt", "Ice")):
                    folder = capture_folder(root, "Bow", element)
                    folder.mkdir(parents=True, exist_ok=True)
                    save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8), character)
                    process_captures(
                        root, "Bow", element, character,
                        review_uncertain=lambda path, texts: known,
                    )
            hunter = json.loads((root / "Bow" / "Ice" / "Hunter_OCR_Overides.json").read_text())
            fire = json.loads((root / "Bow" / "Fire" / "Hunter_OCR_Overides.json").read_text())
            alt = json.loads((root / "Bow" / "Ice" / "Alt_OCR_Overides.json").read_text())
            self.assertEqual(set(hunter), {"bow/ice/hunter_idx_1.png"})
            self.assertEqual(set(fire), {"bow/fire/hunter_idx_1.png"})
            self.assertEqual(set(alt), {"bow/ice/alt_idx_1.png"})
            self.assertFalse(list(root.rglob("*.png.ocr.json")))

    def test_migration_consolidates_selected_character_across_folders(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            sidecars = []
            for character, element in (("Hunter", "Ice"), ("Hunter", "Fire"), ("Alt", "Ice")):
                folder = capture_folder(root, "Bow", element)
                folder.mkdir(parents=True, exist_ok=True)
                path = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8), character)
                sidecar = path.with_suffix(".png.ocr.json")
                sidecar.write_text(json.dumps({
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "primary": known[0], "secondary": known[1],
                }), encoding="utf-8")
                sidecars.append(sidecar)
            review = Mock()
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                self.assertEqual(process_captures(
                    root, "Bow", "Ice", "Hunter", review_uncertain=review
                ), (1, 0))
                ocr.assert_not_called()
            review.assert_not_called()
            self.assertFalse(sidecars[0].exists())
            self.assertTrue(sidecars[1].exists())
            self.assertTrue(sidecars[2].exists())
            records = json.loads((root / "Bow" / "Ice" / "Hunter_OCR_Overides.json").read_text())
            self.assertEqual(len(records), 1)

    def test_failed_migration_keeps_original_sidecar(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            path = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8))
            sidecar = path.with_suffix(".png.ocr.json")
            original = json.dumps({
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "primary": "Jin Dahaad's Revolt", "secondary": "Buttery Leathercraft",
            })
            sidecar.write_text(original, encoding="utf-8")
            with patch.object(Path, "replace", side_effect=OSError("write failed")):
                with self.assertRaisesRegex(OSError, "write failed"):
                    process_captures(root, "Bow", "Ice")
            self.assertEqual(sidecar.read_text(encoding="utf-8"), original)
            self.assertFalse((folder / "OCR_Overides.json").exists())
            self.assertFalse(list(root.rglob(".ocr-*.tmp")))

    def test_confirmation_is_reused_and_restores_csv_without_ocr(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8), "Hunter")
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                process_captures(
                    root, "Bow", "Ice", "Hunter",
                    review_uncertain=lambda path, texts: known,
                )
            (root / character_table_filename("Hunter")).unlink()
            review = Mock()
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                self.assertEqual(
                    process_captures(
                        root, "Bow", "Ice", "Hunter", review_uncertain=review
                    ),
                    (1, 0),
                )
                ocr.return_value.extract_text.assert_not_called()
            review.assert_not_called()
            table = TableManager(root, character_table_filename("Hunter"))
            self.assertEqual(table.data[1]["Bow_Ice"], "+".join(known))

    def test_changed_image_requires_new_confirmation(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            path = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8))
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            review = Mock(return_value=known)
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                process_captures(root, "Bow", "Ice", review_uncertain=review)
                path.unlink()
                save_capture(folder, 1, np.ones((90, 512, 3), dtype=np.uint8))
                process_captures(root, "Bow", "Ice", review_uncertain=review)
            self.assertEqual(review.call_count, 2)

    def test_ignore_confirmations_reviews_only_uncertain_reads(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            image = np.zeros((90, 512, 3), dtype=np.uint8)
            save_capture(folder, 1, image)
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            review = Mock(return_value=known)
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                process_captures(root, "Bow", "Ice", review_uncertain=review)
                save_capture(folder, 2, image)
                review.reset_mock()
                ocr.return_value.extract_text.side_effect = [[], list(known)]
                self.assertEqual(
                    process_captures(
                        root, "Bow", "Ice", review_uncertain=review,
                        ignore_confirmations=True,
                    ),
                    (2, 0),
                )
                review.assert_called_once()
                self.assertEqual(review.call_args.args[0].name, "Run_Index1.png")

    def test_skipped_image_is_not_remembered(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8))
            review = Mock(return_value=None)
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                for _ in range(2):
                    self.assertEqual(
                        process_captures(root, "Bow", "Ice", review_uncertain=review),
                        (0, 1),
                    )
            self.assertEqual(review.call_count, 2)
            self.assertFalse(list(folder.glob("*.ocr.json")))
            self.assertFalse((folder / "OCR_Overides.json").exists())

    def test_confirmation_survives_interrupted_batch(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            image = np.zeros((90, 512, 3), dtype=np.uint8)
            for index in (1, 2):
                save_capture(folder, index, image)
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            review = Mock(side_effect=[known, RuntimeError("interrupted")])
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    process_captures(root, "Bow", "Ice", review_uncertain=review)
                self.assertFalse((root / character_table_filename()).exists())
                review = Mock(return_value=known)
                self.assertEqual(
                    process_captures(root, "Bow", "Ice", review_uncertain=review),
                    (2, 0),
                )
                review.assert_called_once()
                self.assertEqual(review.call_args.args[0].name, "Run_Index2.png")

    def test_confirmation_write_failure_is_reported_without_csv_write(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8))
            known = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
            with (
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                patch.object(Path, "replace", side_effect=OSError("write failed")),
            ):
                ocr.return_value.extract_text.return_value = []
                with self.assertRaisesRegex(OSError, "write failed"):
                    process_captures(
                        root, "Bow", "Ice",
                        review_uncertain=lambda path, texts: known,
                    )
            self.assertFalse((root / character_table_filename()).exists())
            self.assertFalse(list(folder.glob("*.ocr.json")))
            self.assertFalse((folder / "OCR_Overides.json").exists())
            self.assertFalse(list(root.rglob(".ocr-*.tmp")))

    def test_confirm_and_skip_preserve_indices_with_one_write_per_table(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            image = np.zeros((90, 512, 3), dtype=np.uint8)
            for index in (897, 898, 899):
                save_capture(folder, index, image, "Hunter")
            known = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]
            review = Mock(side_effect=[tuple(known), None])
            with (
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                patch.object(
                    TableManager, "save_table", autospec=True,
                    side_effect=TableManager.save_table,
                ) as save,
            ):
                ocr.return_value.extract_text.side_effect = [
                    known, ["Jin Dahaad's R", "Buttery Leathercraft"], [],
                ]
                self.assertEqual(
                    process_captures(
                        root, "Bow", "Ice", "Hunter", review_uncertain=review
                    ),
                    (2, 1),
                )
                self.assertEqual(
                    [item.args[0].filepath for item in save.call_args_list],
                    [root / "Bow" / character_table_filename("Hunter"),
                     root / character_table_filename("Hunter")],
                )
            self.assertEqual(review.call_count, 2)
            self.assertEqual(review.call_args_list[0].args[0].name, "Hunter_Idx_898.png")
            table = TableManager(root, character_table_filename("Hunter"))
            self.assertEqual(set(table.data), {897, 898})
            self.assertEqual(table.data[898]["Bow_Ice"], "+".join(known))
            self.assertEqual(len(list(folder.glob("*.png"))), 3)

    def test_invalid_confirmation_does_not_save(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8))
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                ocr.return_value.extract_text.return_value = []
                with self.assertRaisesRegex(ValueError, "Invalid confirmed"):
                    process_captures(
                        root, "Bow", "Ice",
                        review_uncertain=lambda path, texts: ("invalid", "invalid"),
                    )
            self.assertFalse((root / character_table_filename()).exists())


if __name__ == "__main__":
    unittest.main()
