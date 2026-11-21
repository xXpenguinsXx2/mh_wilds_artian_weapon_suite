import csv
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from src.skill_reroller.capture_batch import capture_folder, process_captures, save_capture
from src.skill_reroller.table_manager import TableManager
from src.skill_reroller.weapon_tables import WeaponTables


KNOWN = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]
OTHER = ["Arkveld's Hunger", "Imparted Wisdom"]


class WeaponTableTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "abcdef"
        self.root.mkdir()

    def capture(self, index=1, weapon="Bow", element="Fire", value=0):
        folder = capture_folder(self.root, weapon, element)
        folder.mkdir(parents=True, exist_ok=True)
        return save_capture(
            folder, index, np.full((90, 512, 3), value, dtype=np.uint8),
        )

    def process(self, weapon="Bow", element="Fire", **kwargs):
        return process_captures(
            self.root, weapon, element, **kwargs,
        )

    def test_partition_has_multiple_elements_and_combined_outer_merge_by_index(self):
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            for weapon, element, indices in (
                ("Bow", "Fire", (1, 3)), ("Bow", "Ice", (1, 2)),
                ("Hammer", "Fire", (2, 4)),
            ):
                for index in indices:
                    self.capture(index, weapon, element)
                self.assertEqual(self.process(weapon, element), (2, 0))
        bow = TableManager(self.root / "Bow", strict_load=True)
        hammer = TableManager(self.root / "Hammer", strict_load=True)
        combined = TableManager(self.root, strict_load=True)
        self.assertEqual(set(bow.headers[1:]), {"Bow_Fire", "Bow_Ice"})
        self.assertEqual(hammer.headers, ["Index", "Hammer_Fire"])
        self.assertEqual(set(combined.data), {1, 2, 3, 4})
        self.assertEqual(combined.data[1]["Bow_Fire"], "+".join(KNOWN))
        self.assertEqual(combined.data[1]["Hammer_Fire"], "")
        self.assertEqual(combined.data[4]["Bow_Ice"], "")
        self.assertEqual(len(json.loads((self.root / "Bow" / "processed_images.json").read_text())), 4)
        self.assertEqual(len(json.loads((self.root / "Hammer" / "processed_images.json").read_text())), 2)

    def test_legacy_import_preserves_all_weapons_and_existing_partition_wins(self):
        table = TableManager(self.root)
        table.update_indexed_results("Bow", "Fire", {1: "+".join(KNOWN), 2: "+".join(KNOWN)})
        table.update_indexed_results("Hammer", "Ice", {3: "+".join(OTHER)})
        original = {index: dict(row) for index, row in TableManager(self.root).data.items()}
        WeaponTables(self.root).rebuild_combined()
        self.assertEqual(TableManager(self.root, strict_load=True).data, original)
        partition = TableManager(self.root / "Bow", strict_load=True)
        partition.data.pop(2)
        partition.data[1]["Bow_Fire"] = "+".join(OTHER)
        partition.save_table()
        WeaponTables(self.root).rebuild_combined()
        combined = TableManager(self.root, strict_load=True)
        self.assertNotIn(2, combined.data)
        self.assertEqual(combined.data[1]["Bow_Fire"], "+".join(OTHER))
        self.assertEqual(combined.data[3]["Hammer_Ice"], "+".join(OTHER))

    def test_successful_ocr_is_cached_by_image_path_and_hash(self):
        path = self.capture(897)
        self.capture(899)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.assertEqual(self.process(), (2, 0))
            self.assertEqual(ocr.return_value.extract_text.call_count, 2)
        ledger = json.loads((self.root / "Bow" / "processed_images.json").read_text())
        record = ledger[path.relative_to(self.root).as_posix().casefold()]
        self.assertEqual(record, {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "index": "897", "element": "Fire", "source": "ocr",
            "primary": KNOWN[0], "secondary": KNOWN[1],
        })
        (self.root / "reroll_table.csv").unlink()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.assertEqual(self.process(), (2, 0))
            ocr.assert_not_called()
        self.assertEqual(set(TableManager(self.root).data), {897, 899})

    def test_changed_image_and_new_image_only_rerun_necessary_ocr(self):
        self.capture(1)
        self.capture(2)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process()
        self.capture(2, value=255)
        self.capture(3)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.assertEqual(self.process(), (3, 0))
            self.assertEqual(ocr.return_value.extract_text.call_count, 2)
        table = TableManager(self.root / "Bow", strict_load=True)
        self.assertEqual(table.data[1]["Bow_Fire"], "+".join(KNOWN))
        self.assertEqual(table.data[2]["Bow_Fire"], "+".join(OTHER))
        self.assertEqual(table.data[3]["Bow_Fire"], "+".join(OTHER))

    def test_forced_reprocess_bypasses_ledger_and_manual_corrections(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = []
            self.process(review_uncertain=lambda path, texts: tuple(KNOWN))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            review = Mock()
            self.process(ignore_confirmations=True, review_uncertain=review)
            ocr.return_value.extract_text.assert_called_once()
            review.assert_not_called()
        self.assertEqual(TableManager(self.root).data[1]["Bow_Fire"], "+".join(OTHER))

    def test_manual_correction_precedes_automatic_ledger(self):
        path = self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process()
        (path.parent / "OCR_Overides.json").write_text(json.dumps({
            path.relative_to(self.root).as_posix().casefold(): {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "primary": OTHER[0], "secondary": OTHER[1],
            },
        }))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process()
            ocr.assert_not_called()
        self.assertEqual(TableManager(self.root).data[1]["Bow_Fire"], "+".join(OTHER))
        ledger = json.loads((self.root / "Bow" / "processed_images.json").read_text())
        self.assertEqual(next(iter(ledger.values()))["source"], "manual")

    def test_cache_is_not_used_when_weapon_table_no_longer_matches(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process()
        table = TableManager(self.root / "Bow")
        table.data.clear()
        table.save_table()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.process()
            ocr.return_value.extract_text.assert_called_once()
        self.assertEqual(TableManager(self.root).data[1]["Bow_Fire"], "+".join(OTHER))

    def test_skipped_changed_images_are_not_marked_processed(self):
        path = self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process()
        self.capture(value=255)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = []
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.process(review_uncertain=lambda path, texts: None), (0, 1))
        ledger = json.loads((self.root / "Bow" / "processed_images.json").read_text())
        self.assertNotIn(path.relative_to(self.root).as_posix().casefold(), ledger)
        self.assertEqual(TableManager(self.root).data[1]["Bow_Fire"], "+".join(KNOWN))

    def test_invalid_ledger_and_malformed_partition_stop_before_ocr(self):
        self.capture()
        ledger_path = self.root / "Bow" / "processed_images.json"
        ledger_path.write_text('{"bad": {}}')
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            with self.assertRaisesRegex(ValueError, "ledger"):
                self.process()
            ocr.assert_not_called()
        ledger_path.unlink()
        table_path = self.root / "Bow" / "reroll_table.csv"
        for content in (
            "Index,Bow_Fire_Primary,Bow_Fire_Secondary\n1,A,B\n1,C,D\n",
            "Index,Bow_Fire_Primary,Bow_Fire_Secondary\n1,A\n",
            "Index,Hammer_Fire_Primary,Hammer_Fire_Secondary\n1,A,B\n",
            "Index,Bow_Fire_Primary,Bow_Fire_Primary\n1,A,B\n",
        ):
            table_path.write_text(content)
            with self.subTest(content=content), patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                with self.assertRaises(ValueError):
                    self.process()
                ocr.assert_not_called()
                self.assertEqual(table_path.read_text(), content)

    def test_table_or_view_save_failure_never_commits_new_ledger_hash(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process()
        ledger_path = self.root / "Bow" / "processed_images.json"
        old_ledger = ledger_path.read_bytes()
        save = TableManager.save_table
        for fail_path in (
            self.root / "Bow" / "reroll_table.csv", self.root / "reroll_table.csv",
        ):
            def failing_save(table):
                if table.filepath == fail_path:
                    raise OSError("disk full")
                return save(table)

            self.capture(value=255)
            with (
                patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
                patch.object(TableManager, "save_table", autospec=True, side_effect=failing_save),
            ):
                ocr.return_value.extract_text.return_value = OTHER
                with self.assertRaisesRegex(OSError, "disk full"):
                    self.process()
            self.assertEqual(ledger_path.read_bytes(), old_ledger)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.process()
        self.assertNotEqual(ledger_path.read_bytes(), old_ledger)

    def test_thousands_of_indices_round_trip_without_cartesian_duplicates(self):
        bow = TableManager(self.root / "Bow")
        bow.update_indexed_results("Bow", "Fire", {
            index: "+".join(KNOWN) for index in range(1, 5001)
        })
        hammer = TableManager(self.root / "Hammer")
        hammer.update_indexed_results("Hammer", "Ice", {
            index: "+".join(OTHER) for index in range(2500, 7501)
        })
        WeaponTables(self.root).rebuild_combined()
        with (self.root / "reroll_table.csv").open(newline="", encoding="utf-8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 7500)
        self.assertEqual(len({row["Index"] for row in rows}), 7500)
        self.assertEqual(rows[2499]["Bow_Fire_Primary"], KNOWN[0])
        self.assertEqual(rows[2499]["Hammer_Ice_Primary"], OTHER[0])

    def test_progress_covers_cache_review_skips_and_save_stages(self):
        for index in (1, 2, 3):
            self.capture(index)
        progress = Mock()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.side_effect = [KNOWN, [], []]
            review = Mock(side_effect=[tuple(OTHER), None])
            with self.assertLogs(level="WARNING"):
                self.assertEqual(
                    self.process(review_uncertain=review, on_progress=progress), (2, 1),
                )
        values = [call.args[0] for call in progress.call_args_list]
        messages = [call.args[1] for call in progress.call_args_list]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[0], 0.0)
        self.assertEqual(values[-1], 1.0)
        self.assertTrue(any("Waiting for OCR review:" in message for message in messages))
        self.assertTrue(any("Processed 3 / 3" in message for message in messages))
        self.assertIn("Saving Bow CSV...", messages)
        self.assertIn("Rebuilding combined profile CSV...", messages)
        self.assertIn("Saving Bow processed-image ledger...", messages)
        self.assertTrue(messages[-1].startswith("Finished: 2 results, 1 skipped"))
        progress.reset_mock()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process(on_progress=progress)
            ocr.return_value.extract_text.assert_called_once()
        self.assertIn("reused 2 unchanged results", progress.call_args.args[1])

    def test_progress_never_reaches_complete_on_save_failure(self):
        self.capture()
        progress = Mock()
        with (
            patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
            patch.object(TableManager, "save_table", side_effect=OSError("locked CSV")),
        ):
            ocr.return_value.extract_text.return_value = KNOWN
            with self.assertRaisesRegex(OSError, "locked CSV"):
                self.process(on_progress=progress)
        self.assertLess(max(call.args[0] for call in progress.call_args_list), 1.0)
        self.assertFalse((self.root / "Bow" / "processed_images.json").exists())

    def test_ledger_save_failure_keeps_previous_ledger_and_can_be_retried(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = KNOWN
            self.process()
        ledger = self.root / "Bow" / "processed_images.json"
        original = ledger.read_bytes()
        self.capture(value=255)
        replace = Path.replace

        def fail_ledger(path, target):
            if target == ledger:
                raise OSError("ledger locked")
            return replace(path, target)

        with (
            patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
            patch.object(Path, "replace", autospec=True, side_effect=fail_ledger),
        ):
            ocr.return_value.extract_text.return_value = OTHER
            with self.assertRaisesRegex(OSError, "ledger locked"):
                self.process()
        self.assertEqual(ledger.read_bytes(), original)
        self.assertFalse(list(self.root.rglob(".ocr-*.tmp")))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.process()
        self.assertNotEqual(ledger.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
