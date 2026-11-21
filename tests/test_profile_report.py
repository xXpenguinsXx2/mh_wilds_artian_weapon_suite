import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
import pyarrow.parquet as pq

from src.skill_reroller.capture_batch import capture_folder, profile_capture_prefix, save_capture
from src.skill_reroller.config import ELEMENTS, WEAPONS
from src.skill_reroller.profile_report import (
    archive_compacted_results, compactable_result_files, generate_master_parquet, generate_profile_report,
    process_profile_captures, process_profile_report, pending_profile_captures, window_hashes,
)
from src.skill_reroller.weapon_results import WeaponResults
from src.skill_reroller.targeted_weapons import TargetedWeaponList


SKILLS = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]


class ProfileReportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "abcdef"
        self.root.mkdir()

    def capture(self, weapon, element, index):
        folder = capture_folder(self.root, weapon, element)
        folder.mkdir(parents=True, exist_ok=True)
        return save_capture(
            folder, index, np.zeros((90, 512, 3), dtype=np.uint8),
            filename_prefix=profile_capture_prefix("abcdef", weapon, element),
        )

    def test_manual_result_survives_compilation_and_archiving_without_image(self):
        results = WeaponResults(self.root, self.root.name, "Bow", "Fire")
        results.set_manual_result(2, *SKILLS)
        results.save()
        ledger = generate_master_parquet(self.root)
        columns = ["Bow_Fire_Primary", "Bow_Fire_Secondary", "Bow_Fire_Image", "Bow_Fire_SHA256"]
        row = pq.read_table(ledger, columns=columns).slice(1, 1).to_pylist()[0]
        self.assertEqual(list(row.values()), [*SKILLS, "Unknown", "Unknown"])
        self.assertEqual(archive_compacted_results(self.root, compactable_result_files(self.root)), (1, 0))
        saved = WeaponResults(self.root, self.root.name, "Bow", "Fire")
        self.assertEqual(saved.result_at(2), {
            "index": 2, "sha256": "", "primary": SKILLS[0], "secondary": SKILLS[1],
        })
        key, record = saved.find_combinations([tuple(SKILLS)])[0]
        self.assertTrue(TargetedWeaponList(self.root, self.root.name).add("Bow", "Fire", key, record))
        self.assertEqual(TargetedWeaponList(self.root, self.root.name).weapons[0]["index"], 2)

    def test_all_batches_outer_merge_and_cached_retry(self):
        for weapon, element, index in (
            ("Bow", "Fire", 1), ("Bow", "Ice", 2), ("Hammer", "Water", 1),
        ):
            self.capture(weapon, element, index)
        review, progress = Mock(), Mock()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            path, imported, skipped = process_profile_report(
                self.root, review_uncertain=review, on_progress=progress,
            )
        self.assertEqual(path, self.root / "abcdef_report.csv")
        self.assertEqual((imported, skipped), (3, 0))
        with path.open(newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual([r["Index"] for r in rows], ["1", "2"])
        self.assertEqual(rows[0]["Bow_Fire_Primary"], SKILLS[0])
        self.assertEqual(rows[0]["Hammer_Water_Secondary"], SKILLS[1])
        self.assertEqual(rows[0]["Bow_Ice_Primary"], "")
        self.assertEqual(rows[1]["Bow_Fire_Primary"], "")
        review.assert_not_called()
        values = [call.args[0] for call in progress.call_args_list]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], 1.0)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            process_profile_report(self.root, review_uncertain=review, on_progress=progress)
            ocr.assert_not_called()
        self.assertFalse((self.root / "reroll_table.csv").exists())

    def test_selected_processing_leaves_unchecked_and_unchanged_pngs_alone(self):
        original = self.capture("Bow", "Fire", 1)
        self.capture("Bow", "Ice", 1)
        options = dict(review_uncertain=Mock(), on_progress=Mock(), selected_groups={("Bow", "Fire")})
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            self.assertEqual(process_profile_captures(self.root, **options), (1, 0))
            self.assertEqual(pending_profile_captures(self.root), {("Bow", "Ice"): 1})
            self.capture("Bow", "Fire", 2)
            self.assertEqual(process_profile_captures(self.root, **options), (1, 0))
            self.assertEqual(ocr.return_value.extract_text.call_count, 2)

        original.write_bytes(b"changed")
        self.assertEqual(pending_profile_captures(self.root), {("Bow", "Fire"): 1, ("Bow", "Ice"): 1})
        with self.assertRaisesRegex(ValueError, "Select at least one"):
            process_profile_captures(self.root, **{**options, "selected_groups": set()})

    def test_master_parquet_unions_on_iterator_and_fills_unknown(self):
        with self.assertRaisesRegex(ValueError, "Process profile captures"):
            generate_master_parquet(self.root)
        for weapon, element, index in (("Bow", "Fire", 1), ("Bow", "Fire", 3), ("Hammer", "Water", 3)):
            self.capture(weapon, element, index)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            process_profile_captures(self.root, review_uncertain=Mock(), on_progress=Mock())
        path = generate_master_parquet(self.root)
        self.assertEqual(path, self.root / "abcdef_gl.parquet")
        table = pq.read_table(path)
        self.assertEqual(table.num_columns, 1 + 6 * len(WEAPONS) * len(ELEMENTS))
        rows = table.to_pylist()
        self.assertEqual([r["Iterator"] for r in rows], [1, 2, 3])
        self.assertEqual(rows[0]["Bow_Fire_Primary"], SKILLS[0])
        self.assertEqual(rows[0]["Bow_Fire_Secondary"], SKILLS[1])
        self.assertTrue(rows[0]["Bow_Fire_Image"].endswith("1.png"))
        self.assertRegex(rows[0]["Bow_Fire_SHA256"], r"^[0-9a-f]{64}$")
        self.assertEqual(rows[1]["Bow_Fire_Primary"], "Unknown")
        self.assertEqual(rows[0]["Hammer_Water_Primary"], "Unknown")
        self.assertEqual(rows[2]["Hammer_Water_Secondary"], SKILLS[1])
        self.assertEqual(rows[2]["Bow_Ice_SHA256"], "Unknown")
        self.assertIsNone(rows[0]["Bow_Fire_Plus5Hash"])
        self.assertIsNone(rows[2]["Bow_Fire_Minus5Hash"])
        with path.with_suffix(".csv").open(encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            self.assertEqual(reader.fieldnames, table.column_names)
            self.assertEqual(list(reader), [
                {name: "" if value is None else str(value) for name, value in row.items()}
                for row in rows
            ])
        self.assertEqual([p.name for p in self.root.glob("*.parquet*")], [path.name])

    def test_compact_then_overlay_new_and_corrected_results(self):
        image = self.capture("Bow", "Fire", 1)
        key = image.relative_to(self.root).as_posix().casefold()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            process_profile_captures(self.root, review_uncertain=Mock(), on_progress=Mock())
        initial = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        initial.set_result("bow/fire/older.png", 2, "a" * 64, *SKILLS)
        initial.save()
        sidecar = initial.path.with_name("OCR_Overides.json")
        sidecar.write_text("{}", encoding="utf-8")
        ledger = generate_master_parquet(self.root)
        approved = compactable_result_files(self.root)
        self.assertEqual(list(approved), [initial.path])
        original_bytes = initial.path.read_bytes()
        archive = initial.path.parent / "archive"
        part_one = archive / f"{initial.path.stem}_part_1.json"
        part_two = archive / f"{initial.path.stem}_part_2.json"
        self.assertEqual(archive_compacted_results(self.root, approved), (1, 0))
        self.assertFalse(initial.path.exists())
        self.assertEqual(part_one.read_bytes(), original_bytes)
        self.assertTrue(sidecar.exists())
        self.assertTrue(image.exists())
        self.assertEqual(pending_profile_captures(self.root), {})
        self.assertIn("Bow_Fire", generate_profile_report(self.root).read_text(encoding="utf-8"))

        updated = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        self.assertEqual(updated.records, initial.records)
        updated.set_result(key, 1, updated.records[key]["sha256"], "Arkveld's Hunger", SKILLS[1])
        new_key = "bow/fire/new.png"
        updated.set_result(new_key, 3, "b" * 64, *SKILLS)
        updated.save()
        delta = json.loads(updated.path.read_text(encoding="utf-8"))["results"]
        self.assertEqual(set(delta), {key, new_key})
        delta_bytes = updated.path.read_bytes()
        self.assertEqual(archive_compacted_results(self.root, approved), (0, 1))
        self.assertFalse(part_two.exists())
        self.assertEqual(WeaponResults(self.root, "abcdef", "Bow", "Fire").records, updated.records)
        generate_master_parquet(self.root)
        self.assertEqual(archive_compacted_results(self.root, compactable_result_files(self.root)), (1, 0))
        self.assertEqual(part_one.read_bytes(), original_bytes)
        self.assertEqual(part_two.read_bytes(), delta_bytes)
        self.assertFalse(updated.path.exists())
        self.assertEqual(WeaponResults(self.root, "abcdef", "Bow", "Fire").records, updated.records)
        self.assertEqual(pq.read_table(ledger)["Bow_Fire_Primary"].to_pylist(), [
            "Arkveld's Hunger", SKILLS[0], SKILLS[0],
        ])

    def test_window_hashes_need_every_pair_and_plus_meets_minus(self):
        pairs = {i: (f"P{i}", f"S{i}") for i in range(1, 13) if i != 9}
        iterators = list(range(1, 15))
        plus, minus = window_hashes(pairs, iterators)
        self.assertRegex(plus[0], r"^[0-9a-f]{64}$")  # rows 1-6
        self.assertEqual(plus[2], minus[7])  # rows 3-8 from either end
        self.assertIsNone(plus[3])  # rows 4-9 include unknown 9
        self.assertEqual([m is None for m in minus[:6]], [True] * 5 + [False])
        self.assertTrue(all(h is None for h in minus[8:]))  # windows ending 9-14 include 9 or 13+
        self.assertNotEqual(plus[0], plus[1])
        shifted, _ = window_hashes({i + 40: pair for i, pair in pairs.items()}, [41])
        self.assertEqual(shifted[0], plus[0])  # hashes ignore the iterator, so offsets can join

    def test_processing_and_export_are_independent(self):
        self.capture("Bow", "Fire", 1)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            self.assertEqual(process_profile_captures(
                self.root, review_uncertain=Mock(), on_progress=Mock(),
            ), (1, 0))
        self.assertFalse(list(self.root.rglob("*.csv")))
        with patch("src.skill_reroller.profile_report.process_captures", side_effect=AssertionError):
            path = generate_profile_report(self.root)
        self.assertTrue(path.exists())

    def test_report_without_processed_data_is_explicit_error(self):
        self.capture("Bow", "Fire", 1)
        with self.assertRaisesRegex(ValueError, "Process profile captures"):
            generate_profile_report(self.root)
        self.assertFalse(list(self.root.rglob("*.csv")))

    def test_review_skip_and_report_failure_preserve_previous_export(self):
        self.capture("Bow", "Fire", 1)
        path = self.root / "abcdef_report.csv"
        path.write_text("previous report")
        progress = Mock()
        review = Mock(return_value=None)
        with (
            patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
            patch("src.skill_reroller.profile_report.load_profile_results", side_effect=ValueError("invalid results")),
        ):
            ocr.return_value.extract_text.return_value = []
            with self.assertLogs(level="WARNING"):
                with self.assertRaisesRegex(ValueError, "invalid results"):
                    process_profile_report(self.root, review_uncertain=review, on_progress=progress)
        review.assert_called_once()
        self.assertEqual(path.read_text(), "previous report")
        self.assertLess(max(c.args[0] for c in progress.call_args_list), 1.0)

    def test_no_captures_or_foreign_profile_is_explicit_error(self):
        folder = capture_folder(self.root, "Bow", "Fire")
        folder.mkdir(parents=True)
        (folder / "123456_Bo_Fi_1.png").write_bytes(b"foreign")
        with self.assertRaisesRegex(FileNotFoundError, "No indexed captures"):
            process_profile_report(self.root, review_uncertain=Mock(), on_progress=Mock())
        self.assertFalse(list(self.root.rglob("*.csv")))

    def test_atomic_export_failure_preserves_report_and_retry_reuses_json(self):
        self.capture("Bow", "Fire", 1)
        path = self.root / "abcdef_report.csv"
        path.write_text("previous report")
        original_replace = Path.replace

        def replace(source, target):
            if target == path:
                raise OSError("report locked")
            return original_replace(source, target)

        with (
            patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
            patch.object(Path, "replace", replace),
        ):
            ocr.return_value.extract_text.return_value = SKILLS
            with self.assertRaisesRegex(OSError, "report locked"):
                process_profile_report(self.root, review_uncertain=Mock(), on_progress=Mock())
        self.assertEqual(path.read_text(), "previous report")
        self.assertTrue((self.root / "Bow" / "Fire" / "abcdef_Bow_Fire.json").exists())
        self.assertFalse(list(self.root.glob("*.tmp")))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            process_profile_report(self.root, review_uncertain=Mock(), on_progress=Mock())
            ocr.assert_not_called()
        self.assertIn("Bow_Fire_Primary", path.read_text())
