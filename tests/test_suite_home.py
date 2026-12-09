import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import flet as ft

from src.skill_reroller.gui import create_app
from src.skill_reroller.profiles import ProfileStore
from src.skill_reroller.ui_strings import ui_text


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


class SuiteHomeTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.profile = ProfileStore(self.root).create("Rathalos Hunter")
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
        return list(walk(self.page.views[0]))

    def test_window_can_resize_and_maximize_without_upper_size_limits(self):
        self.assertIsNone(self.page.window.max_width)
        self.assertIsNone(self.page.window.max_height)
        self.assertTrue(self.page.window.resizable)
        self.assertTrue(self.page.window.maximizable)

    def test_shared_profile_toolbar_is_mounted_once_immediately_after_appbar_on_all_routes(self):
        for route in (
            "/", "/reroll", "/search", "/process", "/position",
            "/settings", "/visualize", "/armory",
        ):
            with self.subTest(route=route):
                self.page.go(route)
                view = self.page.views[-1]
                appbar_index = next(
                    i for i, control in enumerate(view.controls)
                    if isinstance(control, ft.AppBar)
                )
                shared = view.controls[appbar_index + 1]
                self.assertIs(shared.content, next(
                    c for c in walk(view)
                    if isinstance(c, ft.Dropdown) and c.label == "Character Profile"
                ))
                self.assertEqual(
                    sum(
                        isinstance(control, ft.Dropdown)
                        and control.label == "Character Profile"
                        for control in walk(view)
                    ),
                    1,
                )

    def text_content(self):
        return "\n".join(
            control.value for control in self.controls()
            if isinstance(control, ft.Text) and isinstance(control.value, str)
        )

    def test_profile_icon_is_green_when_selected_and_has_profile_context(self):
        icon = next(
            c for c in self.page.views[0].controls[0].actions
            if isinstance(c, ft.IconButton) and c.icon == ft.Icons.ACCOUNT_CIRCLE
        )
        self.assertEqual(icon.color, ft.Colors.GREEN)
        self.assertIn(self.profile.name, icon.tooltip)
        self.assertIn(self.profile.folder, icon.tooltip)

        selector = next(c for c in self.controls() if isinstance(c, ft.Dropdown))
        selector.value = None
        selector.on_change(None)
        self.assertEqual(icon.color, ft.Colors.RED)
        self.assertEqual(icon.tooltip, "No Character Profile selected")

    def test_new_profile_entry_is_last_grey_action_and_cancel_preserves_profile(self):
        selector = next(c for c in self.controls() if isinstance(c, ft.Dropdown))
        action = selector.options[-1]
        self.assertEqual(action.key, "__new_profile__")
        self.assertEqual(action.text, "New Profile")
        self.assertEqual(action.content.value, "New Profile")
        self.assertEqual(action.content.color, ft.Colors.GREY_500)
        self.assertFalse(action.disabled)
        selector.value = action.key
        selector.on_change(None)
        dialog = self.page.open.call_args.args[0]
        self.assertIsInstance(dialog, ft.AlertDialog)
        self.assertEqual(selector.value, self.profile.id)
        dialog.actions[0].on_click(None)
        self.assertEqual(selector.value, self.profile.id)
        self.assertEqual(ProfileStore(self.root).selected_id, self.profile.id)

    def test_new_profile_action_reports_profile_restore_failure(self):
        selector = next(c for c in self.controls() if isinstance(c, ft.Dropdown))
        selector.value = "__new_profile__"
        with patch("src.skill_reroller.gui.ProfileStore", side_effect=OSError("unreadable profiles")):
            selector.on_change(None)
        notification = self.page.open.call_args.args[0]
        self.assertIsInstance(notification, ft.SnackBar)
        self.assertIn("Could not restore the selected profile: unreadable profiles", notification.content.value)
        self.assertEqual(ProfileStore(self.root).selected_id, self.profile.id)

    def test_open_new_profile_dialog_cannot_create_while_work_is_busy(self):
        lock = Mock()
        lock.locked.return_value = False
        page = Mock(views=[], route="/")
        page.go.side_effect = lambda route: (
            setattr(page, "route", route), page.on_route_change(None),
        )
        with patch("src.skill_reroller.gui.threading.Lock", return_value=lock):
            create_app(page)
        selector = next(c for c in walk(page.views[0]) if isinstance(c, ft.Dropdown))
        selector.value = "__new_profile__"
        selector.on_change(None)
        dialog = page.open.call_args.args[0]
        name = next(c for c in walk(dialog) if isinstance(c, ft.TextField))
        name.value = "Busy Hunter"
        lock.locked.return_value = True
        dialog.actions[1].on_click(None)
        self.assertTrue(any(
            isinstance(c, ft.Text) and "before creating a profile" in (c.value or "")
            for c in walk(dialog)
        ))
        self.assertEqual(len(ProfileStore(self.root).profiles), 1)
        self.assertEqual(ProfileStore(self.root).selected_id, self.profile.id)

    def button(self, label):
        return next(
            control for control in self.controls()
            if isinstance(control, (ft.ElevatedButton, ft.OutlinedButton))
            and control.text == label
        )

    def test_home_shows_enabled_visualizer_and_marks_planner_disabled(self):
        controls = self.controls()
        texts = self.text_content()
        for title in (
            "OCR Auto Capture", "Find My Position", "Search My Table",
            "Plan My Upgrades", "Weapon Table Visualizer",
        ):
            self.assertTrue(self.button(title).tooltip)
        self.assertFalse(self.button("Weapon Table Visualizer").disabled)
        future_actions = [
            control for control in controls
            if isinstance(control, ft.ElevatedButton) and control.disabled
        ]
        self.assertEqual(len(future_actions), 1)
        self.assertTrue(all(control.disabled for control in future_actions))
        self.assertIn(ui_text("text_142"), texts)
        self.assertNotIn("Welcome,", texts)
        self.assertNotIn("Build your table. Find your next upgrade.", texts)
        self.assertIn("Hunter Profile", texts)
        self.assertIn("Current Profile:", texts)
        self.assertNotIn("Selected hunter:", texts)
        selector = next(c for c in controls if isinstance(c, ft.Dropdown))
        self.assertEqual(selector.label, "Character Profile")
        self.assertEqual(selector.value, self.profile.id)
        self.assertIn(
            f"{self.profile.name} ({self.profile.folder})",
            [option.text for option in selector.options],
        )
        current_row = next(
            c for c in controls if isinstance(c, ft.Row)
            and any(isinstance(child, ft.Text) and child.value == "Current Profile:" for child in c.controls)
        )
        self.assertNotIn("Use Find My Position to recover your starting GP.", texts)
        self.assertIn("Only selecting a finder result updates GP, your saved position.", texts)

    def test_existing_launch_search_and_report_actions_remain_mounted_once(self):
        controls = self.controls()
        for label in (
            "OCR Auto Capture",
            "Search My Table",
            "Process Profile Captures",
        ):
            self.assertEqual(
                sum(
                    isinstance(control, ft.ElevatedButton) and control.text == label
                    for control in controls
                ),
                1,
            )
        self.assertEqual(
            sum(getattr(control, "label", None) == "Output folder" for control in controls),
            0,
        )
        self.assertEqual(
            sum(isinstance(control, ft.Dropdown) for control in controls),
            1,
        )
        self.assertEqual(
            self.button("OCR Auto Capture").tooltip,
            "Automatically Re-Roll weapons, Capture OCR and save confirmed results to your profile's upgrade tree.",
        )
        self.button("OCR Auto Capture").on_click(None)
        self.assertEqual(self.page.route, "/reroll")
        self.assertTrue(any(
            isinstance(c, ft.Dropdown) and c.label == "Character Profile" for c in self.controls()
        ))
        self.page.go("/")
        self.button("Search My Table").on_click(None)
        self.assertEqual(self.page.route, "/search")
        self.page.go("/")
        self.button("Process Profile Captures").on_click(None)
        self.assertEqual(self.page.route, "/process")
        self.button("Process selected PNG's")
        self.button("Generate report")

    def test_toolkit_preserves_paired_tools_and_adds_armory(self):
        controls = self.controls()
        build = self.button("OCR Auto Capture")
        row = next(c for c in controls if isinstance(c, ft.Row) and build in c.controls)
        grid = next(c for c in controls if isinstance(c, ft.Column) and row in c.controls)
        self.assertEqual([len(row.controls) for row in grid.controls], [2, 2, 2, 1])
        self.assertEqual(grid.controls[-1].controls, [self.button("Armory")])
        self.assertIn("TOOLKIT", self.text_content())
        self.assertNotIn("YOUR TOOLKIT", self.text_content())
        self.assertFalse(any(isinstance(c, ft.Text) and c.value in ("01", "02", "03", "04") for c in controls))

    def test_visualizer_route_shows_shared_profile_controls_and_reloads_profile(self):
        other = ProfileStore(self.root).create("Second Hunter")
        ProfileStore(self.root).save_resolved_count(self.profile.id, 896)
        ProfileStore(self.root).save_resolved_count(other.id, 20)
        self.button("Weapon Table Visualizer").on_click(None)
        self.assertEqual(self.page.route, "/visualize")
        controls = self.controls()
        self.assertEqual(self.page.views[0].controls[0].title.value, "Weapon Table Visualizer")
        self.assertFalse(any(
            isinstance(c, ft.TextField) and c.label == "Output folder"
            for c in controls
        ))
        selector = next(c for c in controls if isinstance(c, ft.Dropdown))
        self.assertEqual(selector.label, "Character Profile")
        saved = next(
            c for c in controls if isinstance(c, ft.Text)
            and c.value == "GP: 896"
        )
        selector.value = other.id
        selector.on_change(None)
        self.assertEqual(saved.value, "GP: 20")
        self.page.on_view_pop(None)
        self.assertEqual(self.page.route, "/")

    def test_environment_cog_opens_settings_and_returns_home(self):
        cog = next(
            c for c in self.page.views[0].controls[0].actions
            if isinstance(c, ft.IconButton) and c.tooltip == "Environment settings"
        )
        cog.on_click(None)
        self.assertEqual(self.page.route, "/settings")
        self.assertEqual(
            sum(getattr(c, "label", None) == "Output folder" for c in self.controls()), 1,
        )
        self.button("Save output folder")
        self.button("Select custom region")
        self.button("Test OCR readability")
        self.button("Save settings")
        self.page.on_view_pop(None)
        self.assertEqual(self.page.route, "/")

    def test_saved_resolved_count_follows_profile_and_refreshes_when_returning_home(self):
        store = ProfileStore(self.root)
        store.save_resolved_count(self.profile.id, 896)
        other = store.create("Second")
        store.save_resolved_count(other.id, 20)
        self.page.go("/")
        selector = next(c for c in self.controls() if isinstance(c, ft.Dropdown))
        selector.value = self.profile.id
        selector.on_change(None)
        count = next(
            c for c in self.controls()
            if isinstance(c, ft.Text) and c.value == "GP: 896"
        )
        self.assertTrue(count.visible)
        selector.value = other.id
        selector.on_change(None)
        self.assertEqual(count.value, "GP: 20")
        self.page.go("/reroll")
        ProfileStore(self.root).save_resolved_count(other.id, 25)
        self.page.go("/")
        self.assertEqual(count.value, "GP: 25")

    def test_welcome_and_profile_context_follow_select_create_and_output_change(self):
        profiles = ProfileStore(self.root)
        other = profiles.create("Another Hunter")
        selector = next(
            control for control in self.controls()
            if isinstance(control, ft.Dropdown)
        )
        selector.value = self.profile.id
        selector.on_change(None)
        self.assertEqual(selector.value, self.profile.id)
        selector.value = other.id
        selector.on_change(None)
        self.assertEqual(selector.value, other.id)

        selector.value = "__new_profile__"
        selector.on_change(None)
        dialog = self.page.open.call_args.args[0]
        name_field = next(
            control for control in walk(dialog)
            if isinstance(control, ft.TextField) and control.label == "Profile name"
        )
        name_field.value = "Fresh Hunter"
        create_button = next(
            control for control in dialog.actions
            if isinstance(control, ft.ElevatedButton) and control.text == "Create profile"
        )
        create_button.on_click(None)
        self.assertEqual(ProfileStore(self.root).get(selector.value).name, "Fresh Hunter")

        new_root = self.root / "other-output"
        new_profile = ProfileStore(new_root).create("Path Hunter")
        self.page.go("/settings")
        output_path = next(
            control for control in self.controls()
            if isinstance(control, ft.TextField) and control.label == "Output folder"
        )
        output_path.value = str(new_root)
        self.assertNotEqual(selector.value, new_profile.id)
        config = self.root / "test-config.toml"
        config.write_text('[output]\ndir = "old"\n', encoding="utf-8")
        with patch("src.skill_reroller.gui.CONFIG_FILE", config):
            self.button("Save output folder").on_click(None)
        self.assertIn("other-output", config.read_text(encoding="utf-8"))
        self.assertEqual(selector.value, new_profile.id)
        self.assertIn(f"Path Hunter ({new_profile.folder})", [option.text for option in selector.options])
        for route in ("/", "/reroll", "/search", "/process", "/position", "/visualize", "/armory"):
            with self.subTest(route=route):
                self.page.go(route)
                self.assertFalse(any(getattr(c, "label", None) == "Output folder" for c in self.controls()))
                profile_field = next(
                    c for c in self.controls()
                    if isinstance(c, ft.Dropdown) and any(option.key == new_profile.id for option in c.options)
                )
                self.assertEqual(profile_field.value, new_profile.id)

    def test_home_handles_missing_profile_without_claiming_a_position(self):
        with TemporaryDirectory() as temporary, patch(
            "src.skill_reroller.gui.OUTPUT_DIR", temporary,
        ):
            page = Mock(views=[], route="/")
            page.go.side_effect = lambda route: (
                setattr(page, "route", route),
                page.on_route_change(None),
            )
            create_app(page)
        texts = "\n".join(
            control.value for control in walk(page.views[0])
            if isinstance(control, ft.Text) and isinstance(control.value, str)
        )
        self.assertNotIn("Welcome,", texts)
        self.assertIn("Current Profile:", texts)
        selector = next(
            c for c in walk(page.views[0]) if isinstance(c, ft.Dropdown)
        )
        self.assertIsNone(selector.value)
        self.assertNotIn("Use Find My Position to recover your starting GP.", texts)
        self.assertNotIn("Selected hunter:", texts)


if __name__ == "__main__":
    unittest.main()
