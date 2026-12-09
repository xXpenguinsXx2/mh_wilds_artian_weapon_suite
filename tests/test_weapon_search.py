import base64
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import flet as ft

from src.skill_reroller.gui import create_app
from src.skill_reroller.profiles import ProfileStore
from src.skill_reroller.profile_report import (
    archive_compacted_results, compactable_result_files, generate_master_parquet,
)
from src.skill_reroller.weapon_results import WeaponResults
from src.skill_reroller.config import ELEMENTS, WEAPONS
from src.skill_reroller.scope_icons import ELEMENT_ICON_FILES, WEAPON_ICON_FILES, element_option, weapon_option


PRIMARY = "Jin Dahaad's Revolt"
SECONDARY = "Buttery Leathercraft"
OTHER_PRIMARY = "Arkveld's Hunger"
OTHER_SECONDARY = "Imparted Wisdom"


class WeaponSearchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "abcdef"
        self.results = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        for index, primary, secondary in (
            (10, PRIMARY, SECONDARY),
            (2, PRIMARY, OTHER_SECONDARY),
            (1, OTHER_PRIMARY, SECONDARY),
        ):
            self.results.set_result(
                f"bow/fire/abcdef_bo_fi_{index}.png", index, "a" * 64, primary, secondary,
            )
        self.results.save()

    def test_exact_pair_and_numeric_order(self):
        loaded = WeaponResults(self.root, "abcdef", "Bow", "Fire")
        matches = loaded.find_combinations([(PRIMARY, SECONDARY)])
        self.assertEqual(matches, [
            ("bow/fire/abcdef_bo_fi_10.png", {
                "sha256": "a" * 64, "index": 10, "primary": PRIMARY, "secondary": SECONDARY,
            }),
        ])
        self.assertEqual(
            [row["index"] for _, row in loaded.find_combinations([(PRIMARY, "")])], [2, 10],
        )
        self.assertEqual(
            [row["index"] for _, row in loaded.find_combinations([("", SECONDARY)])], [1, 10],
        )

    def test_or_targets_are_deduplicated_and_blank_rows_ignored(self):
        matches = self.results.find_combinations([
            (PRIMARY, ""), ("", SECONDARY), (PRIMARY, SECONDARY), ("", ""),
        ])
        self.assertEqual([row["index"] for _, row in matches], [1, 2, 10])
        self.assertEqual(len({key for key, _ in matches}), 3)

    def test_empty_and_invalid_targets_raise(self):
        for targets in ([], [("", "")], [(SECONDARY, "")], [("", PRIMARY)], [(PRIMARY + "s", "")]):
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                self.results.find_combinations(targets)

    def test_no_matches_and_scope_isolation_are_read_only(self):
        before = self.results.path.read_bytes()
        self.assertEqual(self.results.find_combinations([(OTHER_PRIMARY, OTHER_SECONDARY)]), [])
        for profile, weapon, element in (
            ("123456", "Bow", "Fire"), ("abcdef", "Hammer", "Fire"), ("abcdef", "Bow", "Ice"),
        ):
            root = self.root if profile == "abcdef" else self.root.parent / profile
            isolated = WeaponResults(root, profile, weapon, element)
            self.assertEqual(isolated.find_combinations([(PRIMARY, SECONDARY)]), [])
        self.assertEqual(self.results.path.read_bytes(), before)
        self.assertFalse((self.root.parent / "123456").exists())
        self.assertFalse(list(self.root.rglob("*.csv")))


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class WeaponSearchGuiTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = ProfileStore(self.root).create("Hunter")
        self.profile_root = self.profile.output_dir(self.root)
        master = patch("src.skill_reroller.skill_library.MASTER_PICTURE_LIBRARY", self.root / "master.json")
        master.start()
        self.addCleanup(master.stop)
        output = patch("src.skill_reroller.gui.OUTPUT_DIR", str(self.root))
        output.start()
        self.addCleanup(output.stop)
        self.page = Mock(views=[], route="/")

        def navigate(route):
            self.page.route = route
            self.page.on_route_change(None)

        self.page.go.side_effect = navigate
        create_app(self.page)

    def controls(self):
        return list(walk(self.page.views[-1]))

    def button(self, text):
        return next(
            c for c in self.controls()
            if isinstance(c, (ft.Button, ft.ElevatedButton, ft.TextButton)) and c.text == text
        )

    def field(self, label):
        return next(c for c in self.controls() if getattr(c, "label", None) == label
                    or getattr(c, "hint_text", None) == label)

    def texts(self):
        return "\n".join(str(c.value) for c in self.controls() if isinstance(c, ft.Text))

    def open_search(self):
        self.page.go("/search")
        self.assertEqual(self.page.route, "/search")
        weapon = self.field("Weapon type")
        weapon.value = "Bow"
        weapon.on_change(None)
        element = self.field("Element / status")
        element.value = "Fire"
        element.on_change(None)

    def select_primary(self):
        primary = next(
            c for c in self.controls() if isinstance(c, ft.Dropdown)
            and (c.label == "Primary Skill" or c.hint_text == "Primary Skill")
        )
        primary.value = PRIMARY

    def save_result(self):
        image_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
            "/x8AAwMCAO+a0AAAAABJRU5ErkJggg=="
        )
        key = f"bow/fire/{self.profile.folder}_bo_fi_2.png"
        path = self.profile_root.joinpath(*key.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image_bytes)
        results = WeaponResults(self.profile_root, self.profile.folder, "Bow", "Fire")
        results.set_result(key, 2, hashlib.sha256(image_bytes).hexdigest(), PRIMARY, SECONDARY)
        results.save()
        return path, image_bytes

    def test_scope_icons_cover_catalog_and_keep_option_values(self):
        image_dir = Path(__file__).resolve().parents[1] / "data" / "gui" / "images"
        self.assertEqual(set(WEAPON_ICON_FILES), set(WEAPONS))
        self.assertEqual(set(ELEMENT_ICON_FILES), set(ELEMENTS))
        for value, filename in [*WEAPON_ICON_FILES.items(), *ELEMENT_ICON_FILES.items()]:
            option = weapon_option(value) if value in WEAPON_ICON_FILES else element_option(value)
            self.assertEqual(option.key, value)
            self.assertIsInstance(option.leading_icon, ft.Image)
            self.assertIn(option.leading_icon, option._get_children())
            self.assertEqual(base64.b64decode(option.leading_icon.src_base64), (image_dir / filename).read_bytes())

    def test_capture_dropdowns_show_icons_without_changing_values(self):
        self.page.go("/reroll")
        weapon = self.field("Weapon type")
        element = self.field("Element / status")
        self.assertEqual({option.key for option in weapon.options}, set(WEAPONS))
        self.assertTrue(all(isinstance(option.leading_icon, ft.Image) for option in weapon.options))
        self.assertEqual({option.key for option in element.options}, set(ELEMENTS))
        self.assertTrue(all(isinstance(option.leading_icon, ft.Image) for option in element.options))

    def test_non_elemental_search_result_shows_both_icons(self):
        results = WeaponResults(self.profile_root, self.profile.folder, "Bow", "None / Non-elemental")
        results.set_manual_result(1, PRIMARY, SECONDARY)
        results.save()
        self.page.go("/search")
        self.select_primary()
        self.button("Find weapons").on_click(None)
        card = next(c for c in self.controls() if isinstance(c, ft.Card))
        self.assertEqual(len([c for c in walk(card) if isinstance(c, ft.Image)]), 2)
        self.assertIn("Bow / None / Non-elemental", self.texts())

    def test_all_scopes_and_independent_filters_keep_result_actions_scoped(self):
        self.save_result()
        for weapon, element in (("Hammer", "Fire"), ("Bow", "Water")):
            results = WeaponResults(self.profile_root, self.profile.folder, weapon, element)
            results.set_manual_result(2, PRIMARY, SECONDARY)
            results.save()
        self.page.go("/search")
        weapon = self.field("Weapon type")
        element = self.field("Element / status")
        self.assertFalse(weapon.value)
        self.assertFalse(element.value)
        self.assertEqual(weapon.hint_style.color, ft.Colors.GREY_500)
        self.assertEqual(element.hint_style.color, ft.Colors.GREY_500)
        primary = next(c for c in self.controls() if isinstance(c, ft.Dropdown)
                       and c.hint_text == "Primary Skill")
        primary.value = PRIMARY
        secondary = next(c for c in self.controls() if isinstance(c, ft.Dropdown)
                         and c.hint_text == "Secondary Skill")
        secondary.value = SECONDARY
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.button("Find weapons").on_click(None)
        self.assertIn("3 matching result(s)", self.texts())
        for scope in ("Bow / Fire", "Bow / Water", "Hammer / Fire"):
            self.assertIn(scope, self.texts())
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        cards = [c for c in self.controls() if isinstance(c, ft.Card)]
        hammer = next(c for c in cards if any(isinstance(t, ft.Text) and t.value == "Hammer / Fire"
                                            for t in walk(c)))
        images = [c for c in walk(hammer) if isinstance(c, ft.Image)]
        self.assertEqual(len(images), 2)
        preview_button = next(c for c in walk(hammer) if isinstance(c, ft.ElevatedButton)
                              and c.text == "Preview")
        with patch("src.skill_reroller.gui.read_capture_image") as preview:
            preview.return_value.png = b"reference"
            preview.return_value.exact = False
            preview_button.on_click(None)
        self.assertIn("Hammer / Fire", self.page.open.call_args.args[0].title.value)
        with patch("src.skill_reroller.gui.TargetedWeaponList") as targets:
            next(c for c in walk(hammer) if isinstance(c, ft.ElevatedButton)
                 and c.text == "Add to Targeted Weapon List").on_click(None)
        self.assertEqual(targets.return_value.add.call_args.args[:2], ("Hammer", "Fire"))
        for w, e, count in (("Bow", None, 2), ("Bow", "Fire", 1),
                            (None, None, 3)):
            with self.subTest(weapon=w, element=e):
                weapon.value, element.value = w, e
                self.button("Find weapons").on_click(None)
                self.assertIn(f"{count} matching result(s)", self.texts())

    def test_filters_only_offer_recorded_scopes_and_reset_unavailable_elements(self):
        self.save_result()
        for weapon, element in (("Bow", "Water"), ("Hammer", "Ice")):
            results = WeaponResults(self.profile_root, self.profile.folder, weapon, element)
            results.set_manual_result(3, PRIMARY, SECONDARY)
            results.save()
        generate_master_parquet(self.profile_root)
        archive_compacted_results(self.profile_root, compactable_result_files(self.profile_root))
        self.page.go("/search")
        weapon = self.field("Weapon type")
        element = self.field("Element / status")
        self.assertEqual({o.key for o in weapon.options}, {"Bow", "Hammer"})
        self.assertTrue(all(isinstance(option.leading_icon, ft.Image) for option in weapon.options))
        self.assertEqual(element.options, [])
        self.assertTrue(element.disabled)
        weapon.value = "Bow"
        weapon.on_change(Mock(control=weapon))
        self.assertEqual({o.key for o in element.options}, {"Fire", "Water"})
        self.assertTrue(all(isinstance(option.leading_icon, ft.Image) for option in element.options))
        self.assertFalse(element.disabled)
        element.value = "Water"
        weapon.value = "Hammer"
        weapon.on_change(Mock(control=weapon))
        self.assertFalse(element.value)
        self.assertEqual({o.key for o in element.options}, {"Ice"})
        element.value = "Ice"
        next(c for c in self.controls() if isinstance(c, ft.IconButton)
             and c.tooltip == "Clear element filter").on_click(None)
        self.assertFalse(element.value)
        self.assertEqual(weapon.value, "Hammer")
        element.value = "Ice"
        next(c for c in self.controls() if isinstance(c, ft.IconButton)
             and c.tooltip == "Clear weapon filter").on_click(None)
        self.assertFalse(weapon.value)
        self.assertFalse(element.value)
        self.assertEqual(element.options, [])
        self.assertTrue(element.disabled)
        empty = ProfileStore(self.root).create("Empty")
        selector = self.field("Character Profile")
        selector.value = empty.id
        selector.on_change(Mock(control=selector))
        self.assertEqual(weapon.options, [])
        self.assertEqual(element.options, [])

    def test_position_finder_only_offers_saved_tables_and_requires_valid_scope(self):
        self.save_result()
        results = WeaponResults(self.profile_root, self.profile.folder, "Hammer", "Ice")
        results.set_manual_result(3, PRIMARY, SECONDARY)
        results.save()
        self.page.go("/position")
        weapon = self.field("Weapon type")
        element = self.field("Element / status")
        self.assertEqual({o.key for o in weapon.options}, {"Bow", "Hammer"})
        self.assertTrue(all(isinstance(option.leading_icon, ft.Image) for option in weapon.options))
        weapon.value = "Bow"
        weapon.on_change(Mock(control=weapon))
        self.assertEqual({o.key for o in element.options}, {"Fire"})
        element.value = "Fire"
        element.on_change(Mock(control=element))
        self.assertFalse(self.button("Capture 5 Re-Rolls").disabled)
        weapon.value = "Hammer"
        weapon.on_change(Mock(control=weapon))
        self.assertFalse(element.value)
        self.assertEqual({o.key for o in element.options}, {"Ice"})
        self.assertTrue(self.button("Capture 5 Re-Rolls").disabled)
        element.value = "Ice"
        element.on_change(Mock(control=element))
        self.assertFalse(self.button("Manual Re-Roll").disabled)
        empty = ProfileStore(self.root).create("Empty")
        selector = self.field("Character Profile")
        selector.value = empty.id
        selector.on_change(Mock(control=selector))
        self.assertEqual(weapon.options, [])
        self.assertEqual(element.options, [])
        self.assertFalse(weapon.value)
        self.assertFalse(element.value)
        self.assertTrue(self.button("Manual Re-Roll").disabled)

    def test_find_and_modal_preview_are_read_only(self):
        path, image_bytes = self.save_result()
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.open_search()
        self.select_primary()
        self.button("Find weapons").on_click(None)
        text = self.texts()
        self.assertIn("Index 2", text)
        self.assertIn(PRIMARY, text)
        self.assertIn(SECONDARY, text)
        self.assertIn("Bow / Fire", text)
        self.assertFalse(any(isinstance(c, ft.Image) and not c.exclude_from_semantics for c in self.controls()))
        preview = self.button("Preview")
        preview.on_click(None)
        dialog = self.page.open.call_args.args[0]
        self.assertIsInstance(dialog, ft.AlertDialog)
        self.assertTrue(dialog.modal)
        images = [c for c in walk(dialog.content) if isinstance(c, ft.Image) and c.src_base64]
        self.assertEqual(len(images), 1)
        self.assertEqual(base64.b64decode(images[0].src_base64), image_bytes)
        dialog.actions[0].on_click(None)
        self.page.close.assert_called_once_with(dialog)
        self.assertFalse(
            any(isinstance(c, ft.Image) and not c.exclude_from_semantics for c in self.controls())
        )
        after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(after, before)

    def test_filter_changes_clear_results_and_back_preserves_capture_form(self):
        self.save_result()
        self.page.go("/reroll")
        resume = self.field("Temporary Position (TP)")
        resume.value = "1234"
        weapon = self.field("Weapon type")
        capture_weapon = weapon.value
        self.page.go("/")
        self.open_search()
        self.select_primary()
        self.button("Find weapons").on_click(None)
        self.assertIn("Index 2", self.texts())
        element = self.field("Element / status")
        element.value = "Water"
        element.on_change(None)
        self.assertNotIn("Index 2", self.texts())
        self.page.on_view_pop(None)
        self.assertEqual(self.page.route, "/")
        self.page.go("/reroll")
        self.assertEqual(self.field("Temporary Position (TP)").value, "1234")
        self.assertEqual(self.field("Weapon type").value, capture_weapon)

    def test_missing_and_changed_png_show_error_without_losing_match(self):
        for missing in (True, False):
            with self.subTest(missing=missing):
                path, _ = self.save_result()
                self.page.go("/")
                self.open_search()
                self.select_primary()
                self.button("Find weapons").on_click(None)
                if missing:
                    path.unlink()
                else:
                    path.write_bytes(b"overwritten screenshot")
                self.button("Preview").on_click(None)
                self.assertIn("Index 2", self.texts())
                self.assertFalse(any(isinstance(c, ft.Image) and not c.exclude_from_semantics for c in self.controls()))
                snackbar = self.page.open.call_args.args[0]
                self.assertIsInstance(snackbar, ft.SnackBar)
                self.assertEqual(snackbar.bgcolor, ft.Colors.RED)
                self.assertTrue(snackbar.content.value)

    def test_search_profile_selection_does_not_change_registry(self):
        second = ProfileStore(self.root).create("Second")
        self.open_search()
        selector = self.field("Character Profile")
        selector.value = self.profile.id
        selector.on_change(None)
        self.assertEqual(ProfileStore(self.root).selected_id, self.profile.id)
        self.select_primary()
        self.button("Find weapons").on_click(None)
        self.assertNotIn("Index 2", self.texts())


if __name__ == "__main__":
    unittest.main()
