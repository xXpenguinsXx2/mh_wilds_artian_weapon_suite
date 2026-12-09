import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import flet as ft
import flet.canvas as cv

from src.skill_reroller.config import ELEMENTS, WEAPONS, GROUP_SKILLS, SERIES_SKILLS
from src.skill_reroller.profiles import ProfileStore
from src.skill_reroller.targeted_weapons import TargetedWeaponList
from src.skill_reroller.weapon_results import WeaponResults
from src.skill_reroller.weapon_table_visualizer import (
    GRID_HEADER_HEIGHT, ROW_HEIGHT, VIEWPORT_HEIGHT, weapon_table_visualizer_view,
)


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


def select_all(view):
    next(c for c in walk(view) if isinstance(c, ft.TextButton) and c.text == "Select all").on_click(None)


class WeaponTableVisualizerTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        store = ProfileStore(self.root)
        self.first = store.create("First Hunter")
        self.second = store.create("Second Hunter")
        self.empty = store.create("Empty Hunter")
        store.save_resolved_count(self.first.id, 50)
        store.save_resolved_count(self.second.id, 0)
        self.pair = f"{SERIES_SKILLS[0]}+{GROUP_SKILLS[0]}"
        self.write_results(self.first, "Bow", "Fire", list(range(1, 31)))
        self.write_results(self.first, "Bow", "Ice", [45, 80])
        self.write_results(self.second, "Great Sword", "Water", [4, 8])
        self.errors = []

    def write_results(self, profile, weapon, element, indexes):
        result = WeaponResults(profile.output_dir(self.root), profile.folder, weapon, element)
        safe_element = element.replace(" / ", " - ")
        for index in indexes:
            key = (
                f"{weapon}/{safe_element}/"
                f"{profile.folder}_{weapon}_{safe_element}_{index}.png"
            ).casefold()
            result.set_result(
                key, index, "a" * 64, SERIES_SKILLS[0], GROUP_SKILLS[0],
            )
        result.save()

    def make_view(self, selected_profile):
        page = Mock()
        page.update = Mock()
        page.go = Mock()
        view, reload = weapon_table_visualizer_view(
            page,
            lambda: self.root,
            lambda: selected_profile["id"],
            self.errors.append,
            (ft.Row(), ft.Row()),
        )
        return page, view, reload

    def test_filtering_paging_jump_and_profile_reload_are_read_only(self):
        saved_path = self.root / "profiles.json"
        result_paths = list(self.root.rglob("*.json"))
        before = {path: path.read_bytes() for path in [saved_path, *result_paths]}
        selected_profile = {"id": self.first.id}
        page, view, reload = self.make_view(selected_profile)
        controls = list(walk(view))

        saved_count = next(
            control for control in controls
            if isinstance(control, ft.Text)
            and control.value == "GP: 50"
        )
        def filter_button(name):
            return next(c for c in walk(view) if isinstance(c, ft.FilledButton) and c.tooltip == name)

        self.assertNotEqual(filter_button("Bow").bgcolor, ft.Colors.YELLOW)
        self.assertNotEqual(filter_button("Fire").bgcolor, ft.Colors.YELLOW)
        self.assertTrue(filter_button("Hammer").disabled)
        grid = next(
            c.content for c in controls if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None
        )
        self.assertFalse(grid.controls[0].content.controls[0].content.controls)
        self.assertTrue(grid.controls[3].visible)
        self.assertEqual(grid.controls[3].content.content.value, "Iterator")
        self.assertIn("next upgrade is 51", next(
            c.value for c in controls if isinstance(c, ft.Text) and "next upgrade is" in c.value
        ))

        clear_all = next(
            c for c in controls if isinstance(c, ft.TextButton) and c.text == "Clear all"
        )
        filter_button("Bow").on_click(None)
        self.assertFalse(grid.controls[0].content.controls[0].content.controls)
        filter_button("Fire").on_click(None)
        self.assertTrue(grid.controls[0].content.controls[0].content.controls)
        self.assertFalse(any(
            isinstance(c, ft.Semantics) and c.label == "Bow / Ice"
            for c in walk(grid.controls[2])
        ))
        clear_all.on_click(None)
        controls = list(walk(view))
        self.assertIn("Select one or more populated", next(
            c.value for c in controls if isinstance(c, ft.Text) and "Select one or more populated" in c.value
        ))
        self.assertNotEqual(filter_button("Bow").bgcolor, ft.Colors.YELLOW)
        self.assertFalse(grid.controls[0].content.controls[0].content.controls)

        select_all = next(
            c for c in controls if isinstance(c, ft.TextButton) and c.text == "Select all"
        )
        select_all.on_click(None)
        grid = next(
            c.content for c in controls if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None
        )
        self.assertLessEqual(len(grid.controls[0].content.controls[0].content.controls), 25)
        grid_text = "\n".join(
            c.value for c in walk(grid) if isinstance(c, ft.Text) and isinstance(c.value, str)
        )
        self.assertIn("50  ·  SAVED", grid_text)
        self.assertIn("Unknown", grid_text)
        next_page = next(
            c for c in controls if isinstance(c, ft.OutlinedButton) and c.text == "Next page"
        )
        previous_page = next(
            c for c in controls if isinstance(c, ft.OutlinedButton) and c.text == "Previous page"
        )
        previous_page.on_click(None)
        next_page.on_click(None)

        jump_input = next(
            c for c in controls if isinstance(c, ft.TextField) and c.label == "Iterator"
        )
        jump_input.value = "75"
        next(c for c in controls if isinstance(c, ft.ElevatedButton)
             and c.text == "Jump to iterator").on_click(None)
        self.assertIn("Viewing iterator 75", next(
            c.value for c in controls if isinstance(c, ft.Text) and "Viewing iterator" in c.value
        ))
        self.assertIn("75", "\n".join(
            c.value for c in walk(grid) if isinstance(c, ft.Text) and isinstance(c.value, str)
        ))
        next(c for c in controls if isinstance(c, ft.OutlinedButton)
             and c.text == "Go to saved position").on_click(None)
        self.assertIn("50  ·  SAVED", "\n".join(
            c.value for c in walk(grid) if isinstance(c, ft.Text) and isinstance(c.value, str)
        ))

        selected_profile["id"] = self.second.id
        reload()
        controls = list(walk(view))
        self.assertTrue(any(
            c.value == "GP: 0"
            for c in controls if isinstance(c, ft.Text)
        ))
        self.assertNotEqual(filter_button("Water").bgcolor, ft.Colors.YELLOW)
        self.assertTrue(filter_button("Fire").disabled)
        self.assertFalse(grid.controls[0].content.controls[0].content.controls)
        select_all.on_click(None)
        self.assertIn("0  ·  SAVED", "\n".join(
            c.value for c in walk(grid) if isinstance(c, ft.Text) and isinstance(c.value, str)
        ))
        self.assertEqual(
            {path: path.read_bytes() for path in [saved_path, *result_paths]},
            before,
        )
        page.update.assert_called()
        self.assertEqual(self.errors, [])

    def test_empty_profile_and_malformed_json_are_reported(self):
        selected_profile = {"id": self.empty.id}
        _, view, reload = self.make_view(selected_profile)
        controls = list(walk(view))
        self.assertTrue(any(
            isinstance(c, ft.Text) and c.value == "No data"
            for c in controls
        ))
        self.assertTrue(any(
            isinstance(c, ft.Text) and "no populated Weapon_Elements" in c.value
            for c in controls
        ))

        result_path = next(self.root.rglob(f"{self.first.folder}_Bow_Fire.json"))
        result_path.write_text("{bad json", encoding="utf-8")
        selected_profile["id"] = self.first.id
        reload()
        self.assertTrue(self.errors)
        self.assertIn("Could not load Weapon Table Visualizer", self.errors[-1])

    def test_icon_rails_filter_intersections_and_toolbar_is_one_line(self):
        self.write_results(self.first, "Hammer", "Fire", [50])
        self.write_results(self.first, "Hammer", "Water", [50])
        before = {path: path.read_bytes() for path in self.root.rglob("*.json")}
        _, view, _ = self.make_view({"id": self.first.id})
        select_all(view)

        def filter_button(name):
            return next(c for c in walk(view) if isinstance(c, ft.FilledButton) and c.tooltip == name)

        def header_labels():
            pan = next(c for c in walk(view) if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
            return [c.label for c in walk(pan.content.controls[2]) if isinstance(c, ft.Semantics)]

        self.assertEqual(header_labels(), ["Hammer / Fire", "Hammer / Water", "Bow / Fire", "Bow / Ice"])
        self.assertEqual(filter_button("Bow").bgcolor, ft.Colors.YELLOW)
        self.assertTrue(filter_button("Dragon").disabled)
        self.assertLess(filter_button("Dragon").content.opacity, filter_button("Fire").content.opacity)
        self.assertTrue(next(
            c for c in walk(view) if isinstance(c, ft.Semantics) and c.content is filter_button("Bow")
        ).selected)
        filter_button("Fire").on_click(None)
        self.assertEqual(header_labels(), ["Hammer / Water", "Bow / Ice"])
        filter_button("Hammer").on_click(None)
        self.assertEqual(header_labels(), ["Bow / Ice"])
        filter_button("Ice").on_click(None)
        self.assertEqual(header_labels(), [])
        self.assertTrue(filter_button("Bow").bgcolor == ft.Colors.YELLOW)

        toolbar = next(
            c for c in walk(view) if isinstance(c, ft.Row)
            and any(isinstance(child, ft.ElevatedButton) and child.text == "Jump to iterator" for child in c.controls)
        )
        self.assertFalse(toolbar.wrap)
        self.assertEqual(
            [getattr(child, "text", None) for child in toolbar.controls],
            [None, "Jump to iterator", "Reset pan", "Clear all", "Select all"],
        )
        next(c for c in toolbar.controls if getattr(c, "text", None) == "Clear all").on_click(None)
        self.assertNotEqual(filter_button("Bow").bgcolor, ft.Colors.YELLOW)
        select_all(view)
        self.assertEqual(len(header_labels()), 4)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_profile_note_and_page_navigation_have_separate_responsive_rows(self):
        _, view, _ = self.make_view({"id": self.first.id})
        rows = [c for c in walk(view) if isinstance(c, ft.Row)]
        note_row = next(
            row for row in rows
            if any(isinstance(c, ft.Text) and "next upgrade is" in (c.value or "")
                   for c in row.controls)
        )
        note = next(c for c in note_row.controls if isinstance(c, ft.Text)
                    and "next upgrade is" in (c.value or ""))
        nav_row = next(
            row for row in rows
            if any(isinstance(c, ft.OutlinedButton) and c.text == "Previous page"
                   for c in row.controls)
        )
        self.assertIsNot(note_row, nav_row)
        self.assertTrue(note.expand)
        self.assertEqual(nav_row.scroll, ft.ScrollMode.AUTO)
        self.assertEqual(
            [c.text for c in nav_row.controls if isinstance(c, ft.OutlinedButton)],
            ["Previous page", "Next page", "Go to saved position"],
        )
        self.assertFalse(any(isinstance(c, ft.OutlinedButton) for c in note_row.controls))

    def test_known_cells_overlay_iterator_and_keep_skills_only_in_tooltip(self):
        _, view, _ = self.make_view({"id": self.first.id})
        select_all(view)
        jump = next(c for c in walk(view) if isinstance(c, ft.TextField) and c.label == "Iterator")
        jump.value = "45"
        next(c for c in walk(view) if isinstance(c, ft.ElevatedButton) and c.text == "Jump to iterator").on_click(None)
        pan = next(c for c in walk(view) if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
        rows = pan.content.controls[0].content.controls[0].content.controls
        indices = pan.content.controls[1].content.controls[0].content.controls
        row = next(row for row, number in zip(rows, indices, strict=True)
                   if number.content.controls[0].content.value.split()[0] == "45")
        unknown, known = row.content.controls
        self.assertEqual([c.value for c in walk(unknown) if isinstance(c, ft.Text)], ["Unknown"])
        self.assertFalse(any(isinstance(c, ft.Image) for c in walk(unknown)))
        self.assertEqual(len([c for c in walk(known) if isinstance(c, ft.Image)]), 2)
        self.assertEqual([c.value for c in walk(known) if isinstance(c, ft.Text)], ["45"])
        self.assertIn("Iterator: 45", known.tooltip)
        self.assertIn(SERIES_SKILLS[0], known.tooltip)
        self.assertIn(GROUP_SKILLS[0], known.tooltip)
        self.assertIsNone(known.on_hover)
        self.assertFalse(any(
            isinstance(c, ft.Text) and (
                SERIES_SKILLS[0] in (c.value or "") or "Hover over a weapon" in (c.value or "")
            )
            for c in walk(view)
        ))

    def test_jump_and_saved_position_are_visible_with_virtualized_rows(self):
        _, view, _ = self.make_view({"id": self.first.id})
        select_all(view)
        pan = next(c for c in walk(view) if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
        index_layer = pan.content.controls[1].content.controls[0]

        def assert_visible(index):
            rows = index_layer.content.controls
            row = next(i for i, control in enumerate(rows)
                       if control.content.controls[0].content.value.split()[0] == str(index))
            top = index_layer.top + row * ROW_HEIGHT
            self.assertGreaterEqual(top, 0)
            self.assertLessEqual(top + ROW_HEIGHT, VIEWPORT_HEIGHT - GRID_HEADER_HEIGHT)
            self.assertLess(len(rows), 25)

        assert_visible(50)
        jump = next(c for c in walk(view) if isinstance(c, ft.TextField) and c.label == "Iterator")
        jump.value = "75"
        next(c for c in walk(view) if isinstance(c, ft.ElevatedButton) and c.text == "Jump to iterator").on_click(None)
        assert_visible(75)
        next(c for c in walk(view) if isinstance(c, ft.OutlinedButton) and c.text == "Go to saved position").on_click(None)
        assert_visible(50)

    def test_rails_align_with_iterator_corner_and_retain_column_headers(self):
        _, view, _ = self.make_view({"id": self.first.id})
        pan = next(c for c in walk(view) if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
        grid = pan.content
        corner = grid.controls[3]
        layout = next(c for c in walk(view) if isinstance(c, ft.Row) and any(
            isinstance(child, ft.Container) and child.content is pan for child in c.controls
        ))
        weapons = layout.controls[0]
        sidebar = weapons.content
        weapon_rail = sidebar.controls[0]
        divider = sidebar.controls[1]
        element_rail = sidebar.controls[2]
        self.assertEqual(grid.controls[2].top, 0)
        self.assertEqual(grid.controls[0].top, corner.content.height)
        element_button = next(c for c in walk(element_rail) if isinstance(c, ft.FilledButton))
        weapon_button = next(c for c in walk(weapon_rail) if isinstance(c, ft.FilledButton))
        self.assertGreater(element_button.content.width, weapon_button.content.width)
        self.assertLessEqual(element_button.content.height, element_button.height)
        self.assertEqual(divider.color, "#80633A")
        select_all(view)
        self.assertTrue(grid.controls[2].content.controls[0].content.controls)

    def test_resize_keeps_all_filters_visible_and_updates_viewport(self):
        _, view, _ = self.make_view({"id": self.first.id})
        canvas = next(c for c in walk(view) if isinstance(c, cv.Canvas))
        layout = canvas.content
        weapon_panel, table_panel = layout.controls
        pan = table_panel.content
        select_all(view)
        for width, height in ((720, 600), (480, 300), (1200, 900), (640, 240)):
            canvas.on_resize(Mock(width=width, height=height))
            sidebar = weapon_panel.content
            weapon_rail, divider, element_rail = sidebar.controls
            weapon_buttons = [c for c in walk(weapon_rail) if isinstance(c, ft.FilledButton)]
            element_buttons = [c for c in walk(element_rail) if isinstance(c, ft.FilledButton)]
            self.assertEqual(len(weapon_buttons), len(WEAPONS))
            self.assertEqual(len(element_buttons), len(ELEMENTS))
            rows = weapon_rail.controls
            self.assertEqual(len(rows), 7)
            self.assertTrue(all(len(row.controls) == 2 for row in rows))
            weapon_height = sum(row.controls[0].content.height for row in rows) + weapon_rail.spacing * (len(rows) - 1)
            element_rows = element_rail.controls
            self.assertEqual(len(element_rows), 5)
            element_height = sum(row.height for row in element_rows) + element_rail.spacing * (len(element_rows) - 1)
            self.assertAlmostEqual(weapon_height + divider.height + element_height, height)
            self.assertAlmostEqual(weapon_height, (height - 1) * 7 / 12)
            self.assertAlmostEqual(element_height, (height - 1) * 5 / 12)
            self.assertEqual((divider.height, divider.thickness, sidebar.spacing), (1, 1, 0))
            self.assertIsNone(weapon_panel.bgcolor)
            self.assertTrue(all(
                row.height == row.controls[0].content.content.height
                == row.controls[1].content.content.height for row in element_rows
            ))
            self.assertTrue(all(
                row.controls[0].content.height == row.controls[1].content.height for row in rows
            ))
            self.assertLess(weapon_panel.width, width - 100)
            self.assertIsInstance(element_rail, ft.Column)
            self.assertEqual(
                [[c.content.content.tooltip for c in row.controls] for row in element_rows],
                [
                    ["Fire", "Poison"],
                    ["Water", "Paralysis"],
                    ["Thunder", "Sleep"],
                    ["Ice", "Blast"],
                    ["Dragon", "None / Non-elemental"],
                ],
            )
            self.assertEqual(pan.content.height, height - 2)
            bow = next(c for c in weapon_buttons if c.tooltip == "Bow")
            before = bow.bgcolor
            bow.on_click(None)
            bow = next(c for c in walk(weapon_panel) if isinstance(c, ft.FilledButton) and c.tooltip == "Bow")
            self.assertNotEqual(bow.bgcolor, before)
            fire = next(c for c in walk(element_rail) if isinstance(c, ft.FilledButton) and c.tooltip == "Fire")
            before = fire.bgcolor
            fire.on_click(None)
            fire = next(c for c in walk(element_rail) if isinstance(c, ft.FilledButton) and c.tooltip == "Fire")
            self.assertNotEqual(fire.bgcolor, before)

        canvas.on_resize(Mock(width=1200, height=900))
        bow = next(c for c in walk(weapon_panel) if isinstance(c, ft.FilledButton) and c.tooltip == "Bow")
        fire = next(c for c in walk(weapon_panel) if isinstance(c, ft.FilledButton) and c.tooltip == "Fire")
        self.assertAlmostEqual(bow.content.width, 33.6)
        self.assertAlmostEqual(fire.content.width, 40.8)
        self.assertTrue(canvas.expand)
        self.assertFalse(any(isinstance(c, ft.ListView) for c in walk(view)))
        self.assertFalse(any(isinstance(c, ft.Text) and "populated tables selected" in (c.value or "") for c in walk(view)))
        self.assertFalse(any(
            isinstance(c, ft.Text) and c.visible and "aligned rows" in (c.value or "")
            for c in walk(view)
        ))

    def test_scroll_wheel_pans_both_axes_and_clamps_at_edges(self):
        page, view, _ = self.make_view({"id": self.first.id})
        page.width = 220
        select_all(view)
        pan = next(c for c in walk(view) if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
        reset = next(c for c in walk(view) if isinstance(c, ft.OutlinedButton) and c.text == "Reset pan")
        reset.on_click(None)
        layer = pan.content.controls[0].content.controls[0]
        header = pan.content.controls[2].content.controls[0]
        index = pan.content.controls[1].content.controls[0]
        page.update.reset_mock()
        pan.on_scroll(Mock(scroll_delta_x=25, scroll_delta_y=30))
        self.assertEqual((layer.left, layer.top), (-25, -30))
        self.assertEqual(header.left, layer.left)
        self.assertEqual(index.top, layer.top)
        page.update.assert_called_once_with(layer, header, index)
        pan.on_scroll(Mock(scroll_delta_x=100000, scroll_delta_y=100000))
        edge = (layer.left, layer.top)
        pan.on_scroll(Mock(scroll_delta_x=100000, scroll_delta_y=100000))
        self.assertEqual((layer.left, layer.top), edge)
        pan.on_scroll(Mock(scroll_delta_x=-100000, scroll_delta_y=-100000))
        self.assertEqual((layer.left, layer.top), (0, 0))
        next(c for c in walk(view) if isinstance(c, ft.TextButton) and c.text == "Clear all").on_click(None)
        pan.on_scroll(Mock(scroll_delta_x=30, scroll_delta_y=30))
        self.assertFalse(layer.content.controls)

    def test_right_click_targets_exact_cell_and_binds_original_profile(self):
        selected_profile = {"id": self.first.id}
        before = {path: path.read_bytes() for path in self.root.rglob("*.json")}

        def add_target(root, code, weapon, element, key, record):
            TargetedWeaponList(root, code).add(weapon, element, key, record)

        page = Mock()
        view, reload = weapon_table_visualizer_view(
            page, lambda: self.root, lambda: selected_profile["id"],
            self.errors.append, (ft.Row(), ft.Row()), add_targeted_weapon=add_target,
        )
        select_all(view)
        controls = list(walk(view))
        gestures = [
            c for c in controls if isinstance(c, ft.GestureDetector) and c.on_secondary_tap is not None
        ]
        self.assertTrue(gestures)
        grid = next(c for c in controls if isinstance(c, ft.Column) and c.tight)
        for row in grid.controls[1:]:
            for cell in row.content.controls:
                texts = [c.value for c in walk(cell) if isinstance(c, ft.Text)]
                if texts == ["Unknown", "Unknown"]:
                    self.assertNotIsInstance(cell, ft.GestureDetector)
        pan_area = next(c for c in controls if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
        header_labels = [c.label for c in walk(pan_area.content.controls[2]) if isinstance(c, ft.Semantics)]
        self.assertEqual(header_labels[:2], ["Bow / Fire", "Bow / Ice"])
        self.assertFalse(any("+" in text for text in (
            c.value for c in walk(grid) if isinstance(c, ft.Text) and isinstance(c.value, str)
        )))
        original_callback = gestures[-1].on_secondary_tap
        original_callback(None)
        self.assertFalse(TargetedWeaponList(self.first.output_dir(self.root), self.first.folder).path.exists())
        dialog = page.open.call_args.args[0]
        self.assertIn("Bow / Ice", dialog.content.value)
        self.assertIn("Iterator: 80", dialog.content.value)
        self.assertIn(self.first.folder, dialog.content.value)
        dialog.actions[0].on_click(None)
        self.assertFalse(TargetedWeaponList(self.first.output_dir(self.root), self.first.folder).path.exists())
        original_callback(None)
        page.open.call_args.args[0].actions[1].on_click(None)
        yellow_cells = [
            c for c in walk(view) if isinstance(c, ft.Container) and c.bgcolor == ft.Colors.YELLOW
        ]
        self.assertEqual(len(yellow_cells), 1)
        self.assertIn("80", [c.value for c in walk(yellow_cells[0]) if isinstance(c, ft.Text)])
        self.assertIn(SERIES_SKILLS[0], yellow_cells[0].tooltip)
        self.assertIn(GROUP_SKILLS[0], yellow_cells[0].tooltip)
        targets = TargetedWeaponList(self.first.output_dir(self.root), self.first.folder)
        self.assertEqual(len(targets.weapons), 1)
        target = targets.weapons[0]
        self.assertEqual((target["weapon"], target["element"], target["index"]), ("Bow", "Ice", 80))
        self.assertEqual(target["primary"], SERIES_SKILLS[0])
        self.assertEqual(target["secondary"], GROUP_SKILLS[0])
        self.assertEqual(target["sha256"], "a" * 64)
        original_callback(None)
        page.open.call_args.args[0].actions[1].on_click(None)
        self.assertEqual(len(TargetedWeaponList(
            self.first.output_dir(self.root), self.first.folder,
        ).weapons), 1)
        selected_profile["id"] = self.second.id
        reload()
        select_all(view)
        original_callback(None)
        page.open.call_args.args[0].actions[1].on_click(None)
        self.assertFalse(TargetedWeaponList(
            self.second.output_dir(self.root), self.second.folder,
        ).path.exists())
        second_cell = next(
            c for c in walk(view)
            if isinstance(c, ft.GestureDetector) and c.on_secondary_tap is not None
        )
        second_cell.on_secondary_tap(None)
        page.open.call_args.args[0].actions[1].on_click(None)
        second_target = TargetedWeaponList(
            self.second.output_dir(self.root), self.second.folder,
        ).weapons[0]
        self.assertEqual((second_target["weapon"], second_target["element"], second_target["index"]),
                         ("Great Sword", "Water", 4))
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(self.errors, [])

    def test_right_click_rejects_targets_not_ahead_of_saved_iterator(self):
        added = []
        page = Mock()
        view, _ = weapon_table_visualizer_view(
            page, lambda: self.root, lambda: self.first.id,
            self.errors.append, (ft.Row(), ft.Row()),
            add_targeted_weapon=lambda *args: added.append(args),
        )
        select_all(view)

        def gesture_at(index):
            jump = next(c for c in walk(view) if isinstance(c, ft.TextField) and c.label == "Iterator")
            jump.value = str(index)
            next(c for c in walk(view) if isinstance(c, ft.ElevatedButton) and c.text == "Jump to iterator").on_click(None)
            pan_area = next(c for c in walk(view) if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None)
            grid = pan_area.content.controls[0].content.controls[0].content
            numbers = pan_area.content.controls[1].content.controls[0].content
            for row, number in zip(grid.controls, numbers.controls, strict=True):
                if number.content.controls[0].content.value.split()[0] == str(index):
                    return next(c for c in row.content.controls if isinstance(c, ft.GestureDetector))
            raise AssertionError(f"No targetable cell at {index}")

        # Saved iterator is 50: 45 is behind it.
        gesture_at(45).on_secondary_tap(None)
        page.open.assert_not_called()
        self.assertIn("not ahead of GP 50", self.errors[-1])

        # Equal to the saved iterator is also rejected.
        ProfileStore(self.root).save_resolved_count(self.first.id, 80)
        gesture_at(80).on_secondary_tap(None)
        page.open.assert_not_called()
        self.assertIn("not ahead of GP 80", self.errors[-1])

        # Saved iterator advancing past the target after the dialog opens blocks the write.
        ProfileStore(self.root).save_resolved_count(self.first.id, 79)
        gesture_at(80).on_secondary_tap(None)
        dialog = page.open.call_args.args[0]
        ProfileStore(self.root).save_resolved_count(self.first.id, 85)
        dialog.actions[1].on_click(None)
        self.assertEqual(added, [])
        self.assertIn("GP 85", self.errors[-1])

        ProfileStore(self.root).save_resolved_count(self.first.id, 79)
        gesture_at(80).on_secondary_tap(None)
        page.open.call_args.args[0].actions[1].on_click(None)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0][-1]["index"], 80)

    def test_left_drag_pans_table_within_bounds_and_reset_returns_home(self):
        page, view, _ = self.make_view({"id": self.first.id})
        page.width = 220
        select_all(view)
        controls = list(walk(view))
        pan_area = next(
            c for c in controls if isinstance(c, ft.GestureDetector) and c.on_pan_update is not None
        )
        layer = pan_area.content.controls[0].content.controls[0]
        index_layer = pan_area.content.controls[1].content.controls[0]
        header_layer = pan_area.content.controls[2].content.controls[0]
        corner_layer = pan_area.content.controls[3]
        next(c for c in controls if isinstance(c, ft.OutlinedButton) and c.text == "Reset pan").on_click(None)
        self.assertEqual((layer.left, layer.top), (0, 0))

        pan_area.on_pan_update(Mock(delta_x=-120, delta_y=-90))
        self.assertEqual((layer.left, layer.top), (-120, -90))
        self.assertEqual((header_layer.left, header_layer.top), (-120, 0))
        self.assertEqual((index_layer.left, index_layer.top), (0, -90))
        self.assertEqual((corner_layer.left, corner_layer.top), (0, 0))
        numbers = [c for c in walk(index_layer) if isinstance(c, ft.Text)]
        self.assertTrue(numbers)
        self.assertTrue(all(c.weight == ft.FontWeight.BOLD for c in numbers))
        self.assertTrue(all(layer.bgcolor for layer in (header_layer, index_layer, corner_layer)))
        pan_area.on_pan_update(Mock(delta_x=500, delta_y=500))
        self.assertEqual((layer.left, layer.top), (0, 0))
        self.assertEqual((header_layer.left, index_layer.top), (0, 0))
        pan_area.on_pan_update(Mock(delta_x=-100000, delta_y=-100000))
        self.assertLess(layer.left, 0)
        self.assertLess(layer.top, 0)
        self.assertGreater(layer.left, -100000)
        self.assertGreater(layer.top, -100000)

        next(c for c in controls if isinstance(c, ft.OutlinedButton) and c.text == "Reset pan").on_click(None)
        self.assertEqual((layer.left, layer.top), (0, 0))
        self.assertEqual(self.errors, [])

    def test_all_tables_virtualize_pan_without_whole_page_updates(self):
        records = {
            f"{i}.manual": {"index": i, "sha256": "", "primary": SERIES_SKILLS[0],
                            "secondary": GROUP_SKILLS[0]} for i in range(1, 81)
        }
        page = Mock(width=720)
        with patch("src.skill_reroller.weapon_table_visualizer.WeaponResults") as loader:
            loader.return_value.records = records
            view, reload = weapon_table_visualizer_view(
                page, lambda: self.root, lambda: self.first.id, self.errors.append, (),
                add_targeted_weapon=Mock(),
            )
            select_all(view)
            self.assertEqual(loader.call_count, len(WEAPONS) * len(ELEMENTS))
            pan_area = next(c for c in walk(view) if isinstance(c, ft.GestureDetector)
                            and c.on_pan_update is not None)
            page.update.reset_mock()
            for _ in range(100):
                pan_area.on_pan_update(Mock(delta_x=-2000, delta_y=-10))
                self.assertLess(len(list(walk(pan_area))), 1200)
            self.assertTrue(all(len(call.args) == 3 for call in page.update.call_args_list))
            header = pan_area.content.controls[2].content.controls[0].content
            self.assertTrue(any(c.label == f"{WEAPONS[-1]} / {ELEMENTS[-1]}"
                                for c in walk(header) if isinstance(c, ft.Semantics)))
            page.width = 1200
            pan_area.on_pan_update(Mock(delta_x=0, delta_y=0))
            self.assertLess(len(list(walk(pan_area))), 1700)
            reload()
            self.assertEqual(loader.call_count, 2 * len(WEAPONS) * len(ELEMENTS))
        self.assertEqual(self.errors, [])

    def test_persistent_target_highlights_follow_filters_saved_row_and_profile(self):
        results = WeaponResults(self.first.output_dir(self.root), self.first.folder, "Bow", "Ice")
        key, record = next((key, record) for key, record in results.records.items() if record["index"] == 45)
        TargetedWeaponList(self.first.output_dir(self.root), self.first.folder).add("Bow", "Ice", key, record)
        # A stale snapshot must not mark a different current result as targeted.
        fire = WeaponResults(self.first.output_dir(self.root), self.first.folder, "Bow", "Fire")
        fire_key, fire_record = next(iter(fire.records.items()))
        TargetedWeaponList(self.first.output_dir(self.root), self.first.folder).add(
            "Bow", "Fire", fire_key, {**fire_record, "sha256": "b" * 64},
        )
        store = ProfileStore(self.root)
        store.save_resolved_count(self.first.id, 45)
        selected_profile = {"id": self.first.id}
        _, view, reload = self.make_view(selected_profile)
        select_all(view)

        def yellow():
            return [c for c in walk(view) if isinstance(c, ft.Container) and c.bgcolor == ft.Colors.YELLOW]

        self.assertEqual(len(yellow()), 1)
        self.assertTrue(any(c.value == "45  ·  SAVED" for c in walk(view) if isinstance(c, ft.Text)))
        self.assertTrue(all(
            c.color == ft.Colors.BLACK for c in walk(yellow()[0]) if isinstance(c, ft.Text)
        ))
        ice = next(c for c in walk(view) if isinstance(c, ft.FilledButton) and c.tooltip == "Ice")
        ice.on_click(None)
        self.assertEqual(len(yellow()), 0)
        ice = next(c for c in walk(view) if isinstance(c, ft.FilledButton) and c.tooltip == "Ice")
        ice.on_click(None)
        self.assertEqual(len(yellow()), 1)
        selected_profile["id"] = self.second.id
        reload()
        self.assertEqual(len(yellow()), 0)
        selected_profile["id"] = self.first.id
        reload()
        self.assertEqual(len(yellow()), 0)
        select_all(view)
        self.assertEqual(len(yellow()), 1)
        self.assertEqual(self.errors, [])

    def test_no_profile_and_invalid_jump_are_explicit(self):
        selected_profile = {"id": self.first.id}
        _, view, reload = self.make_view(selected_profile)
        select_all(view)
        controls = list(walk(view))
        grid = next(c for c in controls if isinstance(c, ft.Column) and c.tight)
        self.assertTrue(grid.controls)
        selected_profile["id"] = None
        reload()
        controls = list(walk(view))
        self.assertTrue(any(
            isinstance(c, ft.Text) and "Choose a Character Profile" in c.value
            for c in controls
        ))
        self.assertFalse(grid.controls)
        selected_profile["id"] = self.first.id
        reload()
        controls = list(walk(view))
        jump_input = next(
            c for c in controls if isinstance(c, ft.TextField) and c.label == "Iterator"
        )
        jump_input.value = "-1"
        next(c for c in controls if isinstance(c, ft.ElevatedButton)
             and c.text == "Jump to iterator").on_click(None)
        self.assertTrue(any(
            isinstance(c, ft.Text) and "non-negative whole-number" in c.value
            for c in controls
        ))


if __name__ == "__main__":
    unittest.main()
