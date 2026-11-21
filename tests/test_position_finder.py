import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import flet as ft
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from src.skill_reroller.position_finder import PositionFinder
from src.skill_reroller.profiles import CaptureSettings, ProfileStore
from src.skill_reroller.weapon_results import WeaponResults
from src.skill_reroller.capture_batch import capture_folder, profile_capture_prefix, save_capture
from src.skill_reroller.gui import create_app


A = ("Jin Dahaad's Revolt", "Buttery Leathercraft")
B = ("Arkveld's Hunger", "Imparted Wisdom")


def records(pairs):
    return {
        str(index): {"index": index, "sha256": "a" * 64, "primary": pair[0], "secondary": pair[1]}
        for index, pair in pairs.items()
    }


class PositionFinderTests(unittest.TestCase):
    def test_master_comparison_replays_scopes_independently_of_profile_candidates(self):
        finder = PositionFinder(records({1: B, 2: B}))
        finder.observe(A)
        finder.observe(B)
        self.assertEqual(finder.candidates, [])
        with TemporaryDirectory() as temp:
            ledger = Path(temp) / "master_gl.parquet"
            pq.write_table(pa.table({
                "Iterator": [101, 102],
                "Bow_Fire_Primary": [A[0], A[0]], "Bow_Fire_Secondary": [A[1], A[1]],
                "Hammer_Ice_Primary": [A[0], B[0]], "Hammer_Ice_Secondary": [A[1], B[1]],
            }), ledger)
            comparison = finder.compare_master(ledger, [("Bow", "Fire"), ("Hammer", "Ice")])
        self.assertIn(102, comparison.candidates)
        self.assertEqual(comparison.unknown_count(102), 0)
        self.assertEqual(comparison.starting_count(102), 100)
        self.assertEqual(finder.candidates, [])
        self.assertEqual(finder.observations, [A, B])

    def test_offset_table_does_not_invent_candidates_before_recorded_coverage(self):
        finder = PositionFinder(records({897: A, 898: B, 899: A, 900: A, 901: B}))
        finder.observe(A)
        self.assertEqual(finder.candidates, [897, 899, 900])
        self.assertTrue(all(index in finder.rows for index in finder.candidates))
        finder.observe(B)
        self.assertEqual(finder.candidates, [898, 901])
        finder.observe(A)
        self.assertEqual(finder.candidates, [899, 902])
        finder.observe(A)
        self.assertEqual(finder.candidates, [900, 903])
        finder.observe(B)
        self.assertEqual(finder.candidates, [901, 904])
        self.assertEqual(finder.starting_count(901), 896)
        self.assertEqual(finder.unknown_count(901), 0)
        self.assertEqual(finder.unknown_count(904), 3)

    def test_offset_internal_gap_is_retained_but_leading_unknown_rows_are_not(self):
        finder = PositionFinder(records({897: A, 899: B}))
        finder.observe(A)
        self.assertEqual(finder.candidates, [897, 898])
        self.assertEqual(finder.unknown_count(898), 1)

    def test_sequence_culls_candidates_and_subtracts_all_captures(self):
        finder = PositionFinder(records({1: A, 2: A, 3: B, 4: A, 5: B, 6: B}))
        finder.observe(A)
        self.assertEqual(finder.candidates, [1, 2, 4])
        finder.observe(B)
        self.assertEqual(finder.candidates, [3, 5])
        finder.observe(B)
        self.assertEqual(finder.candidates, [6])
        self.assertEqual(finder.starting_count(6), 3)
        self.assertEqual(finder.unknown_count(6), 0)

    def test_gaps_and_skips_stay_uncertain_and_do_not_restart_matches(self):
        finder = PositionFinder(records({1: A, 3: B, 4: A}))
        finder.observe(A)
        self.assertEqual(finder.candidates, [1, 2, 4])
        self.assertEqual(finder.unknown_count(2), 1)
        finder.observe(None)
        self.assertEqual(finder.candidates, [2, 3, 5])
        self.assertEqual(finder.starting_count(3), 1)
        self.assertGreater(finder.unknown_count(3), 0)

    def test_empty_invalid_and_non_candidate_positions_rejected(self):
        with self.assertRaises(ValueError):
            PositionFinder({})
        finder = PositionFinder(records({1: A}))
        with self.assertRaises(ValueError):
            finder.observe(("invalid", B[1]))
        self.assertEqual(finder.observations, [])
        finder.observe(B)
        self.assertEqual(finder.candidates, [])
        with self.assertRaises(ValueError):
            finder.starting_count(1)

    def test_switch_tables_keeps_shared_iterator_and_observation_specific_data(self):
        finder = PositionFinder(records({1: A, 3: B, 4: A}))
        finder.observe(A)
        self.assertEqual(finder.candidates, [1, 2, 4])
        finder.set_records(records({1: B, 2: A, 3: B, 4: B, 5: A}))
        self.assertEqual(len(finder.observations), 1)
        self.assertEqual(finder.candidates, [1, 2, 4])
        finder.observe(B)
        self.assertEqual(finder.candidates, [3])
        self.assertEqual(finder.starting_count(3), 1)
        self.assertEqual(finder.unknown_count(3), 1)
        self.assertEqual(finder.rows[4]["primary"], B[0])

    def test_resolved_count_preserves_settings_and_atomic_failure(self):
        with TemporaryDirectory() as temp:
            store = ProfileStore(Path(temp))
            profile = store.create("Hunter")
            store.save_capture_settings(profile.id, CaptureSettings(20, 99, "Bow", "Fire", False))
            store.save_resolved_count(profile.id, 0)
            saved = ProfileStore(Path(temp)).get(profile.id)
            self.assertEqual((saved.current_confirmed_count, saved.max_attempts, saved.weapon, saved.return_to_title),
                             (0, 20, "Bow", False))
            before = store.path.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("locked")):
                with self.assertRaises(OSError):
                    store.save_resolved_count(profile.id, 123)
            self.assertEqual(store.path.read_bytes(), before)
            self.assertEqual(store.get(profile.id).current_confirmed_count, 0)


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class PositionFinderGuiTests(unittest.TestCase):
    def test_batch_then_single_counts_every_capture_and_preserves_catalog(self):
        for completed in (5, 3):
            with self.subTest(completed=completed), TemporaryDirectory() as temp:
                root = Path(temp)
                store = ProfileStore(root)
                profile = store.create("Hunter")
                store.save_resolved_count(profile.id, 99)
                results = WeaponResults(profile.output_dir(root), profile.folder, "Bow", "Fire")
                for index in range(1, 8):
                    results.set_result(f"bow/fire/{profile.folder}_bo_fi_{index}.png",
                                       index, "a" * 64, *(A if index == 1 else B))
                results.save()
                before = results.path.read_bytes()
                page = Mock(views=[], route="/position")
                page.go.side_effect = lambda route: (setattr(page, "route", route), page.on_route_change(None))
                with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                    create_app(page)
                controls = list(walk(page.views[0]))
                next(c for c in controls if getattr(c, "label", None) == "Weapon type").value = "Bow"
                next(c for c in controls if getattr(c, "label", None) == "Element / status").value = "Fire"
                batch = next(c for c in controls if isinstance(c, ft.ElevatedButton)
                             and c.text == "Capture 5 Re-Rolls")
                single = next(c for c in controls if isinstance(c, ft.ElevatedButton)
                              and c.text == "Manual Re-Roll")
                master = next(c for c in controls if isinstance(c, ft.ElevatedButton)
                              and c.text == "Check master ledger")
                reset = next(c for c in controls if isinstance(c, ft.TextButton)
                             and c.text == "Reset finder session")
                self.assertLess(controls.index(batch), controls.index(single))
                self.assertLess(controls.index(single), controls.index(master))
                self.assertLess(controls.index(master), controls.index(reset))
                self.assertTrue(master.disabled)
                self.assertTrue(reset.disabled)
                ledger = root / "master_gl.parquet"
                pq.write_table(pa.table({
                    "Iterator": list(range(101, 108)),
                    "Bow_Fire_Primary": [A[0], *([B[0]] * 6)],
                    "Bow_Fire_Secondary": [A[1], *([B[1]] * 6)],
                }), ledger)
                temporary_roots = []

                def make_game(**kwargs):
                    count = completed if kwargs["max_attempts"] == 5 else 1
                    game = Mock(captures_saved=count)

                    def run():
                        self.assertTrue(batch.disabled)
                        self.assertTrue(single.disabled)
                        self.assertTrue(master.disabled)
                        self.assertTrue(reset.disabled)
                        temporary_roots.append(kwargs["output_dir"])
                        folder = capture_folder(kwargs["output_dir"], "Bow", "Fire")
                        folder.mkdir(parents=True)
                        for index in reversed(range(1, count + 1)):
                            save_capture(
                                folder, index, np.full((90, 512, 3), index, dtype=np.uint8),
                                filename_prefix=profile_capture_prefix(profile.folder, "Bow", "Fire"),
                            )
                    game.run.side_effect = run
                    return game

                with (
                    patch("src.skill_reroller.gui.GameLogic", side_effect=make_game) as game,
                    patch("src.skill_reroller.gui.OCRHandler") as ocr,
                    patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
                    patch("src.skill_reroller.gui.MASTER_LEDGER_PATH", ledger),
                ):
                    seen = []

                    def read(image, **kwargs):
                        seen.append(int(image[0, 0, 0]))
                        return list(A if len(seen) == 1 else B)
                    ocr.return_value.extract_text.side_effect = read
                    batch.on_click(None)
                    self.assertEqual(game.call_args.kwargs["max_attempts"], 5)
                    self.assertEqual(seen, list(range(1, completed + 1)))
                    self.assertFalse(batch.disabled)
                    self.assertFalse(single.disabled)
                    status = "\n".join(c.value for c in walk(page.views[0]) if isinstance(c, ft.Text))
                    self.assertIn(f"{completed} screenshot(s)", status)
                    if completed < 5:
                        self.assertIn("Batch ended early", status)
                    self.assertFalse(master.disabled)
                    self.assertFalse(reset.disabled)
                    master.on_click(None)
                    self.assertEqual(game.call_count, 1)
                    self.assertEqual(ocr.call_count, completed)
                    self.assertEqual(ProfileStore(root).get(profile.id).current_confirmed_count, 99)
                    self.assertTrue(any(
                        c.visible and f"TP: {100 + completed} | Starting GP: 100" in c.value
                        for c in walk(page.views[0]) if isinstance(c, ft.Text)
                    ))
                    single.on_click(None)
                    self.assertEqual(game.call_args.kwargs["max_attempts"], 1)
                candidate = next(c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
                                 and c.text.startswith(f"TP: {completed + 1} "))
                self.assertIn("Starting GP: 0", candidate.text)
                candidate.on_click(None)
                self.assertEqual(ProfileStore(root).get(profile.id).current_confirmed_count, 0)
                self.assertEqual(results.path.read_bytes(), before)
                self.assertTrue(all(not path.exists() for path in temporary_roots))
                reset.on_click(None)
                self.assertTrue(master.disabled)
                self.assertTrue(reset.disabled)

    def test_saved_iterator_is_disabled_and_refreshes_with_profile_and_output(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            first = store.create("First")
            store.save_resolved_count(first.id, 896)
            second = store.create("Second")
            store.select(first.id)
            page = Mock(views=[], route="/position")
            page.go.side_effect = lambda route: (setattr(page, "route", route), page.on_route_change(None))
            with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                create_app(page)
            controls = list(walk(page.views[0]))
            field = next(c for c in controls if getattr(c, "label", None) == "GP")
            self.assertEqual(field.value, "896")
            self.assertTrue(field.read_only)
            self.assertTrue(field.disabled)
            self.assertEqual(field.color, ft.Colors.GREY_500)
            selector = next(c for c in controls if getattr(c, "label", None) == "Character Profile")
            selector.value = second.id
            selector.on_change(None)
            self.assertEqual(field.value, "0")
            store = ProfileStore(root)
            store.save_resolved_count(second.id, 42)
            page.go("/")
            page.go("/position")
            self.assertEqual(field.value, "42")
            empty_root = root / "empty"
            with patch("src.skill_reroller.gui.OUTPUT_DIR", str(empty_root)):
                empty_page = Mock(views=[], route="/position")
                empty_page.go.side_effect = lambda route: (
                    setattr(empty_page, "route", route), empty_page.on_route_change(None),
                )
                create_app(empty_page)
            empty_field = next(c for c in walk(empty_page.views[0])
                               if getattr(c, "label", None) == "GP")
            self.assertEqual(empty_field.value, "")

    def test_one_click_one_roll_then_select_saves_start_without_catalog_writes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            store = ProfileStore(root)
            profile = store.create("Hunter")
            store.save_resolved_count(profile.id, 99)
            results = WeaponResults(profile.output_dir(root), profile.folder, "Bow", "Fire")
            for index, pair in ((1, A), (2, B), (3, B)):
                results.set_result(f"bow/fire/{profile.folder}_bo_fi_{index}.png",
                                   index, "a" * 64, *pair)
            results.save()
            dragon = WeaponResults(profile.output_dir(root), profile.folder, "Bow", "Dragon")
            for index, pair in ((1, B), (2, B), (3, A)):
                dragon.set_result(f"bow/dragon/{profile.folder}_bo_dr_{index}.png",
                                  index, "a" * 64, *pair)
            dragon.save()
            before = results.path.read_bytes()
            page = Mock(views=[], route="/position")
            page.go.side_effect = lambda route: (setattr(page, "route", route), page.on_route_change(None))
            with patch("src.skill_reroller.gui.OUTPUT_DIR", str(root)):
                create_app(page)
            controls = list(walk(page.views[0]))
            iterator_field = next(c for c in controls
                                  if getattr(c, "label", None) == "GP")
            self.assertEqual(iterator_field.value, "99")
            self.assertFalse(any(getattr(c, "label", None) in (
                "Rerolls to capture", "TP",
            ) for c in controls))
            next(c for c in controls if getattr(c, "label", None) == "Weapon type").value = "Bow"
            next(c for c in controls if getattr(c, "label", None) == "Element / status").value = "Fire"
            capture = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Manual Re-Roll")
            def make_game(**kwargs):
                game = Mock(captures_saved=1)
                def run():
                    self.assertTrue(capture.disabled)
                    page.go("/")
                    self.assertEqual(page.route, "/position")
                    folder = capture_folder(kwargs["output_dir"], "Bow", kwargs["weapon_element"])
                    folder.mkdir(parents=True)
                    save_capture(folder, 1, np.zeros((90, 512, 3), dtype=np.uint8),
                                 filename_prefix=profile_capture_prefix(profile.folder, "Bow", kwargs["weapon_element"]))
                game.run.side_effect = run
                return game
            with (
                patch("src.skill_reroller.gui.GameLogic", side_effect=make_game) as game,
                patch("src.skill_reroller.gui.OCRHandler") as ocr,
                patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
            ):
                ocr.return_value.extract_text.return_value = list(A)
                capture.on_click(None)
                self.assertEqual(game.call_count, 1)
                self.assertEqual(game.call_args.kwargs["max_attempts"], 1)
                self.assertFalse(game.call_args.kwargs["return_to_title"])
                def review(dialog):
                    if isinstance(dialog, ft.AlertDialog):
                        fields = [c for c in walk(dialog.content) if isinstance(c, ft.Dropdown)]
                        fields[0].value, fields[1].value = B
                        dialog.actions[1].on_click(None)
                page.open.side_effect = review
                ocr.return_value.extract_text.return_value = ["uncertain"]
                element = next(c for c in controls if getattr(c, "label", None) == "Element / status")
                element.value = "Dragon"
                element.on_change(None)
                self.assertIn("1 screenshot(s)", "\n".join(
                    c.value for c in walk(page.views[0]) if isinstance(c, ft.Text)
                ))
                capture.on_click(None)
                self.assertEqual(game.call_count, 2)
                self.assertEqual(game.call_args.kwargs["weapon_element"], "Dragon")
            candidate = next(c for c in walk(page.views[0])
                             if isinstance(c, ft.ElevatedButton) and c.text.startswith("TP: 2 "))
            self.assertIn("Starting GP: 0", candidate.text)
            self.assertIn("Next (3)", candidate.text)
            self.assertEqual(iterator_field.value, "99")
            candidate.on_click(None)
            self.assertEqual(iterator_field.value, "0")
            self.assertEqual(ProfileStore(root).get(profile.id).current_confirmed_count, 0)
            self.assertEqual(results.path.read_bytes(), before)
            self.assertFalse(list(profile.output_dir(root).rglob("*.png")))


if __name__ == "__main__":
    unittest.main()
