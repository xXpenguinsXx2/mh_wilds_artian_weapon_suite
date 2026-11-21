import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import UUID

import numpy as np

from src.skill_reroller.capture_batch import (
    capture_folder, process_captures, profile_capture_prefix, save_capture,
)
from src.skill_reroller.profiles import DEFAULT_REROLL_DELAY, CaptureSettings, ProfileStore, migrate_profile


class ProfileTests(unittest.TestCase):
    def test_capture_counts_default_persist_and_remain_profile_specific(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            first = store.create("Hunter")
            self.assertEqual((first.max_attempts, first.current_confirmed_count), (10, 0))
            self.assertTrue(first.return_to_title)
            store.save_capture_settings(first.id, CaptureSettings(25, 896, "Bow", "Ice", False))
            second = store.create("Alt")
            self.assertEqual((second.max_attempts, second.current_confirmed_count), (10, 0))
            reloaded = ProfileStore(root).get(first.id)
            self.assertEqual((reloaded.max_attempts, reloaded.current_confirmed_count), (25, 896))
            self.assertEqual((reloaded.weapon, reloaded.element), ("Bow", "Ice"))
            self.assertFalse(reloaded.return_to_title)
            self.assertTrue(second.return_to_title)
            store.save_capture_settings(second.id, CaptureSettings(0, 20))
            reloaded = ProfileStore(root).get(first.id)
            self.assertEqual((reloaded.max_attempts, reloaded.current_confirmed_count), (25, 896))
            data = json.loads(store.path.read_text())
            for entry in data["profiles"]:
                entry.pop("max_attempts")
                entry.pop("current_confirmed_count")
                entry.pop("weapon")
                entry.pop("element")
                entry.pop("return_to_title")
            store.path.write_text(json.dumps(data))
            legacy = ProfileStore(root).get(first.id)
            self.assertEqual((legacy.max_attempts, legacy.current_confirmed_count), (10, 0))
            self.assertFalse(list(root.rglob("profile.json")))
            self.assertTrue(legacy.return_to_title)
            self.assertEqual((legacy.weapon, legacy.element), (CaptureSettings().weapon, CaptureSettings().element))

    def test_reroll_delay_persists_per_profile_and_is_validated(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            first, second = store.create("Hunter"), store.create("Alt")
            self.assertEqual(first.reroll_delay, DEFAULT_REROLL_DELAY)
            store.save_capture_settings(first.id, CaptureSettings(25, 896, "Bow", "Ice", False, 3.5))
            store.save_resolved_count(first.id, 900)
            saved = store.save_reroll_delay(second.id, 2)
            self.assertEqual(saved.reroll_delay, 2.0)
            reloaded = ProfileStore(root)
            self.assertEqual(reloaded.get(first.id).reroll_delay, 3.5)
            self.assertEqual(reloaded.get(first.id).current_confirmed_count, 900)
            self.assertEqual(reloaded.get(second.id).reroll_delay, 2.0)
            for value in (0.4, 30.5, True, "3", None):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    store.save_reroll_delay(first.id, value)
            data = json.loads(store.path.read_text())
            data["profiles"][0].pop("reroll_delay")
            store.path.write_text(json.dumps(data))
            self.assertEqual(ProfileStore(root).get(first.id).reroll_delay, DEFAULT_REROLL_DELAY)

    def test_invalid_counts_and_failed_settings_save_preserve_file(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            profile = store.create("Hunter")
            path = store.path
            original = path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("locked")):
                with self.assertRaisesRegex(OSError, "locked"):
                    store.save_capture_settings(profile.id, CaptureSettings(20, 7))
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(store.get(profile.id), profile)
            self.assertFalse(list(path.parent.glob(".profiles-*.tmp")))
            for weapon, element in (("Unknown", "Fire"), ("Bow", "Unknown")):
                with self.assertRaises(ValueError):
                    CaptureSettings(10, 0, weapon, element)
            for value in (0, 1, "true", None):
                with self.assertRaises(ValueError):
                    CaptureSettings(return_to_title=value)
            for value in (-1, True, "10", 2.5):
                with self.subTest(value=value):
                    with self.assertRaises(ValueError):
                        CaptureSettings(value, 0)
                    data = json.loads(original)
                    data["profiles"][0]["current_confirmed_count"] = value
                    path.write_text(json.dumps(data))
                    with self.assertRaisesRegex(ValueError, "Invalid profile registry"):
                        ProfileStore(root)

    def test_create_reload_selection_and_suffix_collision(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            ids = [
                UUID("00000000-0000-4000-8000-000000abcdef"),
                UUID("00000001-0000-4000-8000-000000abcdef"),
                UUID("00000000-0000-4000-8000-000000123456"),
            ]
            with patch("src.skill_reroller.profiles.uuid4", side_effect=ids):
                first = store.create("Hunter")
                second = store.create("Alt")
            self.assertEqual(first.folder, "abcdef")
            self.assertEqual(second.folder, "123456")
            self.assertEqual(ProfileStore(root).selected_id, second.id)
            store.select(first.id)
            self.assertEqual(ProfileStore(root).selected_id, first.id)
            with self.assertRaisesRegex(ValueError, "already exists"):
                store.create("hunter")

    def test_migration_preserves_images_csv_and_rekeys_overrides(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            profile = store.create("Hunter")
            folder = capture_folder(root, "Bow", "Fire")
            folder.mkdir(parents=True)
            image = save_capture(folder, 901, np.zeros((90, 512, 3), dtype=np.uint8), "Hunter")
            data = image.read_bytes()
            other = save_capture(folder, 901, np.ones((90, 512, 3), dtype=np.uint8), "Alt")
            record = {
                "sha256": hashlib.sha256(data).hexdigest(),
                "primary": "Jin Dahaad's Revolt", "secondary": "Buttery Leathercraft",
            }
            override = folder / "Hunter_OCR_Overides.json"
            override.write_text(json.dumps({"bow/fire/hunter_idx_901.png": record}))
            csv = root / "Hunter_reroll_table.csv"
            csv.write_text("Attempt,Bow_Fire_Primary_Skill,Bow_Fire_Secondary_Skill\n901,Jin Dahaad's Revolt,Buttery Leathercraft\n")
            old_csv = csv.read_bytes()
            migrate_profile(root, profile)
            new_root = profile.output_dir(root)
            new_image = new_root / "Bow" / "Fire" / f"{profile.folder}_Bo_Fi_901.png"
            self.assertEqual(new_image.read_bytes(), data)
            self.assertEqual((new_root / "reroll_table.csv").read_bytes(), old_csv)
            self.assertTrue(other.exists())
            self.assertFalse(image.exists())
            self.assertFalse(csv.exists())
            self.assertFalse(override.exists())
            new_overrides = new_root / "Bow" / "Fire" / "OCR_Overides.json"
            self.assertEqual(json.loads(new_overrides.read_text()), {
                f"bow/fire/{profile.folder}_bo_fi_901.png": record,
            })
            migrate_profile(root, profile)
            review = Mock()
            with patch("src.skill_reroller.ocr_handler.OCRHandler") as ocr:
                self.assertEqual(process_captures(
                    new_root, "Bow", "Fire", review_uncertain=review,
                    profile_suffix=profile.folder,
                ), (1, 0))
                ocr.assert_not_called()
            review.assert_not_called()

    def test_migration_conflict_preserves_all_originals(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            profile = ProfileStore(root).create("Hunter")
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            source = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8), "Hunter")
            target_folder = capture_folder(profile.output_dir(root), "Bow", "Ice")
            target_folder.mkdir(parents=True)
            target = save_capture(
                target_folder, 1, np.ones((90, 512, 3), dtype=np.uint8),
                filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Ice"),
            )
            original = target.read_bytes()
            with self.assertRaises(FileExistsError):
                migrate_profile(root, profile)
            self.assertTrue(source.exists())
            self.assertEqual(target.read_bytes(), original)

    def test_failed_migration_can_resume_without_losing_originals(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            profile = ProfileStore(root).create("Hunter")
            folder = capture_folder(root, "Bow", "Ice")
            folder.mkdir(parents=True)
            source = save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8), "Hunter")
            with patch("src.skill_reroller.profiles.shutil.copyfileobj", side_effect=OSError("disk full")):
                with self.assertRaisesRegex(OSError, "disk full"):
                    migrate_profile(root, profile)
            self.assertTrue(source.exists())
            self.assertFalse(list(root.rglob(".migration-*")))
            migrate_profile(root, profile)
            self.assertFalse(source.exists())

    def test_new_captures_are_isolated_by_profile_folder(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            for name in ("Hunter", "Alt"):
                profile = store.create(name)
                folder = capture_folder(profile.output_dir(root), "Bow", "Fire")
                folder.mkdir(parents=True)
                path = save_capture(
                    folder, 1, np.zeros((90, 512, 3), dtype=np.uint8),
                    filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
                )
                self.assertEqual(path.name, f"{profile.folder}_Bo_Fi_1.png")
            self.assertEqual(len(list(root.rglob("*_Bo_Fi_1.png"))), 2)

    def test_root_and_per_image_overrides_migrate_together(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            profile = ProfileStore(root).create("Hunter")
            folder = capture_folder(root, "Bow", "Fire")
            folder.mkdir(parents=True)
            records = {}
            for index in (1, 2):
                image = save_capture(folder, index, np.zeros((90, 512, 3), dtype=np.uint8), "Hunter")
                record = {
                    "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                    "primary": "Jin Dahaad's Revolt", "secondary": "Buttery Leathercraft",
                }
                if index == 1:
                    image.with_suffix(".png.ocr.json").write_text(json.dumps(record))
                else:
                    records[image.relative_to(root).as_posix().casefold()] = record
            old_root = root / "Hunter_confirmations.json"
            old_root.write_text(json.dumps(records))
            migrate_profile(root, profile)
            target = profile.output_dir(root) / "Bow" / "Fire" / "OCR_Overides.json"
            self.assertEqual(len(json.loads(target.read_text())), 2)
            self.assertFalse(old_root.exists())
            self.assertFalse(list(folder.glob("*.ocr.json")))

    def test_invalid_registry_does_not_get_overwritten(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "profiles.json"
            path.write_text("invalid json")
            with self.assertRaisesRegex(ValueError, "Invalid profile registry"):
                ProfileStore(root)
            self.assertEqual(path.read_text(), "invalid json")


if __name__ == "__main__":
    unittest.main()
