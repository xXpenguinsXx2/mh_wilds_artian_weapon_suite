import json
import shutil
from unittest.mock import Mock

import flet as ft
import pytest

from devtools import gui_text_editor as editor
from src.skill_reroller import ui_strings
from src.skill_reroller.gui import create_app
from src.skill_reroller.profiles import ProfileStore


@pytest.fixture
def tracked_dictionaries(tmp_path, monkeypatch):
    directory = tmp_path / "gui"
    shutil.copytree(ui_strings.UI_STRINGS_DIR, directory)
    monkeypatch.setattr(ui_strings, "UI_STRINGS_DIR", directory)
    monkeypatch.setattr(ui_strings, "_track_text", True)
    ui_strings._load_category.cache_clear()
    yield directory
    ui_strings._load_category.cache_clear()


def test_save_updates_visible_control_and_preserves_input(tracked_dictionaries):
    label = ft.Text(ui_strings.ui_text("text_004", slot=2, value="Attack"))
    other_page = ft.Text(ui_strings.ui_text("text_004", slot=3, value="Affinity"))
    field = ft.TextField(value="unsaved input")
    page = Mock(views=[ft.View("/", [label, field])], overlay=[], route="/")
    original = ui_strings._load_category("text")["text_004"]
    editor.save_text("text_004", original, "Slot {slot}: {value}")
    editor._update_page(page, "text_004", [other_page])
    assert label.value == "Slot 2: Attack"
    assert other_page.value == "Slot 3: Affinity"
    assert field.value == "unsaved input"
    assert json.loads((tracked_dictionaries / "text.json").read_text(encoding="utf-8"))["text"]["text_004"]["text"] == "Slot {slot}: {value}"


def test_rejects_placeholder_changes_and_external_edits(tracked_dictionaries):
    original = ui_strings._load_category("text")["text_004"]
    with pytest.raises(ValueError, match="placeholders"):
        editor.save_text("text_004", original, "Slot {slot}: {missing}")
    editor.save_text("text_004", original, "Slot {slot}: {value}")
    with pytest.raises(ValueError, match="changed on disk"):
        editor.save_text("text_004", original, "Other {slot}: {value}")


def test_page_entries_and_developer_button(tracked_dictionaries, tmp_path, monkeypatch):
    ProfileStore(tmp_path).create("Test")
    monkeypatch.setattr("src.skill_reroller.gui.OUTPUT_DIR", str(tmp_path))
    page = Mock(views=[], overlay=[], route="/")
    page.go.side_effect = lambda route: (setattr(page, "route", route), page.on_route_change(None))
    developer = Mock()
    create_app(page, developer=developer)
    _, entries = editor._snapshot(page)
    assert any(key == "text_164" and visible for key, _, _, visible in entries)
    assert any(key == "button_015" and not visible for key, _, _, visible in entries)
    assert all(text not in ("Great Sword", "Fire", "Critical Boost") for _, text, _, _ in entries)
    appbar = page.views[0].controls[0]
    next(action for action in appbar.actions if action.icon == ft.Icons.CODE).on_click(None)
    developer.open.assert_called_once_with(page)


def test_hidden_tab_contents_and_tooltips_are_not_initially_visible(tracked_dictionaries):
    tabs = ft.Tabs(selected_index=0, tabs=[
        ft.Tab(text="First", content=ft.Text(ui_strings.ui_text("text_164"))),
        ft.Tab(text="Second", content=ft.Text(ui_strings.ui_text("text_165"))),
    ])
    button = ft.IconButton(icon=ft.Icons.CODE, tooltip=ui_strings.ui_text("tooltip_049"))
    page = Mock(views=[ft.View("/", [tabs, button])], overlay=[], route="/")
    visible, hidden = editor._entries(page)
    assert "text_164" in visible
    assert "text_165" not in visible and "text_165" in hidden
    assert "tooltip_049" not in visible and "tooltip_049" in hidden


def test_composed_text_keeps_both_references_and_refreshes(tracked_dictionaries):
    text = ft.Text(
        ui_strings.ui_text("text_155", next_upgrade=1) + ui_strings.ui_text("text_156")
    )
    page = Mock(views=[ft.View("/", [text])], overlay=[], route="/visualize")
    visible, _ = editor._entries(page)
    assert {"text_155", "text_156"} <= visible.keys()
    original = ui_strings._load_category("text")["text_156"]
    editor.save_text("text_156", original, "Before the first roll.")
    editor._update_page(page, "text_156")
    assert text.value == "The next upgrade is 1. Before the first roll."


def test_joined_and_nested_templates_refresh(tracked_dictionaries):
    bonus = ui_strings.ui_text("option_001")
    line = ui_strings.ui_text("text_004", slot=1, value=bonus)
    text = ft.Text(ui_strings.ui_join("\n", ["Bonuses:", line]))
    page = Mock(views=[ft.View("/", [text])], overlay=[], route="/armory")
    visible, _ = editor._entries(page)
    assert {"text_004", "option_001"} <= visible.keys()
    editor.save_text("option_001", "Attack", "Power")
    editor._update_page(page, "option_001")
    assert text.value == "Bonuses:\n1. Power"
