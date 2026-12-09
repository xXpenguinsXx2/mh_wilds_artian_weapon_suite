import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import flet as ft

from src.skill_reroller.gui import create_app
from src.skill_reroller.profiles import ProfileStore
from src.skill_reroller.targeted_weapons import TargetedWeaponList
from src.skill_reroller.weapon_results import WeaponResults


PRIMARY = "Jin Dahaad's Revolt"
SECONDARY = "Buttery Leathercraft"
RECORD = {"sha256": "a" * 64, "index": 2, "primary": PRIMARY, "secondary": SECONDARY}
IMAGE = "bow/fire/abcdef_bo_fi_2.png"


class TargetedWeaponListTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "abcdef"
        self.targets = TargetedWeaponList(self.root, "abcdef")

    def test_persistent_snapshot_and_duplicate_add_does_not_write(self):
        self.assertFalse(self.root.exists())
        self.assertEqual(self.targets.path.name, "abcdef_target_upgrades.json")
        self.assertTrue(self.targets.add("Bow", "Fire", IMAGE, RECORD))
        loaded = TargetedWeaponList(self.root, "abcdef")
        self.assertEqual(loaded.weapons, [{
            "weapon": "Bow", "element": "Fire", "image": IMAGE, **RECORD,
        }])
        before = loaded.path.read_bytes()
        with patch.object(Path, "replace", side_effect=AssertionError("unnecessary write")):
            self.assertFalse(loaded.add("Bow", "Fire", IMAGE, RECORD))
        self.assertEqual(loaded.path.read_bytes(), before)

    def test_old_filename_is_loaded_and_preserved_on_next_save(self):
        self.targets.add("Bow", "Fire", IMAGE, RECORD)
        legacy = self.root / "targeted_weapons.json"
        self.targets.path.rename(legacy)
        before = legacy.read_bytes()
        loaded = TargetedWeaponList(self.root, "abcdef")
        self.assertEqual(len(loaded.weapons), 1)
        loaded.add("Bow", "Fire", IMAGE, RECORD)
        self.assertTrue(loaded.path.exists())
        self.assertEqual(legacy.read_bytes(), before)
        self.assertEqual(len(TargetedWeaponList(self.root, "abcdef").weapons), 1)

    def test_remove_preserves_legacy_source_and_rejects_stale_snapshot(self):
        self.targets.add("Bow", "Fire", IMAGE, RECORD)
        legacy = self.root / "targeted_weapons.json"
        self.targets.path.rename(legacy)
        before = legacy.read_bytes()
        loaded = TargetedWeaponList(self.root, "abcdef")
        selected = loaded.weapons[0]
        loaded.add("Bow", "Fire", IMAGE, {**RECORD, "sha256": "b" * 64})
        with self.assertRaisesRegex(ValueError, "collection changed"):
            loaded.remove(selected)
        updated = TargetedWeaponList(self.root, "abcdef")
        updated.remove(updated.weapons[0])
        self.assertEqual(TargetedWeaponList(self.root, "abcdef").weapons, [])
        self.assertEqual(legacy.read_bytes(), before)

    def test_failed_remove_preserves_target_file(self):
        self.targets.add("Bow", "Fire", IMAGE, RECORD)
        before = self.targets.path.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("locked")):
            with self.assertRaisesRegex(OSError, "locked"):
                self.targets.remove(self.targets.weapons[0])
        self.assertEqual(self.targets.path.read_bytes(), before)
        self.assertEqual(len(self.targets.weapons), 1)

    def test_updates_snapshot_and_keeps_weapon_element_and_profile_separate(self):
        self.targets.add("Bow", "Fire", IMAGE, RECORD)
        self.targets.add("Bow", "Fire", IMAGE, {**RECORD, "sha256": "b" * 64})
        self.targets.add("Bow", "Ice", "bow/ice/abcdef_bo_ic_2.png", RECORD)
        self.targets.add("Hammer", "Fire", "hammer/fire/abcdef_ha_fi_2.png", RECORD)
        other = TargetedWeaponList(self.root.parent / "123456", "123456")
        other.add("Bow", "Fire", "bow/fire/123456_bo_fi_2.png", RECORD)
        loaded = TargetedWeaponList(self.root, "abcdef")
        self.assertEqual(len(loaded.weapons), 3)
        self.assertEqual(loaded.weapons[0]["sha256"], "b" * 64)
        self.assertEqual(len(other.weapons), 1)

    def test_failed_save_preserves_previous_file_and_in_memory_list(self):
        self.targets.add("Bow", "Fire", IMAGE, RECORD)
        before = self.targets.path.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("locked")):
            with self.assertRaisesRegex(OSError, "locked"):
                self.targets.add("Bow", "Fire", IMAGE, {**RECORD, "sha256": "b" * 64})
        self.assertEqual(self.targets.path.read_bytes(), before)
        self.assertEqual(self.targets.weapons[0]["sha256"], "a" * 64)
        self.assertFalse(list(self.root.glob(".targets-*.tmp")))

    def test_malformed_or_wrong_profile_list_is_not_overwritten(self):
        self.root.mkdir()
        for data in (
            "{broken",
            json.dumps({"schema_version": 1, "profile": "123456", "weapons": []}),
            json.dumps({"schema_version": 1, "profile": "abcdef", "weapons": [{}]}),
        ):
            self.targets.path.write_text(data, encoding="utf-8")
            with self.assertRaises(ValueError):
                TargetedWeaponList(self.root, "abcdef")
            self.assertEqual(self.targets.path.read_text(encoding="utf-8"), data)

    def test_invalid_add_does_not_create_files(self):
        for image, record in (
            ("../fire/weapon.png", RECORD), (IMAGE, {**RECORD, "index": 0}),
            (IMAGE, {**RECORD, "primary": SECONDARY}),
        ):
            with self.subTest(image=image, record=record), self.assertRaises(ValueError):
                self.targets.add("Bow", "Fire", image, record)
        self.assertFalse(self.root.exists())


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class TargetedWeaponGuiTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = ProfileStore(self.root).create("Hunter")
        self.output = self.profile.output_dir(self.root)
        results = WeaponResults(self.output, self.profile.folder, "Bow", "Fire")
        for index in (2, 10):
            results.set_result(
                f"bow/fire/{self.profile.folder}_bo_fi_{index}.png",
                index, "a" * 64, PRIMARY, SECONDARY,
            )
        results.save()
        self.before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.page = Mock(views=[], route="/search")

        def navigate(route):
            self.page.route = route
            self.page.on_route_change(None)

        self.page.go.side_effect = navigate
        with patch("src.skill_reroller.gui.OUTPUT_DIR", str(self.root)):
            create_app(self.page)
        self.controls = list(walk(self.page.views[-1]))
        for label, value in (("Weapon type", "Bow"), ("Element / status", "Fire")):
            next(c for c in self.controls if getattr(c, "hint_text", None) == label).value = value
        next(c for c in self.controls if isinstance(c, ft.Dropdown) and c.hint_text == "Primary Skill").value = PRIMARY
        next(
            c for c in self.controls if isinstance(c, ft.ElevatedButton) and c.text == "Find weapons"
        ).on_click(None)
        self.controls = list(walk(self.page.views[-1]))
        self.buttons = [
            c for c in self.controls
            if isinstance(c, ft.ElevatedButton) and c.text == "Add to Targeted Weapon List"
        ]

    def test_buttons_left_of_preview_save_correct_row_snapshot_and_deduplicate(self):
        self.assertEqual(len(self.buttons), 2)
        for button in self.buttons:
            row = next(c for c in self.controls if isinstance(c, ft.Row) and button in c.controls)
            self.assertEqual(row.controls[row.controls.index(button) + 1].text, "Preview")
        next(c for c in self.controls if getattr(c, "hint_text", None) == "Weapon type").value = "Hammer"
        self.buttons[0].on_click(None)
        self.buttons[0].on_click(None)
        self.buttons[1].on_click(None)
        saved = TargetedWeaponList(self.output, self.profile.folder)
        self.assertEqual([target["index"] for target in saved.weapons], [2, 10])
        self.assertEqual([target["weapon"] for target in saved.weapons], ["Bow", "Bow"])
        self.assertEqual(saved.weapons[1]["image"], f"bow/fire/{self.profile.folder}_bo_fi_10.png")
        for path, before in self.before.items():
            self.assertEqual(path.read_bytes(), before)
        self.assertEqual(
            {path for path in self.root.rglob("*") if path.is_file()} - set(self.before),
            {saved.path},
        )

    def test_save_failure_is_explicit_and_retry_works(self):
        with (
            patch.object(Path, "replace", side_effect=OSError("disk locked")),
            self.assertLogs(level="ERROR"),
        ):
            self.buttons[0].on_click(None)
        snackbar = self.page.open.call_args.args[0]
        self.assertEqual(snackbar.bgcolor, ft.Colors.RED)
        self.assertIn("disk locked", snackbar.content.value)
        self.assertFalse((self.output / f"{self.profile.folder}_target_upgrades.json").exists())
        self.buttons[0].on_click(None)
        self.assertEqual(len(TargetedWeaponList(self.output, self.profile.folder).weapons), 1)


if __name__ == "__main__":
    unittest.main()
