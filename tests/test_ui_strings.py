import json
import shutil
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import flet as ft
import pytest

from devtools import build_dist
from src.skill_reroller import ui_strings
from src.skill_reroller.armory import ArmoryStore
from src.skill_reroller.config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from src.skill_reroller.environment_view import environment_view
from src.skill_reroller.gui import create_app
from src.skill_reroller.profiles import ProfileStore


@pytest.fixture
def dictionaries(tmp_path, monkeypatch):
    directory = tmp_path / "gui"
    shutil.copytree(ui_strings.UI_STRINGS_DIR, directory)
    monkeypatch.setattr(ui_strings, "UI_STRINGS_DIR", directory)
    ui_strings._load_category.cache_clear()
    yield directory
    ui_strings._load_category.cache_clear()


def edit(directory: Path, category: str, key: str, text: str):
    path = directory / f"{category}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[category][key]["text"] = text
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def walk(control):
    yield control
    for child in getattr(control, "controls", None) or []:
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)


def test_edited_strings_show_in_ui_and_domain_errors(dictionaries, tmp_path, monkeypatch):
    edit(dictionaries, "buttons", "button_016", "Start capturing")
    edit(dictionaries, "labels", "label_024", "Hunter")
    edit(dictionaries, "errors", "error_001", "Bad weapon entry")
    profile = ProfileStore(tmp_path).create("Test hunter")
    monkeypatch.setattr("src.skill_reroller.gui.OUTPUT_DIR", str(tmp_path))
    page = Mock(views=[], route="/reroll")
    create_app(page)
    page.on_route_change(None)
    controls = list(walk(page.views[0]))
    assert any(isinstance(c, ft.Button) and c.text == "Start capturing" for c in controls)
    assert any(isinstance(c, ft.Dropdown) and c.label == "Hunter" for c in controls)
    with pytest.raises(ValueError, match="Bad weapon entry"):
        ArmoryStore(tmp_path, profile).add({})


def test_custom_preset_label_keeps_original_saved_value(dictionaries):
    edit(dictionaries, "options", "option_005", "Full HD")
    page = Mock()
    view = environment_view(page, Mock(), Mock(), Mock())
    preset = next(c for c in walk(view) if isinstance(c, ft.Dropdown) and c.label == "Skill capture preset")
    option = next(option for option in preset.options if option.key == "1080p")
    assert option.text == "Full HD"
    assert option.key == "1080p"


def test_custom_armory_option_keeps_original_saved_value(dictionaries, tmp_path, monkeypatch):
    edit(dictionaries, "options", "option_001", "Power")
    profile = ProfileStore(tmp_path).create("Test hunter")
    monkeypatch.setattr("src.skill_reroller.gui.OUTPUT_DIR", str(tmp_path))
    page = Mock(views=[], route="/")
    page.go.side_effect = lambda route: (
        setattr(page, "route", route), page.on_route_change(None),
    )
    create_app(page)
    home = list(walk(page.views[0]))
    next(c for c in home if isinstance(c, ft.ElevatedButton) and c.text == "Armory").on_click(None)
    armory = list(walk(page.views[0]))
    next(c for c in armory if isinstance(c, ft.FilledButton) and c.text == "Add weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    infusion = next(c for c in walk(dialog) if isinstance(c, ft.Dropdown) and c.label == "Infusion 1")
    option = next(option for option in infusion.options if option.key == "Attack")
    assert option.text == "Power"
    fields = list(walk(dialog))
    for label, selection in (
        ("Weapon type", WEAPONS[0]), ("Element / status", ELEMENTS[0]),
        ("Primary skill", SERIES_SKILLS[0]), ("Secondary skill", GROUP_SKILLS[0]),
    ):
        next(c for c in fields if isinstance(c, ft.Dropdown) and c.label == label).value = selection
    infusion.value = "Attack"
    next(c for c in dialog.actions if isinstance(c, ft.FilledButton) and c.text == "Save weapon").on_click(None)
    assert ArmoryStore(tmp_path, profile).load()[0]["infusion"][0] == "Attack"
    grid = next(c for c in walk(page.views[0]) if isinstance(c, ft.GridView))
    grid.controls[0].on_click(None)
    assert any(isinstance(c, ft.Text) and c.value == "1. Power" for c in walk(page.views[0]))


def test_dynamic_templates_and_bad_configuration_are_explicit(dictionaries):
    edit(dictionaries, "errors", "error_002", "Choose {label}, please.")
    assert ui_strings.ui_text("error_002", label="Weapon") == "Choose Weapon, please."
    assert ui_strings.ui_text("text_004", slot=2, value="Attack") == "2. Attack"
    assert "example.png" in ui_strings.ui_text("error_138", key="example.png")
    ui_strings._load_category.cache_clear()
    edit(dictionaries, "errors", "error_002", "Choose {missing}.")
    with pytest.raises(ValueError, match="error_002"):
        ui_strings.ui_text("error_002", label="Weapon")
    with pytest.raises(KeyError, match="error_999"):
        ui_strings.ui_text("error_999")
    ui_strings._load_category.cache_clear()
    (dictionaries / "errors.json").write_text("{invalid", encoding="utf-8")
    with pytest.raises(ValueError, match="errors.json"):
        ui_strings.ui_text("error_001")


def test_release_contains_every_gui_dictionary(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    for relative in build_dist.RELEASE_FILES:
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / relative, destination)
    shutil.copytree(root / "src" / "skill_reroller", tmp_path / "src" / "skill_reroller")

    def fake_download(work):
        archive = work / "uv.zip"
        with ZipFile(archive, "w") as output:
            output.writestr("uv.exe", b"test")
        return archive

    monkeypatch.setattr(build_dist, "download_uv", fake_download)
    monkeypatch.setattr(build_dist, "read_uv_license", lambda: b"test license")
    release = build_dist.build_zip(tmp_path)
    with ZipFile(release) as archive:
        assert "devtools/gui_text_editor.py" not in archive.namelist()
        for path in (root / "data" / "gui").glob("*.json"):
            assert archive.read(f"data/gui/{path.name}") == path.read_bytes()
        from src.skill_reroller.scope_icons import ELEMENT_ICON_FILES, WEAPON_ICON_FILES
        for name in {*WEAPON_ICON_FILES.values(), *ELEMENT_ICON_FILES.values()}:
            path = root / "data" / "gui" / "images" / name
            assert archive.read(f"data/gui/images/{path.name}") == path.read_bytes()
