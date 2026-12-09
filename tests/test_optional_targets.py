import hashlib
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, mock_open, patch
from urllib.parse import parse_qs, urlsplit

import flet as ft
import numpy as np

from src.skill_reroller.gui import create_app
from src.skill_reroller.capture_batch import capture_folder, profile_capture_prefix
from src.skill_reroller.game_logic import GameLogic
from src.skill_reroller.input_manager import ReturnToTitleError
from src.skill_reroller.config import GROUP_SKILLS, SERIES_SKILLS, STOP_KEY
from src.skill_reroller.profiles import CaptureSettings, ProfileStore
from src.skill_reroller.profile_report import generate_master_parquet
from src.skill_reroller.weapon_results import WeaponResults
from src.skill_reroller.ui_strings import ui_text


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class OptionalTargetTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = ProfileStore(self.root).create("Hunter")
        output = patch("src.skill_reroller.gui.OUTPUT_DIR", str(self.root))
        output.start()
        self.addCleanup(output.stop)
        screenshots = patch("src.skill_reroller.gui.save_error_screenshot", create=True)
        self.error_screenshot = screenshots.start()
        self.addCleanup(screenshots.stop)

    def test_background_can_be_selected_remembered_and_turned_off(self):
        preference = self.root / "background.txt"

        def settings(page):
            page.route = "/settings"
            page.on_route_change(None)
            return next(c for c in walk(page.views[0]) if getattr(c, "label", None) == "Background")

        with patch("src.skill_reroller.gui.BACKGROUND_PREFERENCE", preference):
            page = Mock(views=[], route="/")
            create_app(page)
            picker = settings(page)
            self.assertEqual(picker.value, "off")
            self.assertIsNone(page.views[0].decoration)
            self.assertIsNone(page.views[0].bgcolor)
            picker.value = "hoh-rainforest.jpg"
            picker.on_change(Mock(control=picker))
            self.assertTrue(page.views[0].decoration.image.src_base64)
            self.assertEqual(page.views[0].bgcolor, ft.Colors.TRANSPARENT)
            page.route = "/armory"
            page.on_route_change(None)
            self.assertTrue(page.views[0].decoration.image.src_base64)
            self.assertEqual(page.views[0].bgcolor, ft.Colors.TRANSPARENT)

            restarted = Mock(views=[], route="/")
            create_app(restarted)
            picker = settings(restarted)
            self.assertEqual(picker.value, "hoh-rainforest.jpg")
            self.assertEqual(restarted.views[0].bgcolor, ft.Colors.TRANSPARENT)
            picker.value = "off"
            picker.on_change(Mock(control=picker))
            self.assertIsNone(restarted.views[0].decoration)
            self.assertIsNone(restarted.views[0].bgcolor)
            self.assertEqual(preference.read_text(encoding="utf-8").strip(), "off")

    def test_feedback_button_is_available_on_every_screen(self):
        page = Mock(views=[], route="/")
        create_app(page)
        for route in ("/", "/reroll", "/search", "/process", "/position", "/settings", "/visualize", "/armory"):
            with self.subTest(route=route):
                page.route = route
                page.on_route_change(None)
                bar = next(c for c in page.views[0].controls if isinstance(c, ft.AppBar))
                buttons = [c for c in bar.actions if getattr(c, "tooltip", None) == "Send feedback"]
                self.assertEqual(len(buttons), 1)
                buttons[0].on_click(None)
                self.assertEqual(page.open.call_args.args[0].title.value, "Send feedback")

    def test_tool_lists_do_not_lazily_index_hidden_controls(self):
        page = Mock(views=[], route="/")
        create_app(page)
        for route in ("/", "/reroll", "/search", "/process", "/position", "/settings", "/visualize", "/armory"):
            with self.subTest(route=route):
                page.route = route
                page.on_route_change(None)
                lists = [c for c in walk(page.views[0]) if isinstance(c, ft.ListView)]
                for control in lists:
                    self.assertFalse(control.build_controls_on_demand)

    def test_feedback_opens_encoded_draft_only_with_a_comment_and_mail_app(self):
        page = Mock(views=[], route="/", can_launch_url=Mock(return_value=False))
        with patch("src.skill_reroller.gui.FEEDBACK_EMAIL", "feedback@example.test"):
            create_app(page)
            page.on_route_change(None)
            bar = page.views[0].controls[0]
            bar.actions[-1].on_click(None)
        dialog = page.open.call_args.args[0]
        comment, status = dialog.content.controls
        draft = dialog.actions[-1]
        comment.value = " \n "
        draft.on_click(None)
        self.assertTrue(comment.error_text)
        page.can_launch_url.assert_not_called()
        comment.value = "Fast & easy?\nPlease +1"
        draft.on_click(None)
        page.launch_url.assert_not_called()
        self.assertIn("Copy your comment", status.value)
        page.can_launch_url.return_value = True
        draft.on_click(None)
        uri = urlsplit(page.launch_url.call_args.args[0])
        self.assertEqual((uri.scheme, uri.path), ("mailto", "feedback@example.test"))
        self.assertEqual(parse_qs(uri.query), {
            "subject": ["Artian Weapon Suite feedback"],
            "body": ["Fast & easy?\r\nPlease +1"],
        })

    def test_feedback_without_an_inbox_can_be_copied(self):
        page = Mock(views=[], route="/")
        with patch("src.skill_reroller.gui.FEEDBACK_EMAIL", ""):
            create_app(page)
            page.on_route_change(None)
            page.views[0].controls[0].actions[-1].on_click(None)
        dialog = page.open.call_args.args[0]
        dialog.content.controls[0].value = "My comment"
        self.assertTrue(dialog.actions[-1].disabled)
        dialog.actions[-2].on_click(None)
        page.set_clipboard.assert_called_once_with("My comment")
        page.launch_url.assert_not_called()

    def test_main_menu_opens_tool_and_back_preserves_form(self):
        page = Mock(views=[], route="/")

        def navigate(route):
            page.route = route
            page.on_route_change(None)

        page.go.side_effect = navigate
        create_app(page)
        self.assertEqual(page.title, "MH Wilds Artian Weapon Suite")
        self.assertEqual(len(page.views), 1)
        self.assertEqual(page.views[0].route, "/")
        menu_controls = list(walk(page.views[0]))
        self.assertFalse(any(getattr(c, "label", None) == "Rerolls to capture" for c in menu_controls))
        launch = next(
            c for c in menu_controls if isinstance(c, ft.ElevatedButton)
            and c.text == "OCR Auto Capture"
        )
        launch.on_click(None)
        self.assertEqual(page.views[0].route, "/reroll")
        controls = list(walk(page.views[0]))
        resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
        resume.value = "1234"
        bar = page.views[0].controls[0]
        bar.leading.on_click(None)
        self.assertEqual(page.views[0].route, "/")
        launch = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
            and c.text == "OCR Auto Capture"
        )
        launch.on_click(None)
        self.assertIn(resume, list(walk(page.views[0])))
        self.assertEqual(resume.value, "1234")
        page.on_view_pop(None)
        self.assertEqual(page.views[0].route, "/")
        page.on_view_pop(None)
        self.assertEqual(len(page.views), 1)

    def test_reroll_modes_keep_gogma_skills_active_and_block_reinforcements(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        header = page.views[0].controls[0]
        self.assertEqual(header.title.value, "Re-Roll Automation Tool")
        controls = list(walk(page.views[0]))
        available = next(c for c in controls if isinstance(c, ft.Text) and c.value == "Gogma Skills")
        active_tab = next(c for c in controls if isinstance(c, ft.Container) and c.content is available)
        upcoming = next(c for c in controls if isinstance(c, ft.Container) and c.tooltip == "Coming soon")
        setup = next(c for c in controls if isinstance(c, ft.Text) and c.value == "Capture setup")
        self.assertEqual(active_tab.bgcolor, header.bgcolor)
        self.assertEqual(available.semantics_label, "Gogma Skills, selected")
        self.assertLess(controls.index(available), controls.index(upcoming))
        self.assertLess(controls.index(upcoming), controls.index(setup))
        self.assertEqual(upcoming.content.text, "Gog/Artian Reinforcements")
        self.assertTrue(upcoming.content.disabled)

    def test_reroll_links_to_processing_tool_and_resolved_count_is_read_only(self):
        page = Mock(views=[], route="/reroll")

        def navigate(route):
            page.route = route
            page.on_route_change(None)

        page.go.side_effect = navigate
        create_app(page)
        controls = list(walk(page.views[0]))
        self.assertFalse(any(
            isinstance(c, ft.ElevatedButton) and c.text == "Process Captures" for c in controls
        ))
        self.assertFalse(any(getattr(c, "label", None) == "Reprocess all images" for c in controls))
        resolved = next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)")
        self.assertTrue(resolved.read_only)
        self.assertTrue(resolved.disabled)
        link = next(
            c for c in controls if isinstance(c, ft.ElevatedButton)
            and c.text == "Process Captured Images"
        )
        self.assertTrue(link.expand)
        self.assertFalse(any(
            isinstance(c, ft.Text) and c.value == "Process captured images"
            for c in controls
        ))
        link.on_click(None)
        self.assertEqual(page.views[0].route, "/process")

    def test_auto_defaults_on_and_off_records_results_without_game_or_screenshot(self):
        ProfileStore(self.root).save_resolved_count(self.profile.id, 3)
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        mode = next(c for c in controls if isinstance(c, ft.Switch) and c.label == "Auto")
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        auto_row = next(c for c in controls if isinstance(c, ft.Row) and run in c.controls)
        forward = next(c for c in controls if isinstance(c, ft.OutlinedButton) and c.text == "+")
        back = next(c for c in controls if isinstance(c, ft.OutlinedButton) and c.text == "-")
        resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
        warning = page.views[0].controls[-1].content.controls[0]
        primary = next(c for c in controls if getattr(c, "label", None) == "Primary skill")
        secondary = next(c for c in controls if getattr(c, "label", None) == "Secondary skill")
        save = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Save result")
        manual_entry = next(c for c in controls if isinstance(c, ft.Column) and save in c.controls)
        known_details = next(
            c for c in controls if isinstance(c, ft.Card)
            and any(isinstance(child, ft.Text) and child.value == "Recorded results" for child in walk(c))
        )
        self.assertTrue(mode.value)
        self.assertTrue(auto_row.visible)
        self.assertTrue(known_details.visible)
        self.assertFalse(manual_entry.visible)
        folder = self.profile.output_dir(self.root)
        with (
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.InputManager") as inputs,
            patch("src.skill_reroller.gui.ScreenReader") as screen,
            patch("src.skill_reroller.gui.OCRHandler") as ocr,
        ):
            mode.value = False
            mode.on_change(None)
            self.assertFalse(auto_row.visible)
            self.assertFalse(known_details.visible)
            self.assertTrue(manual_entry.visible)
            index = next(c for c in controls if isinstance(c, ft.Text) and c.value == "Result index: 3")
            save.on_click(None)
            self.assertIsNone(
                WeaponResults(folder, folder.name, self.profile.weapon, self.profile.element).result_at(3)
            )
            self.assertEqual(resume.value, "")
            primary.value, secondary.value = SERIES_SKILLS[0], GROUP_SKILLS[0]
            with (
                patch.object(WeaponResults, "save", side_effect=OSError("disk full")),
            ):
                save.on_click(None)
            self.assertEqual(resume.value, "")
            self.assertFalse(page.views[0].controls[-1].visible)
            save.on_click(None)
            self.assertEqual(resume.value, "4")
            self.assertIn("TP: 3 (+0)", warning.value)
            forward.on_click(None)
            self.assertEqual(index.value, "Result index: 4")
            self.assertFalse(primary.value)
            primary.value, secondary.value = SERIES_SKILLS[0], GROUP_SKILLS[0]
            save.on_click(None)
            self.assertEqual(resume.value, "5")
            self.assertIn("TP: 4 (+1)", warning.value)
            back.on_click(None)
            self.assertEqual((primary.value, secondary.value), (SERIES_SKILLS[0], GROUP_SKILLS[0]))
            save.on_click(None)
            self.assertEqual(resume.value, "5")
            self.assertIn("TP: 4 (+1)", warning.value)
            mode.value = True
            mode.on_change(None)
            mode.value = False
            mode.on_change(None)
            self.assertEqual(index.value, "Result index: 4")
            save.on_click(None)
            self.assertEqual(resume.value, "5")
            back.on_click(None)
            resume.value = "8"
            save.on_click(None)
            self.assertEqual(resume.value, "8")
            self.assertIn("TP: 4 (+1)", warning.value)
            back.on_click(None)
            back.on_click(None)
            self.assertTrue(back.disabled)
            self.assertEqual(index.value, "Result index: 1")
            mode.value = True
            mode.on_change(None)
            self.assertTrue(auto_row.visible)
            self.assertTrue(known_details.visible)
            self.assertFalse(manual_entry.visible)
            forward.on_click(None)
            self.assertEqual(index.value, "Result index: 1")
            save.on_click(None)
            for tool in (game, inputs, screen, ocr):
                tool.assert_not_called()
        results = WeaponResults(folder, folder.name, self.profile.weapon, self.profile.element)
        self.assertEqual(results.result_at(3)["primary"], SERIES_SKILLS[0])
        self.assertIsNone(results.result_at(1))
        self.assertEqual(results.result_at(4)["primary"], SERIES_SKILLS[0])
        self.assertEqual(list(folder.rglob("*.png")), [])
        self.assertTrue(page.views[0].controls[-1].visible)
        self.assertEqual(ProfileStore(self.root).get(self.profile.id).current_confirmed_count, 3)
        with (
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            game.return_value.captures_saved = 0
            game.return_value.stop_requested = True
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 8)

    def test_empty_capture_status_retains_original_green_message(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        expected = (
            f"{self.profile.weapon} / {self.profile.element}: "
            "no captures or processed results for this combination."
        )
        status = next(c for c in walk(page.views[0]) if isinstance(c, ft.Text) and c.value == expected)
        self.assertEqual(status.color, ft.Colors.GREEN)

    def test_capture_status_counts_unprocessed_pngs_not_just_saved_results(self):
        root = self.profile.output_dir(self.root)
        folder = capture_folder(root, self.profile.weapon, self.profile.element)
        folder.mkdir(parents=True)
        prefix = profile_capture_prefix(self.profile.folder, self.profile.weapon, self.profile.element)
        for index in range(1, 901):
            (folder / f"{prefix}{index}.png").write_bytes(b"pending capture")
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        status = next(c for c in walk(page.views[0]) if isinstance(c, ft.Text)
                      and "(0 ahead | 900 unprocessed)" in (c.value or ""))
        self.assertEqual(status.color, ft.Colors.AMBER)
        self.assertEqual(
            status.value,
            "0 results successfully resolved for the selected profile (0 ahead | 900 unprocessed). "
            "Make sure this is the proper weapon you'd like to re-roll before proceeding.",
        )
        self.assertNotIn("no saved results", status.value)
        controls = list(walk(page.views[0]))
        matches = [c for c in controls if isinstance(c, ft.Text) and "900 unprocessed" in (c.value or "")]
        self.assertEqual(matches, [status])
        heading = next(c for c in controls if isinstance(c, ft.Text) and c.value == "Recorded results")
        capture = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        self.assertLess(controls.index(heading), controls.index(status))
        self.assertLess(controls.index(status), controls.index(capture))

    def test_capture_status_only_counts_png_positions_absent_from_results(self):
        root = self.profile.output_dir(self.root)
        folder = capture_folder(root, self.profile.weapon, self.profile.element)
        folder.mkdir(parents=True)
        prefix = profile_capture_prefix(self.profile.folder, self.profile.weapon, self.profile.element)
        results = WeaponResults(root, root.name, self.profile.weapon, self.profile.element)
        for index in (1, 2):
            path = folder / f"{prefix}{index}.png"
            path.write_bytes(b"original capture")
            results.set_result(path.relative_to(root).as_posix().casefold(), index,
                               hashlib.sha256(path.read_bytes()).hexdigest(),
                               SERIES_SKILLS[0], GROUP_SKILLS[0])
        results.save()
        (folder / f"{prefix}2.png").write_bytes(b"changed capture")
        unprocessed = folder / f"{prefix}3.png"
        unprocessed.write_bytes(b"new capture")
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        status = next(c for c in walk(page.views[0]) if isinstance(c, ft.Text)
                      and "(2 ahead | 1 unprocessed)" in (c.value or ""))
        self.assertEqual(status.color, ft.Colors.AMBER)
        controls = list(walk(page.views[0]))
        resolved = next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)")
        weapon = next(c for c in controls if getattr(c, "label", None) == "Weapon type")
        resolved.value = "2"
        weapon.on_change(None)
        self.assertIn("2 results successfully resolved for the selected profile (2 ahead | 1 unprocessed).", status.value)
        self.assertEqual(status.color, ft.Colors.AMBER)
        unprocessed.unlink()
        page.on_route_change(None)
        status = next(c for c in walk(page.views[0]) if isinstance(c, ft.Text)
                      and "Nothing is recorded beyond your GP" in (c.value or ""))
        self.assertEqual(status.color, ft.Colors.GREEN)

    def test_recorded_results_count_merged_parquet_and_json_without_duplicates(self):
        folder = self.profile.output_dir(self.root)
        results = WeaponResults(folder, folder.name, self.profile.weapon, self.profile.element)
        for index in (2, 10):
            results.set_result(
                f"{self.profile.weapon}/{self.profile.element.replace(' / ', ' - ')}/{index}.png".casefold(),
                index, "0" * 64,
                sorted(SERIES_SKILLS)[0], sorted(GROUP_SKILLS)[0],
            )
            if index == 2:
                results.save()
                generate_master_parquet(folder)
        results.save()
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        resolved = next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)")
        weapon = next(c for c in controls if getattr(c, "label", None) == "Weapon type")
        details = next(c for c in controls if isinstance(c, ft.Text)
                       and "results successfully resolved" in (c.value or ""))
        for gp in (3, 10, 12):
            with self.subTest(gp=gp):
                resolved.value = str(gp)
                weapon.on_change(None)
                self.assertEqual(
                    details.value,
                    (
                        "2 results successfully resolved for the selected profile (2 ahead | 0 unprocessed). "
                        "Make sure this is the proper weapon you'd like to re-roll before proceeding."
                    ) if gp < 10 else (
                        f"{self.profile.weapon} / {self.profile.element}: known through position 10 "
                        f"(2 processed results). Nothing is recorded beyond your GP of {gp}."
                    ),
                )
                self.assertEqual(details.color, ft.Colors.AMBER if gp < 10 else ft.Colors.GREEN)

    def test_known_results_are_shown_and_over_50_ahead_needs_confirmation(self):
        folder = self.profile.output_dir(self.root)
        results = WeaponResults(folder, folder.name, self.profile.weapon, self.profile.element)
        safe_element = self.profile.element.replace(" / ", " - ")
        for index in range(1, 61):
            results.set_result(
                f"{self.profile.weapon}/{safe_element}/{index}.png".casefold(), index, "0" * 64,
                sorted(SERIES_SKILLS)[0], sorted(GROUP_SKILLS)[0],
            )
        results.save()
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        details = next(
            c for c in controls if isinstance(c, ft.Text) and "results successfully resolved" in (c.value or "")
        )
        reroll_count = next(c for c in controls if getattr(c, "label", None) == "Rerolls to capture")
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        self.assertLess(controls.index(reroll_count), controls.index(details))
        self.assertLess(controls.index(details), controls.index(run))
        self.assertIn("60 results successfully resolved for the selected profile (60 ahead | 0 unprocessed).", details.value)
        self.assertEqual(details.color, ft.Colors.AMBER)
        self.assertIn("Make sure this is the proper weapon you'd like to re-roll before proceeding.", details.value)
        resolved = next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)")
        with (
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            game.return_value.stop_requested = False
            game.return_value.captures_saved = 0
            run.on_click(None)
            game.assert_not_called()
            dialog = page.open.call_args.args[0]
            self.assertIsInstance(dialog, ft.AlertDialog)
            self.assertIn("60 processed results are already recorded at or after index 1", dialog.content.value)
            self.assertIn("You can still reroll to verify previous results.", dialog.content.value)
            cancel, start = dialog.actions
            cancel.on_click(None)
            game.assert_not_called()
            run.on_click(None)
            page.open.call_args.args[0].actions[1].on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 1)

            # Exactly 50 known ahead does not ask.
            game.reset_mock()
            page.open.reset_mock()
            resolved.value = "10"
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 11)
            self.assertFalse(any(
                isinstance(call.args[0], ft.AlertDialog) for call in page.open.call_args_list
            ))

    def test_return_to_title_is_only_offered_after_alt_q_stop(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        back = next(
            c for c in controls if isinstance(c, ft.ElevatedButton)
            and c.text == "Return to Title (no save)"
        )
        self.assertTrue(back.disabled)
        patches = (
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        )

        warning = page.views[0].controls[-1]

        def run_once(alt_q):
            def fake_game(**kwargs):
                game = Mock(captures_saved=1, stop_requested=alt_q)

                def run_game():
                    self.assertTrue(warning.visible)
                    self.assertIn("keyboard, mouse, or controller", warning.content.controls[0].value)
                    self.assertIn("Press Alt + Q at any time to pause", warning.content.controls[0].value)
                    self.assertIn("click Resume Capture", warning.content.controls[0].value)
                    kwargs["on_reroll_started"]()
                    kwargs["on_capture_saved"](kwargs["capture_start_index"])
                    self.assertIn("| Status: (Capturing OCR)", warning.content.controls[0].value)
                    self.assertNotIn("Resume automatic capture", warning.content.controls[0].value)
                    if alt_q:
                        kwargs["on_reroll_started"]()
                        game.captures_saved = 2
                        kwargs["on_capture_saved"](kwargs["capture_start_index"] + 1)
                        kwargs["on_stop_requested"]()

                game.run.side_effect = run_game
                return game

            with patch("src.skill_reroller.gui.GameLogic", side_effect=fake_game):
                for item in patches:
                    item.start()
                try:
                    run.on_click(None)
                finally:
                    for item in patches:
                        item.stop()

        run_once(alt_q=False)
        self.assertTrue(back.disabled)
        self.assertEqual(run.text, "Capture Rerolls")
        self.assertTrue(warning.visible)
        self.assertIn("Capture completed and returned to title without saving.", warning.content.controls[0].value)
        self.assertIn("End time:", warning.content.controls[0].value)
        run_once(alt_q=True)
        self.assertFalse(back.disabled)
        self.assertEqual(run.text, "resume capture")
        self.assertTrue(warning.visible)
        self.assertIn("| Status: (Paused)", warning.content.controls[0].value)
        self.assertNotIn("keyboard, mouse, or controller", warning.content.controls[0].value)
        self.assertEqual(warning.content.controls[0].value.splitlines()[0], "TP: 2 (+2) | Status: (Paused)")
        mode = next(c for c in controls if isinstance(c, ft.Switch) and c.label == "Auto")
        mode.value = False
        mode.on_change(None)
        self.assertTrue(any(isinstance(c, ft.Text) and c.value == "Result index: 2" for c in controls))
        mode.value = True
        mode.on_change(None)
        self.assertIn(
            ui_text("text_068"),
            warning.content.controls[0].value,
        )
        for route in ("/", "/process", "/search", "/position", "/settings", "/visualize", "/reroll"):
            page.route = route
            page.on_route_change(None)
            self.assertIs(page.views[0].controls[-1], warning)
            self.assertTrue(warning.visible)

        inputs = Mock()
        inputs.return_to_title.side_effect = lambda: self.assertIn(
            "| Status: (Returning to Title)", warning.content.controls[0].value,
        )
        with (
            patch("src.skill_reroller.gui.InputManager", return_value=inputs),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            back.on_click(None)
        self.assertEqual(
            [name for name, *_ in inputs.mock_calls],
            ["focus_window", "return_to_title"],
        )
        inputs.focus_window.assert_called_once_with(required=True)
        self.assertTrue(back.disabled)
        self.assertFalse(run.disabled)
        self.assertEqual(run.text, "Capture Rerolls")
        self.assertFalse(warning.visible)

        run_once(alt_q=True)
        inputs.return_to_title.side_effect = ReturnToTitleError("Menu cursor was moved.")
        with (
            patch("src.skill_reroller.gui.InputManager", return_value=inputs),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            back.on_click(None)
        self.assertTrue(warning.visible)
        self.assertTrue(run.disabled)
        self.assertTrue(back.disabled)
        self.assertNotIn("Resume automatic capture", warning.content.controls[0].value)
        page.on_route_change(None)
        self.assertIs(page.views[0].controls[-1], warning)
        self.assertTrue(warning.visible)
        reset = next(c for c in walk(warning) if isinstance(c, ft.IconButton))
        resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
        self.assertTrue(resume.value)
        page.route = "/process"
        page.on_route_change(None)
        self.assertIs(page.views[0].controls[-1], warning)
        reset.on_click(None)
        self.assertFalse(warning.visible)
        self.assertFalse(run.disabled)
        self.assertEqual(run.text, "Capture Rerolls")
        self.assertTrue(back.disabled)
        self.assertEqual(resume.value, "")
        self.assertEqual(inputs.return_to_title.call_count, 2)

        page.route = "/reroll"
        page.on_route_change(None)
        with (
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            game.return_value.captures_saved = 1
            game.return_value.stop_requested = True
            game.return_value.run.side_effect = ReturnToTitleError("Menu cursor was moved.")
            run.on_click(None)
        self.assertTrue(warning.visible)
        self.assertTrue(run.disabled)
        self.assertTrue(back.disabled)

    def test_alt_q_shows_stop_pending_status_once(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        seen = []

        def fake_game(**kwargs):
            game = Mock(captures_saved=1, stop_requested=True)

            def run_game():
                kwargs["on_stop_requested"]()
                seen.append((run.text, run.disabled))

            game.run.side_effect = run_game
            return game

        with (
            patch("src.skill_reroller.gui.GameLogic", side_effect=fake_game),
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            run.on_click(None)
        self.assertEqual(seen, [("Stopping after current capture...", True)])
        messages = [
            call.args[0].content.value for call in page.open.call_args_list
            if isinstance(call.args[0], ft.SnackBar)
        ]
        self.assertIn(ui_text("status_020", **{"STOP_KEY.title()": STOP_KEY.title()}), messages)
        self.assertEqual(run.text, "resume capture")

        with (
            patch("src.skill_reroller.game_logic.OCRHandler"),
            patch("src.skill_reroller.game_logic.ScreenReader"),
            patch("src.skill_reroller.game_logic.InputManager"),
            patch("src.skill_reroller.game_logic.stop_key_pressed", return_value=True),
        ):
            notify = Mock()
            game = GameLogic(target_combination=[], on_stop_requested=notify)
            self.assertTrue(game._check_stop_key())
            self.assertTrue(game._check_stop_key())
        notify.assert_called_once_with()

    def add_pending_capture(self, profile, element="Fire"):
        folder = capture_folder(profile.output_dir(self.root), "Bow", element)
        folder.mkdir(parents=True, exist_ok=True)
        prefix = profile_capture_prefix(profile.folder, "Bow", element)
        (folder / f"{prefix}1.png").write_bytes(b"test screenshot")

    def test_main_menu_report_uses_profile_progress_review_and_blocks_navigation(self):
        self.add_pending_capture(self.profile)
        self.add_pending_capture(self.profile, "Ice")
        page = Mock(views=[], route="/")

        def navigate(route):
            page.route = route
            page.on_route_change(None)

        page.go.side_effect = navigate
        create_app(page)
        page.go("/process")
        controls = list(walk(page.views[0]))
        button = next(
            c for c in controls if isinstance(c, ft.ElevatedButton)
            and c.text == "Process selected PNG's"
        )
        checks = {c.label: c for c in controls if isinstance(c, ft.Checkbox)}
        self.assertEqual(set(checks), {"Bow / Fire (1 pending)", "Bow / Ice (1 pending)"})
        self.assertEqual(len([c for c in controls if isinstance(c, ft.Image)]), 4)
        for check in checks.values():
            check.value = False
            check.on_change(None)
        self.assertTrue(button.disabled)
        fire = checks["Bow / Fire (1 pending)"]
        fire.value = True
        fire.on_change(None)
        selector = next(c for c in controls if getattr(c, "label", None) == "Character Profile")
        bar = next(c for c in controls if isinstance(c, ft.ProgressBar))

        def report(root, *, review_uncertain, on_progress, selected_groups):
            self.assertEqual(root, self.profile.output_dir(self.root))
            self.assertEqual(selected_groups, {("Bow", "Fire")})
            self.assertTrue(callable(review_uncertain))
            self.assertTrue(button.disabled)
            self.assertTrue(selector.disabled)
            page.go("/reroll")
            self.assertEqual(page.route, "/process")
            on_progress(0.5, "Processing")
            self.assertEqual(bar.value, 0.5)
            on_progress(1.0, "Saved")
            return 10, 0

        with (
            patch("src.skill_reroller.gui.process_profile_captures", side_effect=report),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            button.on_click(None)
        self.assertFalse(button.disabled)
        self.assertFalse(selector.disabled)
        self.assertEqual(bar.value, 1.0)

        with (
            patch("src.skill_reroller.gui.process_profile_captures", side_effect=OSError("locked")),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
            self.assertLogs(level="ERROR"),
        ):
            button.on_click(None)
        self.assertEqual(bar.color, ft.Colors.RED)
        self.assertFalse(button.disabled)

    def test_workflow_help_and_field_descriptions_match_capture_modes(self):
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        guide = next(
            c.value for c in controls
            if isinstance(c, ft.Markdown) and "### How to use this tool" in c.value
        )
        for topic in (
            "#### 1. Prepare the game and profile",
            "#### 2. Capture automatically",
            "#### 3. Recover a missed screenshot",
            "#### 4. Process and review captures",
            "GP exactly",
            "**Alt+Q**",
            "**Index**",
            "a1b2c3_Bo_Fi_897.png",
        ):
            self.assertIn(topic, guide)
        self.assertNotIn("### Explain", guide)
        for label in (
            "Weapon type", "Element / status", "Character Profile",
            "Rerolls to capture", "Global Position (GP)", "Temporary Position (TP)",
            "Return to title without saving after completion",
        ):
            field = next(c for c in controls if getattr(c, "label", None) == label)
            self.assertTrue(field.tooltip, label)
        resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
        self.assertIn("Auto uses GP + 1", resume.helper_text)
        self.assertIn("Manual uses GP", resume.helper_text)

    def test_help_toggle_shows_instructions_above_main_controls(self):
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        help_button = next(
            c for c in controls if isinstance(c, ft.TextButton) and c.text == "Help"
        )
        guide = next(
            c for c in controls
            if isinstance(c, ft.Markdown) and "### How to use this tool" in c.value
        )
        panel = next(c for c in controls if isinstance(c, ft.Container) and c.content is guide)
        layout = next(c for c in controls if isinstance(c, ft.ListView) and panel in c.controls)
        self.assertIn(help_button, layout.controls[0].controls)
        self.assertIs(layout.controls[1], panel)
        self.assertIsInstance(layout.controls[2], ft.Card)
        self.assertEqual(sum(c is panel for c in controls), 1)
        self.assertFalse(panel.visible)
        page.update.reset_mock()
        help_button.on_click(None)
        self.assertTrue(panel.visible)
        self.assertEqual(help_button.icon, ft.Icons.HELP)
        self.assertEqual(help_button.tooltip, "Hide workflow instructions")
        page.update.assert_called_once()
        help_button.on_click(None)
        self.assertFalse(panel.visible)
        self.assertEqual(help_button.icon, ft.Icons.HELP_OUTLINE)
        self.assertEqual(help_button.tooltip, "Show workflow instructions")
        self.assertEqual(page.update.call_count, 2)

    def test_ocr_review_suggests_skills_but_requires_explicit_confirmation(self):
        self.add_pending_capture(self.profile)
        page = Mock()
        page.views = []
        page.route = "/process"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        button = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Process selected PNG's")
        image = self.root / "review.png"
        image.write_bytes(b"test screenshot")
        cases = [
            (["Blangonga'ss Spirit", "Lord'ss Fury"], ("Blangonga's Spirit", "Lord's Fury"), True,
             "OCR Likeness %:\n    Primary: 97.30% (Blangonga's Spirit)\n    Secondary: 95.65% (Lord's Fury)"),
            (["Blangonga's Spirit", "xyz"], ("Blangonga's Spirit", None), False, None),
            ([], (None, None), False, "OCR Likeness %:\n    Primary: N/A\n    Secondary: N/A"),
        ]
        for texts, expected, confirm, expected_scores in cases:
            with self.subTest(texts=texts):
                dialogs = []

                def open_dialog(dialog):
                    if not isinstance(dialog, ft.AlertDialog):
                        return
                    dialogs.append(dialog)
                    dropdowns = [c for c in walk(dialog.content) if isinstance(c, ft.Dropdown)]
                    self.assertEqual(tuple(c.value for c in dropdowns), expected)
                    content = dialog.content.content.controls
                    read_index = next(
                        i for i, c in enumerate(content)
                        if isinstance(c, ft.Text) and c.value.startswith("OCR read:")
                    )
                    score_text = content[read_index + 1]
                    self.assertTrue(score_text.value.startswith("OCR Likeness %:"))
                    self.assertEqual(len(score_text.value.splitlines()), 3)
                    self.assertTrue(all(
                        line.startswith("    ") for line in score_text.value.splitlines()[1:]
                    ))
                    if expected_scores is not None:
                        self.assertEqual(score_text.value, expected_scores)
                    else:
                        self.assertIn("Primary: 100.00% (Blangonga's Spirit)", score_text.value)
                        self.assertIn("Secondary:", score_text.value)
                    self.assertIn("75%", next(
                        c.value for c in walk(dialog.content)
                        if isinstance(c, ft.Text) and "preselected" in c.value
                    ))
                    if confirm:
                        dropdowns[1].value = "Imparted Wisdom"
                    dialog.actions[1 if confirm else 0].on_click(None)

                def process(*args, review_uncertain, **kwargs):
                    result = review_uncertain(image, texts)
                    self.assertEqual(
                        result, ("Blangonga's Spirit", "Imparted Wisdom") if confirm else None,
                    )
                    return (1, 0) if confirm else (0, 1)

                with (
                    patch.object(page, "open", side_effect=open_dialog),
                    patch("src.skill_reroller.gui.process_profile_captures", side_effect=process),
                    patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
                ):
                    button.on_click(None)
                self.assertEqual(len(dialogs), 1)
                self.assertFalse(list(self.root.rglob("OCR_Overides.json")))

    def test_resume_includes_final_capture_when_stopped_during_animation(self):
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        resume = next(c for c in controls if isinstance(c, ft.TextField) and c.label == "Temporary Position (TP)")
        next(c for c in controls if isinstance(c, ft.TextField) and c.label == "Global Position (GP)").value = "896"
        resume.value = "897"
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        return_title = next(c for c in controls if isinstance(c, ft.Checkbox) and c.label == "Return to title without saving after completion")
        return_title.value = True

        def stop_during_animation(game, duration, *, finish_on_stop=False):
            self.assertTrue(finish_on_stop)
            game.stop_requested = True
            return True

        with (
            patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
            patch("src.skill_reroller.game_logic.InputManager") as inputs,
            patch("src.skill_reroller.game_logic.ScreenReader") as reader,
            patch.object(GameLogic, "_sleep_with_check", autospec=True, side_effect=stop_during_animation),
            patch("src.skill_reroller.game_logic.stop_key_pressed", return_value=False),
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            ocr.return_value.has_unrevealed_skills.return_value = False
            ocr.return_value.extract_text.return_value = []
            reader.return_value.get_skill_area_image.return_value = np.zeros((90, 512, 3), dtype=np.uint8)
            run.on_click(None)
            captures = list(self.profile.output_dir(self.root).rglob("*.png"))
            self.assertEqual(len(captures), 1)
            self.assertTrue(captures[0].name.endswith("_897.png"))
            self.assertEqual(resume.value, "898")
            self.assertEqual(run.text, "Capture Rerolls")
            self.assertFalse(run.disabled)
            inputs.return_value.execute_reroll_sequence.assert_called_once()
            inputs.return_value.return_to_title.assert_not_called()

    def test_reroll_delay_is_validated_locked_while_running_and_used_for_wait(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        delay = next(c for c in controls if getattr(c, "label", None) == "Reroll delay (s)")
        mode = next(c for c in controls if isinstance(c, ft.Switch) and c.label == "Auto")
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        waits = []

        def sleep(game, duration, *, finish_on_stop=False):
            waits.append(duration)
            self.assertTrue(delay.disabled)
            mode.value = False
            mode.on_change(None)
            self.assertTrue(mode.value)
            game.stop_requested = True
            return True

        with (
            patch("src.skill_reroller.game_logic.OCRHandler") as ocr,
            patch("src.skill_reroller.game_logic.InputManager"),
            patch("src.skill_reroller.game_logic.ScreenReader") as reader,
            patch.object(GameLogic, "_sleep_with_check", autospec=True, side_effect=sleep),
            patch("src.skill_reroller.game_logic.stop_key_pressed", return_value=False),
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump") as dump,
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            ocr.return_value.has_unrevealed_skills.return_value = False
            reader.return_value.get_skill_area_image.return_value = np.zeros((90, 512, 3), dtype=np.uint8)
            for invalid in ("", "0.4", "31", "."):
                delay.value = invalid
                run.on_click(None)
            self.assertEqual(waits, [])
            dump.assert_not_called()
            delay.value = "2.5"
            run.on_click(None)
            self.assertEqual(waits, [2.5])
            self.assertFalse(delay.disabled)
            self.assertNotIn("delays", dump.call_args.args[0])
            self.assertEqual(ProfileStore(self.root).get(self.profile.id).reroll_delay, 2.5)

    def test_reroll_delay_loads_from_profile_and_settings_page_saves_to_it(self):
        ProfileStore(self.root).save_reroll_delay(self.profile.id, 3.5)
        page = Mock(views=[], route="/reroll")

        def navigate(route):
            page.route = route
            page.on_route_change(None)

        page.go.side_effect = navigate
        create_app(page)
        delay = next(c for c in walk(page.views[0]) if getattr(c, "label", None) == "Reroll delay (s)")
        self.assertEqual(delay.value, "3.5")
        page.go("/settings")
        run = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
            and c.text == "Run delay test"
        )
        with (
            patch("src.skill_reroller.environment_view.InputManager"),
            patch("src.skill_reroller.environment_view.ScreenReader"),
            patch("src.skill_reroller.environment_view.OCRHandler") as ocr,
            patch("src.skill_reroller.environment_view.stop_key_pressed", return_value=False),
            patch("src.skill_reroller.environment_view.time.sleep"),
            patch("src.skill_reroller.environment_view.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            ocr.return_value.has_unrevealed_skills.side_effect = [False, True]
            run.on_click(None)
        save = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
            and c.text == "Save 5 s to profile"
        )
        save.on_click(None)
        self.assertEqual(ProfileStore(self.root).get(self.profile.id).reroll_delay, 5.0)
        self.assertEqual(delay.value, "5")

    def test_create_and_select_profile_routes_processing_to_its_folder(self):
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        selector = next(c for c in controls if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
        selector.value = "__new_profile__"
        selector.on_change(None)
        dialog = page.open.call_args.args[0]
        name = next(c for c in walk(dialog.content) if isinstance(c, ft.TextField))
        name.value = "Alt"
        dialog.actions[1].on_click(None)
        store = ProfileStore(self.root)
        selected = store.get(store.selected_id)
        self.assertEqual(selected.name, "Alt")
        self.add_pending_capture(selected)
        selector = next(c for c in controls if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
        self.assertEqual(selector.value, selected.id)
        page.route = "/process"
        page.on_route_change(None)
        process = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
            and c.text == "Process selected PNG's"
        )
        with (
            patch("src.skill_reroller.gui.process_profile_captures", return_value=(1, 0)) as batch,
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            process.on_click(None)
            self.assertEqual(batch.call_args.args[0], selected.output_dir(self.root))
        master = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
            and c.text == "Compile profile data"
        )
        parquet_path = selected.output_dir(self.root) / f"{selected.folder}_gl.parquet"
        with (
            patch("src.skill_reroller.gui.generate_master_parquet", return_value=parquet_path) as export,
            patch("src.skill_reroller.gui.generate_profile_report") as csv_export,
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            master.on_click(None)
            export.assert_called_once_with(selected.output_dir(self.root))
            csv_export.assert_not_called()
        self.assertFalse(master.disabled)
        submit = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
            and c.text == "Prepare submission"
        )
        with (
            patch("src.skill_reroller.gui.generate_master_parquet", return_value=parquet_path),
            patch("src.skill_reroller.gui.MasterStore") as store,
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            submission = self.root / "master" / "submissions" / f"{selected.id}.parquet"
            store.return_value.submit.return_value = submission
            submit.on_click(None)
            store.assert_called_once_with(self.root / "master")
            store.return_value.submit.assert_called_once_with(selected.id, parquet_path)
            store.return_value.compile.assert_not_called()
        self.assertTrue(any(
            isinstance(c, ft.Text) and str(submission) in (c.value or "") for c in walk(page.views[0])
        ))
        page.route = "/reroll"
        page.on_route_change(None)
        selector.value = self.profile.id
        selector.on_change(None)
        self.assertEqual(ProfileStore(self.root).selected_id, self.profile.id)

    def test_link_profile_to_master_requires_confirmation(self):
        page = Mock(views=[], route="/process")
        create_app(page)
        page.on_route_change(None)
        button = next(c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton)
                      and c.text == "Link profile to master")
        master_path = self.root / "master_gl.parquet"
        update = Mock(status="linked", added=9, shift=3, path=master_path)
        update.alignment.columns = 5
        update.alignment.disagreements = 1
        with (
            patch("src.skill_reroller.gui.MASTER_LEDGER_PATH", master_path),
            patch("src.skill_reroller.gui.preview_master_update", return_value=update) as preview,
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            button.on_click(None)
        preview.assert_called_once_with(self.profile.output_dir(self.root), master_path)
        update.apply.assert_not_called()
        dialog = page.open.call_args.args[0]
        self.assertIn("move every existing master position forward by 3", dialog.content.value)
        next(action for action in dialog.actions if action.text == "Update master ledger").on_click(None)
        update.apply.assert_called_once_with()

    def test_compact_ribbon_steps_latch_pausing_and_keep_normal_message_stable(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)").value = "896"
        warning = page.views[0].controls[-1].content.controls[0]

        def fake_game(**kwargs):
            game = Mock(captures_saved=1, stop_requested=True)

            def capture():
                kwargs["on_capture_step"]("Acquiring")
                kwargs["on_reroll_started"]()
                message = warning.value.splitlines()[1:]
                self.assertEqual(warning.value.splitlines()[0], "TP: 896 (+0) | Status: (Capturing OCR)")
                self.assertNotIn("TP is unconfirmed", warning.value)
                kwargs["on_stop_requested"]()
                for step, label in (("Acquiring", "Capturing OCR"), ("Validating", "Validating")):
                    kwargs["on_capture_step"](step)
                    self.assertEqual(
                        warning.value.splitlines()[0], f"TP: 896 (+0) | Status: ({label} - Pausing)",
                    )
                    self.assertEqual(warning.value.splitlines()[1:], message)
                kwargs["on_capture_saved"](897)
                kwargs["on_capture_step"]("Acquiring")
                self.assertEqual(warning.value.splitlines()[0], "TP: 897 (+1) | Status: (Capturing OCR - Pausing)")
                self.assertEqual(warning.value.splitlines()[1:], message)

            game.run.side_effect = capture
            return game

        with (
            patch("src.skill_reroller.gui.GameLogic", side_effect=fake_game),
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            run.on_click(None)
        self.assertEqual(warning.value.splitlines()[0], "TP: 897 (+1) | Status: (Paused)")
        self.assertNotIn("- Pausing", warning.value)

    def test_capture_times_preserve_start_on_resume_and_end_after_successful_return(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        next(c for c in controls if getattr(c, "label", None) == "Rerolls to capture").value = "2"
        panel = page.views[0].controls[-1]
        warning = panel.content.controls[0]
        start = datetime(2026, 11, 21, 21, 54, 0)
        resume = datetime(2026, 11, 21, 22, 0, 0)
        end = datetime(2026, 11, 21, 22, 1, 0)
        new_start = datetime(2026, 11, 21, 22, 5, 0)
        new_end = datetime(2026, 11, 21, 22, 6, 0)
        run_count = 0

        with (
            patch("src.skill_reroller.gui.datetime") as clock,
            patch("src.skill_reroller.gui.GameLogic") as game_factory,
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            clock.now.return_value = start

            def fake_game(**kwargs):
                nonlocal run_count
                run_count += 1
                game = Mock(captures_saved=1, stop_requested=run_count == 1)

                def capture():
                    expected_start = start if run_count < 3 else new_start
                    self.assertIn(f"Start time: {expected_start:%Y-%m-%d %H:%M:%S}", warning.value)
                    self.assertNotIn("End time:", warning.value)
                    kwargs["on_reroll_started"]()
                    kwargs["on_capture_saved"](kwargs["capture_start_index"])
                    if game.stop_requested:
                        kwargs["on_stop_requested"]()
                        clock.now.return_value = resume
                    else:
                        kwargs["on_capture_step"]("Returning")
                        self.assertIn("| Status: (Returning to Title)", warning.value)
                        clock.now.return_value = end if run_count == 2 else new_end

                game.run.side_effect = capture
                return game

            game_factory.side_effect = fake_game
            run.on_click(None)
            self.assertIn("Start time: 2026-11-21 21:54:00", warning.value)
            self.assertNotIn("End time:", warning.value)
            run.on_click(None)
            self.assertTrue(panel.visible)
            self.assertIn("Start time: 2026-11-21 21:54:00", warning.value)
            self.assertIn("End time: 2026-11-21 22:01:00", warning.value)
            self.assertIn("Capture completed and returned to title without saving.", warning.value)
            self.assertNotIn("Return to title without saving and reload", warning.value)
            self.assertEqual(warning.value.splitlines()[0], "TP: 0 (+0) | Status: (Completed)")
            page.route = "/"
            page.on_route_change(None)
            self.assertIs(page.views[0].controls[-1], panel)
            self.assertTrue(panel.visible)
            page.route = "/reroll"
            page.on_route_change(None)
            clock.now.return_value = new_start
            run.on_click(None)
            self.assertIn("Start time: 2026-11-21 22:05:00", warning.value)
            self.assertIn("End time: 2026-11-21 22:06:00", warning.value)
            next(c for c in walk(panel) if isinstance(c, ft.IconButton)).on_click(None)
            self.assertFalse(panel.visible)
            self.assertNotIn("Start time:", warning.value)
            self.assertNotIn("End time:", warning.value)

    def test_capture_end_time_requires_successful_automatic_return(self):
        for outcome in ("return_disabled", "return_failed", "capture_failed"):
            with self.subTest(outcome=outcome):
                page = Mock(views=[], route="/reroll")
                create_app(page)
                page.on_route_change(None)
                controls = list(walk(page.views[0]))
                run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
                next(c for c in controls if isinstance(c, ft.Checkbox)
                     and c.label == "Return to title without saving after completion").value = (
                         outcome != "return_disabled"
                     )
                with (
                    patch("src.skill_reroller.gui.GameLogic") as game,
                    patch("src.skill_reroller.gui.setup_logging"),
                    patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
                    patch("src.skill_reroller.gui.toml.dump"),
                    patch("builtins.open", mock_open()),
                    patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
                ):
                    game.return_value.captures_saved = 0 if outcome == "capture_failed" else 1
                    game.return_value.stop_requested = outcome != "return_disabled"
                    if outcome == "return_failed":
                        game.return_value.run.side_effect = ReturnToTitleError("Menu mismatch")
                    elif outcome == "capture_failed":
                        game.return_value.run.side_effect = RuntimeError("Capture failed")
                    run.on_click(None)
                warning = page.views[0].controls[-1].content.controls[0]
                self.assertIn("Start time:", warning.value)
                self.assertNotIn("End time:", warning.value)
                self.assertNotIn("Capture completed and returned to title", warning.value)

    def test_ribbon_tracks_900_verified_captures_across_pauses(self):
        page = Mock(views=[], route="/reroll")
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
        next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)").value = "896"
        next(c for c in controls if getattr(c, "label", None) == "Rerolls to capture").value = "900"
        next(c for c in controls if isinstance(c, ft.Checkbox)
             and c.label == "Return to title without saving after completion").value = False
        warning = page.views[0].controls[-1].content.controls[0]
        batches = iter((100, 0, 250, 550))
        verified_index = 896

        def fake_game(**kwargs):
            count = next(batches)
            game = Mock(captures_saved=0, stop_requested=count != 550)

            def capture():
                nonlocal verified_index
                for offset in range(count):
                    kwargs["on_reroll_started"]()
                    self.assertNotIn(f"TP: {verified_index + 1} (", warning.value)
                    kwargs["on_capture_saved"](kwargs["capture_start_index"] + offset)
                    game.captures_saved += 1
                    verified_index = kwargs["capture_start_index"] + offset
                    self.assertIn(f"TP: {verified_index} (+{verified_index - 896})", warning.value)
                if game.stop_requested:
                    kwargs["on_stop_requested"]()

            game.run.side_effect = capture
            return game

        with (
            patch("src.skill_reroller.gui.GameLogic", side_effect=fake_game),
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            for expected in (996, 996, 1246, 1796):
                run.on_click(None)
                self.assertIn(f"TP: {expected} (+{expected - 896})", warning.value)
                self.assertEqual(resume.value, str(expected + 1))
        self.assertEqual(ProfileStore(self.root).get(self.profile.id).current_confirmed_count, 896)

    def test_unverified_capture_requires_confirmation_before_retrying_same_index(self):
        for saved_before_error in (0, 2):
            with self.subTest(saved_before_error=saved_before_error):
                self.error_screenshot.reset_mock()
                page = Mock(views=[], route="/reroll")
                create_app(page)
                page.on_route_change(None)
                controls = list(walk(page.views[0]))
                run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
                resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
                manual = next(c for c in controls if isinstance(c, ft.ElevatedButton) and c.text == "Manual Capture")
                next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)").value = "896"
                warning = page.views[0].controls[-1]
                attempts = []
                failed_index = 897 + saved_before_error

                def fake_game(**kwargs):
                    attempts.append(kwargs["capture_start_index"])
                    game = Mock(captures_saved=0, stop_requested=True)

                    def capture():
                        if len(attempts) == 1:
                            for offset in range(saved_before_error):
                                kwargs["on_reroll_started"]()
                                kwargs["on_capture_saved"](kwargs["capture_start_index"] + offset)
                                game.captures_saved += 1
                            kwargs["on_reroll_started"]()
                            raise RuntimeError("Question-mark skill placeholder")
                        kwargs["on_reroll_started"]()
                        kwargs["on_capture_saved"](kwargs["capture_start_index"])
                        game.captures_saved = 1
                        kwargs["on_stop_requested"]()

                    game.run.side_effect = capture
                    return game

                with (
                    patch("src.skill_reroller.gui.GameLogic", side_effect=fake_game),
                    patch("src.skill_reroller.gui.setup_logging"),
                    patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
                    patch("src.skill_reroller.gui.toml.dump"),
                    patch("builtins.open", mock_open()),
                    patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
                ):
                    with self.assertLogs(level="CRITICAL"):
                        run.on_click(None)
                    self.assertTrue(warning.visible)
                    self.assertIn("TP is unconfirmed", warning.content.controls[0].value)
                    self.assertEqual(
                        warning.content.controls[0].value.splitlines()[0],
                        f"TP: {failed_index - 1} (+{saved_before_error}) | Status: (Errored)",
                    )
                    self.assertFalse(run.disabled)
                    self.assertTrue(manual.disabled)
                    self.assertEqual(run.text, "resume capture")
                    self.assertEqual(resume.value, str(failed_index))
                    self.error_screenshot.assert_called_once_with("capture")
                    resume.value = str(failed_index + 1)
                    run.on_click(None)
                    self.assertEqual(attempts, [897])
                    self.assertIn(
                        f"must resume at index {failed_index}", page.open.call_args.args[0].content.value,
                    )
                    resume.value = str(failed_index)
                    run.on_click(None)
                    dialog = page.open.call_args.args[0]
                    self.assertEqual(dialog.title.value, "Confirm capture recovery")
                    self.assertIn(f"index {failed_index}", dialog.content.value)
                    self.assertEqual(attempts, [897])
                    dialog.actions[0].on_click(None)
                    self.assertIn("TP is unconfirmed", warning.content.controls[0].value)
                    self.assertEqual(attempts, [897])
                    run.on_click(None)
                    page.open.call_args.args[0].actions[-1].on_click(None)
                    self.assertEqual(attempts, [897, failed_index])
                    self.assertEqual(resume.value, str(failed_index + 1))
                    self.assertNotIn("TP is unconfirmed", warning.content.controls[0].value)
                    self.assertIn(f"TP: {failed_index} (+{saved_before_error + 1})", warning.content.controls[0].value)
                    self.assertFalse(manual.disabled)
                    self.assertEqual(ProfileStore(self.root).get(self.profile.id).current_confirmed_count, 896)

    def test_capture_resume_uses_next_saved_index_after_stop(self):
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))

        def field(label):
            return next(c for c in controls if isinstance(c, ft.TextField) and c.label == label)

        return_title = next(c for c in controls if isinstance(c, ft.Checkbox) and c.label == "Return to title without saving after completion")
        return_title.value = True
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        resume = field("Temporary Position (TP)")
        field("Global Position (GP)").value = "896"
        field("Rerolls to capture").value = "900"
        self.assertTrue(resume.visible)
        with (
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            game.return_value.stop_requested = True
            game.return_value.captures_saved = 3
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 897)
            self.assertEqual(game.call_args.kwargs["max_attempts"], 900)
            saved = ProfileStore(self.root).get(self.profile.id)
            self.assertEqual(saved.max_attempts, 900)
            self.assertEqual(saved.current_confirmed_count, 896)
            self.assertEqual(saved.weapon, game.call_args.kwargs["weapon_name"])
            self.assertEqual(saved.element, game.call_args.kwargs["weapon_element"])
            self.assertEqual(game.call_args.kwargs["output_dir"], self.profile.output_dir(self.root))
            self.assertIsNone(game.call_args.kwargs["character_name"])
            self.assertEqual(game.call_args.kwargs["profile_suffix"], self.profile.folder)
            self.assertEqual(resume.value, "900")
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 900)
            self.assertEqual(game.call_args.kwargs["max_attempts"], 897)
            self.assertEqual(ProfileStore(self.root).get(self.profile.id).max_attempts, 900)
            self.assertEqual(resume.value, "903")
            resume.value = "1000"
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 1000)
            self.assertEqual(game.call_args.kwargs["max_attempts"], 797)
            game.return_value.stop_requested = False
            return_title.value = False
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["capture_start_index"], 1003)
            self.assertEqual(resume.value, "1006")
            return_title.value = True
            run.on_click(None)
            self.assertEqual(resume.value, "1006")
            return_title.value = False
            game.return_value.captures_saved = 0
            run.on_click(None)
            self.assertEqual(resume.value, "1006")
            resume.value = "1796"
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["max_attempts"], 1)
            game.reset_mock()
            resume.value = "1797"
            run.on_click(None)
            game.assert_not_called()
            resume.value = "1797"
            field("Rerolls to capture").value = "0"
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["max_attempts"], 0)
            field("Rerolls to capture").value = "900"
            resume.value = "0"
            game.reset_mock()
            run.on_click(None)
            game.assert_not_called()
            selector = next(c for c in controls if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
            selector.on_change(None)
            self.assertEqual(resume.value, "")
            self.assertFalse(resume.disabled)

    def test_profile_counts_restore_on_startup_creation_and_switch(self):
        store = ProfileStore(self.root)
        store.save_capture_settings(self.profile.id, CaptureSettings(25, 896, "Bow", "Ice", False))
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        attempts = next(c for c in controls if getattr(c, "label", None) == "Rerolls to capture")
        resolved = next(c for c in controls if getattr(c, "label", None) == "Global Position (GP)")
        weapon = next(c for c in controls if getattr(c, "label", None) == "Weapon type")
        element = next(c for c in controls if getattr(c, "label", None) == "Element / status")
        return_title = next(c for c in controls if getattr(c, "label", None) == "Return to title without saving after completion")
        resume = next(c for c in controls if getattr(c, "label", None) == "Temporary Position (TP)")
        column = next(c for c in controls if isinstance(c, ft.Column) and resume in c.controls)
        self.assertIs(column.controls[column.controls.index(resume) + 1], return_title)
        self.assertFalse(return_title.value)
        self.assertEqual((attempts.value, resolved.value), ("25", "896"))
        self.assertEqual((weapon.value, element.value), ("Bow", "Ice"))
        selector = next(c for c in controls if getattr(c, "label", None) == "Character Profile")
        selector.value = "__new_profile__"
        selector.on_change(None)
        dialog = page.open.call_args.args[0]
        next(c for c in walk(dialog.content) if isinstance(c, ft.TextField)).value = "Alt"
        dialog.actions[1].on_click(None)
        self.assertEqual((attempts.value, resolved.value), ("10", "0"))
        self.assertTrue(return_title.value)
        self.assertEqual((weapon.value, element.value), (CaptureSettings().weapon, CaptureSettings().element))
        attempts.value, resolved.value = "99", "99"
        weapon.value, element.value = "Hammer", "Water"
        selector = next(c for c in controls if getattr(c, "label", None) == "Character Profile")
        selector.value = self.profile.id
        selector.on_change(None)
        self.assertEqual((attempts.value, resolved.value), ("25", "896"))
        self.assertEqual((weapon.value, element.value), ("Bow", "Ice"))
        self.assertFalse(return_title.value)

    def test_explicit_empty_targets_do_not_fall_back_to_saved_targets(self):
        with (
            patch("src.skill_reroller.game_logic.OCRHandler"),
            patch("src.skill_reroller.game_logic.ScreenReader"),
            patch("src.skill_reroller.game_logic.InputManager"),
        ):
            game = GameLogic(target_combination=[])
        self.assertEqual(game.target_combinations, [])

    def test_reroll_has_no_live_targets_and_always_uses_capture_only(self):
        page = Mock()
        page.views = []
        page.route = "/reroll"
        create_app(page)
        page.on_route_change(None)
        controls = list(walk(page.views[0]))
        run = next(c for c in controls if isinstance(c, ft.Button) and c.text == "Capture Rerolls")
        for label in ("Capture only (process later)", "Find specific weapons", "Stop on match"):
            self.assertFalse(any(getattr(c, "label", None) == label for c in controls))
        for title in ("Run Options", "Target skill combinations"):
            self.assertFalse(any(isinstance(c, ft.Text) and c.value == title for c in controls))
        self.assertEqual(run.text, "Capture Rerolls")
        character = next(c for c in controls if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
        self.assertEqual(character.value, self.profile.id)
        return_title = next(c for c in controls if isinstance(c, ft.Checkbox) and c.label == "Return to title without saving after completion")
        return_title.value = True
        with (
            patch("src.skill_reroller.gui.GameLogic") as game,
            patch("src.skill_reroller.gui.setup_logging"),
            patch("src.skill_reroller.gui.toml.load", return_value={"reroll": {}, "output": {}}),
            patch("src.skill_reroller.gui.toml.dump"),
            patch("builtins.open", mock_open()),
            patch("src.skill_reroller.gui.threading.Thread", side_effect=lambda target, daemon: Mock(start=target)),
        ):
            game.return_value.captures_saved = 0
            game.return_value.stop_requested = False
            run.on_click(None)
            self.assertEqual(game.call_args.kwargs["target_combination"], [])
            self.assertFalse(game.call_args.kwargs["stop_on_match"])
            self.assertIsNotNone(game.call_args.kwargs["capture_start_index"])
            self.assertTrue(game.call_args.kwargs["return_to_title"])
            self.assertTrue(ProfileStore(self.root).get(self.profile.id).return_to_title)
            return_title.value = False
            run.on_click(None)
            self.assertFalse(game.call_args.kwargs["return_to_title"])
            self.assertFalse(ProfileStore(self.root).get(self.profile.id).return_to_title)
            self.assertEqual(game.call_args.kwargs["target_combination"], [])
            self.assertFalse(game.call_args.kwargs["stop_on_match"])


if __name__ == "__main__":
    unittest.main()
