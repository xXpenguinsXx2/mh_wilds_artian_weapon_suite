import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from src.skill_reroller.capture_batch import capture_folder, process_captures, profile_capture_prefix, save_capture
from src.skill_reroller.weapon_results import WeaponResults, load_profile_results


SKILLS = ["Jin Dahaad's Revolt", "Buttery Leathercraft"]
OTHER = ["Arkveld's Hunger", "Imparted Wisdom"]


class WeaponResultsTests(unittest.TestCase):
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
            filename_prefix=profile_capture_prefix(self.root.name, weapon, element),
        )

    def process(self, weapon="Bow", element="Fire", **kwargs):
        return process_captures(self.root, weapon, element, profile_suffix=self.root.name, **kwargs)

    def test_only_json_created_all_elements_and_weapons_isolated(self):
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            for weapon, element, index in (("Bow", "Fire", 897), ("Bow", "Ice", 899), ("Hammer", "Fire", 897)):
                self.capture(index, weapon, element)
                self.process(weapon, element)
        path = self.root / "Bow" / "Fire" / "abcdef_Bow_Fire.json"
        data = json.loads(path.read_text())
        self.assertEqual(data["profile"], "abcdef")
        self.assertEqual(data["weapon"], "Bow")
        self.assertEqual(data["element"], "Fire")
        self.assertEqual(data["schema_version"], 2)
        self.assertTrue((self.root / "Bow" / "Ice" / "abcdef_Bow_Ice.json").exists())
        self.assertEqual(list(data["results"]), ["bow/fire/abcdef_bo_fi_897.png"])
        record = data["results"]["bow/fire/abcdef_bo_fi_897.png"]
        self.assertEqual(set(record), {"sha256", "index", "primary", "secondary"})
        self.assertEqual(record["index"], 897)
        self.assertEqual(record["primary"], SKILLS[0])
        self.assertTrue((self.root / "Hammer" / "Fire" / "abcdef_Hammer_Fire.json").exists())
        self.assertFalse((self.root / "Bow" / "abcdef_Bow.json").exists())
        self.assertFalse(list(self.root.rglob("*.csv")))
        self.assertFalse(list(self.root.rglob("processed_images.json")))
        view = load_profile_results(self.root)
        self.assertEqual(set(view.data), {897, 899})
        self.assertEqual(view.data[897]["Bow_Fire"], "+".join(SKILLS))
        self.assertEqual(len(view.find_target_combinations([SKILLS], 896, 0.65)), 3)

    def test_hash_reuse_overwrite_and_forced_reprocess(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            self.process()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.assertEqual(self.process(), (1, 0))
            ocr.assert_not_called()
        self.capture(value=255)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.process()
            ocr.return_value.extract_text.assert_called_once()
            self.process(ignore_confirmations=True)
            self.assertEqual(ocr.return_value.extract_text.call_count, 2)
        self.assertEqual(WeaponResults(self.root, "abcdef", "Bow", "Fire").records["bow/fire/abcdef_bo_fi_1.png"]["primary"], OTHER[0])

    def test_existing_result_moves_from_previous_locations(self):
        image = self.capture()
        key = image.relative_to(self.root).as_posix().casefold()
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        store.set_result(key, 1, hashlib.sha256(image.read_bytes()).hexdigest(), *SKILLS)
        store.save()

        for previous_path in (
            self.root / "Bow" / store.path.name,
            self.root / store.path.name,
        ):
            store.path.replace(previous_path)
            moved = WeaponResults(self.root, "abcdef", "Bow", "Fire")
            self.assertTrue(moved.path.is_file())
            self.assertFalse(previous_path.exists())
            self.assertEqual(moved.records[key]["primary"], SKILLS[0])

    def test_conflicting_previous_result_is_preserved_and_reported(self):
        image = self.capture()
        key = image.relative_to(self.root).as_posix().casefold()
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        store.set_result(key, 1, hashlib.sha256(image.read_bytes()).hexdigest(), *SKILLS)
        store.save()
        previous_path = self.root / "Bow" / store.path.name
        previous_path.write_text(store.path.read_text(encoding="utf-8"), encoding="utf-8")
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        previous["results"][key]["primary"] = OTHER[0]
        previous_path.write_text(json.dumps(previous), encoding="utf-8")
        current_bytes = store.path.read_bytes()
        previous_bytes = previous_path.read_bytes()

        with self.assertRaisesRegex(ValueError, "Conflicting weapon JSON files"):
            WeaponResults(self.root, "abcdef", "Bow", "Fire")

        self.assertEqual(store.path.read_bytes(), current_bytes)
        self.assertEqual(previous_path.read_bytes(), previous_bytes)

    def test_high_similarity_auto_accepts_canonical_skills_and_reuses_result(self):
        self.capture()
        review = Mock()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = ["Jin Dahaad'ss Revolt", "Buttery Leathercrafts"]
            self.assertEqual(self.process(review_uncertain=review), (1, 0))
        review.assert_not_called()
        record = WeaponResults(self.root, "abcdef", "Bow", "Fire").records["bow/fire/abcdef_bo_fi_1.png"]
        self.assertEqual((record["primary"], record["secondary"]), tuple(SKILLS))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process(review_uncertain=review)
            ocr.assert_not_called()
        review.assert_not_called()

    def test_either_uncertain_line_or_extra_line_still_requires_review(self):
        self.capture()
        for texts in (
            ["Jin Dahaad's R", SKILLS[1]],
            [SKILLS[0], "Buttery LeathercXXXX"],
            [SKILLS[0]],
            [*SKILLS, "extra"],
        ):
            with self.subTest(texts=texts):
                review = Mock(return_value=tuple(SKILLS))
                with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                    ocr.return_value.extract_text.return_value = texts
                    self.process(review_uncertain=review, ignore_confirmations=True)
                review.assert_called_once()
                self.assertEqual(review.call_args.args[1], texts)

    def test_import_legacy_ledger_without_reading_or_modifying_csvs(self):
        path = self.capture(897)
        record = {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "index": "897", "element": "Fire", "primary": SKILLS[0],
            "secondary": SKILLS[1], "source": "ocr",
        }
        ledger = self.root / "Bow" / "processed_images.json"
        ledger.write_text(json.dumps({path.relative_to(self.root).as_posix().casefold(): record}))
        before = ledger.read_bytes()
        csvs = [self.root / "reroll_table.csv", self.root / "Bow" / "reroll_table.csv"]
        for csv in csvs:
            csv.write_text("deliberately not a valid CSV")
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process()
            ocr.assert_not_called()
        self.assertEqual(ledger.read_bytes(), before)
        for csv in csvs:
            self.assertEqual(csv.read_text(), "deliberately not a valid CSV")
        ledger.write_text("obsolete corrupt ledger")
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process()
            ocr.assert_not_called()

    def test_failed_save_preserves_json_and_progress_stays_incomplete(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            self.process()
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        before = store.path.read_bytes()
        self.capture(value=255)
        progress = Mock()
        with (
            patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr,
            patch.object(Path, "replace", side_effect=OSError("locked")),
        ):
            ocr.return_value.extract_text.return_value = OTHER
            with self.assertRaisesRegex(OSError, "locked"):
                self.process(on_progress=progress)
        self.assertEqual(store.path.read_bytes(), before)
        self.assertFalse(list(self.root.rglob(".results-*.tmp")))
        self.assertLess(max(call.args[0] for call in progress.call_args_list), 1.0)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.process(on_progress=progress)
        self.assertEqual(progress.call_args.args[0], 1.0)

    def test_manual_review_reused_and_skip_preserves_previous_result(self):
        self.capture()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = []
            self.process(review_uncertain=lambda path, texts: tuple(SKILLS))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process()
            ocr.assert_not_called()
        self.capture(value=255)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = []
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.process(review_uncertain=lambda path, texts: None), (0, 1))
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        self.assertEqual(store.records["bow/fire/abcdef_bo_fi_1.png"]["primary"], SKILLS[0])
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = OTHER
            self.process()
            ocr.return_value.extract_text.assert_called_once()

    def test_corrupt_json_stops_without_overwrite_or_ocr(self):
        self.capture()
        path = self.root / "Bow" / "Fire" / "abcdef_Bow_Fire.json"
        path.write_text('{"schema_version": 1, "profile": "wrong"}')
        before = path.read_bytes()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            with self.assertRaisesRegex(ValueError, "Invalid weapon JSON"):
                self.process()
            ocr.assert_not_called()
        self.assertEqual(path.read_bytes(), before)

    def test_thousands_of_indices_round_trip_in_numeric_order_without_deduplication(self):
        store = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        for index in range(7500, 0, -1):
            store.set_result(
                f"bow/fire/abcdef_bo_fi_{index}.png", index, "a" * 64, *SKILLS,
            )
        store.save()
        loaded = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        self.assertEqual([r["index"] for r in loaded.records.values()], list(range(1, 7501)))
        self.assertEqual(len(load_profile_results(self.root).data), 7500)
        self.assertFalse(list(self.root.rglob("*.csv")))

    def test_existing_combined_json_seeds_only_selected_element_and_new_file_wins(self):
        self.capture()
        self.capture(element="Ice")
        digest = hashlib.sha256(self.capture().read_bytes()).hexdigest()
        old_record = {
            "image": "abcdef_Bo_Fi_1.png", "sha256": digest,
            "primary": SKILLS[0], "secondary": SKILLS[1], "source": "manual",
        }
        legacy = self.root / "Bow" / "abcdef_Bow.json"
        legacy.write_text(json.dumps({
            "schema_version": 1, "profile": "abcdef", "weapon": "Bow",
            "elements": {
                "Fire": {"1": old_record},
                "Ice": {"1": {**old_record, "image": "abcdef_Bo_Ic_1.png"}},
            },
        }))
        before = legacy.read_bytes()
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process()
            ocr.assert_not_called()
        fire = self.root / "Bow" / "Fire" / "abcdef_Bow_Fire.json"
        fire_before = fire.read_bytes()
        self.assertFalse((self.root / "Bow" / "Ice" / "abcdef_Bow_Ice.json").exists())
        self.assertEqual(load_profile_results(self.root).data[1]["Bow_Ice"], "+".join(SKILLS))
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            self.process(element="Ice")
            ocr.assert_not_called()
        self.assertEqual(fire.read_bytes(), fire_before)
        self.assertEqual(legacy.read_bytes(), before)
        empty = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        empty.records.clear()
        empty.save()
        self.assertNotIn("Bow_Fire", load_profile_results(self.root).data[1])

    def test_non_elemental_filename_is_windows_safe(self):
        element = "None / Non-elemental"
        self.capture(element=element)
        with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
            ocr.return_value.extract_text.return_value = SKILLS
            self.process(element=element)
        self.assertTrue((
            self.root / "Bow" / "None - Non-elemental" / "abcdef_Bow_None - Non-elemental.json"
        ).exists())
        self.assertEqual(load_profile_results(self.root).data[1][f"Bow_{element}"], "+".join(SKILLS))

    def test_compact_schema_rejects_duplicate_indices_and_extra_fields(self):
        self.capture()
        path = self.root / "Bow" / "Fire" / "abcdef_Bow_Fire.json"
        record = {"sha256": "a" * 64, "index": 1, "primary": SKILLS[0], "secondary": SKILLS[1]}
        key = "bow/fire/abcdef_bo_fi_1.png"
        for records in (
            {key: record, "bow/fire/another.png": record},
            {key: {**record, "image": "unneeded.png"}},
            {key: {**record, "index": True}}, {key: {**record, "index": 0}},
            {key: {**record, "sha256": "invalid"}}, {key: {**record, "primary": "unknown"}},
            {"bow/ice/abcdef_bo_ic_1.png": record},
            {"bow/fire/../outside.png": record},
        ):
            with self.subTest(records=records):
                path.write_text(json.dumps({
                    "schema_version": 2, "profile": "abcdef", "weapon": "Bow",
                    "element": "Fire", "results": records,
                }))
                before = path.read_bytes()
                with self.assertRaisesRegex(ValueError, "Invalid weapon JSON"):
                    self.process()
                self.assertEqual(path.read_bytes(), before)

    def test_invalid_result_or_metadata_preserves_existing_file(self):
        self.capture()
        path = self.root / "Bow" / "Fire" / "abcdef_Bow_Fire.json"
        valid_record = {
            "image": "abcdef_Bo_Fi_1.png", "sha256": "a" * 64,
            "primary": SKILLS[0], "secondary": SKILLS[1], "source": "ocr",
        }
        mutations = [
            {"schema_version": True}, {"weapon": "Hammer"}, {"profile": "123456"},
            {"element": "Ice"},
            {"elements": {"Unknown": {"1": valid_record}}},
            {"elements": {"Fire": {"0": valid_record}}},
            *(
                {"elements": {"Fire": {"1": {**valid_record, field: value}}}}
                for field, value in (
                    ("image", "../outside.png"), ("sha256", "invalid"),
                    ("primary", "unknown"), ("secondary", None), ("source", "unknown"),
                )
            ),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                path.write_text(json.dumps({
                    "schema_version": 1, "profile": "abcdef", "weapon": "Bow",
                    "element": "Fire",
                    "elements": {"Fire": {"1": valid_record}}, **mutation,
                }))
                before = path.read_bytes()
                with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                    with self.assertRaisesRegex(ValueError, "Invalid weapon JSON"):
                        self.process()
                    ocr.assert_not_called()
                self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
