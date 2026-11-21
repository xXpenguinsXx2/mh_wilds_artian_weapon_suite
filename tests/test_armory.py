from pathlib import Path
from unittest.mock import Mock, patch

import flet as ft
import pytest

from src.skill_reroller.armory import ArmoryStore
from src.skill_reroller.config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from src.skill_reroller.gui import create_app
from src.skill_reroller.profiles import ProfileStore
from src.skill_reroller.targeted_weapons import TargetedWeaponList


@pytest.fixture
def armory(tmp_path):
    profile = ProfileStore(tmp_path).create("First Hunter")
    return ArmoryStore(tmp_path, profile)


@pytest.fixture
def weapon():
    return {
        "weapon": WEAPONS[0], "element": ELEMENTS[0],
        "primary": SERIES_SKILLS[0], "secondary": GROUP_SKILLS[0],
        "infusion": ["", "Attack +5", ""],
        "reinforcement": ["", "", "", "", "Sharpness +10"],
    }


def test_persists_identical_copies_and_labeled_bonus_slots(tmp_path, armory, weapon):
    profile = ProfileStore(tmp_path).profiles[0]
    assert armory.load() == []
    assert not armory.path.exists()
    armory.add(weapon)
    ArmoryStore(tmp_path, profile).add(weapon)
    different = {**weapon, "infusion": ["Affinity +5", "", ""]}
    armory.add(different)
    assert ArmoryStore(tmp_path, profile).load() == [weapon, weapon, different]
    assert (tmp_path / profile.folder / f"{profile.folder}_armory.json").is_file()
    other = ProfileStore(tmp_path).create("Second Hunter")
    assert ArmoryStore(tmp_path, other).load() == []


def test_validation_requires_catalog_fields_but_allows_empty_bonus_slots(armory, weapon):
    for key in ("weapon", "element", "primary", "secondary"):
        missing = weapon.copy()
        del missing[key]
        with pytest.raises(ValueError):
            armory.add(missing)
        with pytest.raises(ValueError, match="catalog"):
            armory.add({**weapon, key: "not in catalog"})
    with pytest.raises(ValueError, match="3 text slots"):
        armory.add({**weapon, "infusion": ["Attack"]})
    with pytest.raises(ValueError, match="5 text slots"):
        armory.add({**weapon, "reinforcement": [""] * 4 + [123]})
    assert not armory.path.exists()
    empty = {**weapon, "infusion": [""] * 3, "reinforcement": [""] * 5}
    armory.add({**empty, "infusion": ["  ", "", ""]})
    assert armory.load() == [empty]


def test_malformed_or_other_profiles_file_is_preserved(tmp_path, armory, weapon):
    other_profile = ProfileStore(tmp_path).create("Other Hunter")
    other_armory = ArmoryStore(tmp_path, other_profile)
    other_armory.add(weapon)
    armory.path.parent.mkdir(exist_ok=True)
    for invalid in (b"{broken", other_armory.path.read_bytes()):
        armory.path.write_bytes(invalid)
        with pytest.raises(ValueError, match="Invalid Armory file"):
            armory.load()
        with pytest.raises(ValueError, match="Invalid Armory file"):
            armory.add(weapon)
        assert armory.path.read_bytes() == invalid


def test_failed_atomic_replace_keeps_previous_file(armory, weapon):
    armory.add(weapon)
    before = armory.path.read_bytes()
    with patch.object(Path, "replace", side_effect=PermissionError("locked")):
        with pytest.raises(PermissionError, match="locked"):
            armory.add(weapon)
    assert armory.path.read_bytes() == before
    assert list(armory.path.parent.iterdir()) == [armory.path]


def walk(control):
    yield control
    for child in getattr(control, "controls", []):
        yield from walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)
    title = getattr(control, "title", None)
    if isinstance(title, ft.Control):
        yield from walk(title)
    for action in getattr(control, "actions", []) or []:
        yield from walk(action)


def page_walk(page):
    yield from walk(page.views[0])
    call = page.open.call_args
    if call and call.args and isinstance(call.args[0], ft.AlertDialog):
        yield from walk(call.args[0])


def open_armory_page(root, profile, monkeypatch):
    ProfileStore(root).select(profile.id)
    page = Mock(views=[], route="/")

    def go(route):
        page.route = route
        page.on_route_change(None)

    page.go.side_effect = go
    monkeypatch.setattr("src.skill_reroller.gui.OUTPUT_DIR", str(root))
    create_app(page)
    next(
        control for control in page_walk(page)
        if isinstance(control, ft.ElevatedButton) and control.text == "Armory"
    ).on_click(None)
    return page


def test_armory_route_saves_and_switches_profile(tmp_path, monkeypatch):
    profiles = ProfileStore(tmp_path)
    first = profiles.create("First Hunter")
    second = profiles.create("Second Hunter")
    profiles.select(first.id)
    page = Mock(views=[], route="/")

    def go(route):
        page.route = route
        page.on_route_change(None)

    def control(kind, field, value):
        return next(c for c in page_walk(page) if isinstance(c, kind) and getattr(c, field) == value)

    page.go.side_effect = go
    monkeypatch.setattr("src.skill_reroller.gui.OUTPUT_DIR", str(tmp_path))
    create_app(page)
    footer = page.views[0].controls[-1]
    control(ft.ElevatedButton, "text", "Armory").on_click(None)
    assert page.route == "/armory"
    assert page.views[0].controls[-1] is footer
    assert page.views[0].controls[0].title.value == "Armory"
    control(ft.Text, "value", "No weapons saved yet. Add a weapon to start your Armory.")
    control(ft.FilledButton, "text", "Add weapon").on_click(None)
    save = control(ft.FilledButton, "text", "Save weapon")
    save.on_click(None)
    assert control(ft.Dropdown, "label", "Primary skill").error_text == "Required"
    assert ArmoryStore(tmp_path, first).load() == []
    for label, selection in (
        ("Weapon type", WEAPONS[0]), ("Element / status", ELEMENTS[0]),
        ("Primary skill", SERIES_SKILLS[0]), ("Secondary skill", GROUP_SKILLS[0]),
    ):
        control(ft.Dropdown, "label", label).value = selection
    control(ft.Dropdown, "label", "Infusion 2").value = "Attack"
    control(ft.Dropdown, "label", "Reinforcement 5 type").value = "Sharpness/Ammo Boost"
    control(ft.Dropdown, "label", "Reinforcement 5 rank").value = "2"
    save.on_click(None)
    control(ft.Text, "value", "2. Attack")
    control(ft.Text, "value", "5. Sharpness/Ammo Boost · Rank 2")

    control(ft.FilledButton, "text", "Add weapon").on_click(None)
    stale_save = control(ft.FilledButton, "text", "Save weapon")
    selector = control(ft.Dropdown, "label", "Character Profile")
    selector.value = second.id
    selector.on_change(None)
    stale_save.on_click(None)
    control(ft.Text, "value", "Second Hunter's open equipment chest")
    control(ft.Text, "value", "No weapons saved yet. Add a weapon to start your Armory.")
    assert not ArmoryStore(tmp_path, second).path.exists()
    first_armory = ArmoryStore(tmp_path, first)
    assert len(first_armory.load()) == 1
    first_armory.path.write_bytes(b"{broken")
    selector.value = first.id
    selector.on_change(None)
    assert control(ft.FilledButton, "text", "Add weapon").disabled
    assert any(
        isinstance(c, ft.Text) and (c.value or "").startswith("Could not load Armory:")
        for c in walk(page.views[0])
    )
    assert first_armory.path.read_bytes() == b"{broken"
    page.on_view_pop(None)
    assert page.route == "/"


def test_schema_supports_optional_focus_and_ranked_reinforcement(armory, weapon):
    typed = {
        **weapon,
        "focus": "Affinity",
        "infusion": ["Attack", "Affinity", ""],
        "reinforcement": [
            {"type": "Attack", "rank": 1},
            {"type": "", "rank": ""},
            {"type": "Element", "rank": 3},
            {"type": "Affinity", "rank": 4},
            {"type": "Sharpness/Ammo Boost", "rank": 2},
        ],
    }
    armory.add(typed)
    loaded = armory.load()
    assert loaded == [typed]
    assert loaded[0]["focus"] == "Affinity"
    assert len(loaded[0]["infusion"]) == 3
    assert len(loaded[0]["reinforcement"]) == 5


def test_typed_bonus_validation_and_three_infusion_restriction(armory, weapon):
    with pytest.raises(ValueError, match="Infusion must be"):
        armory.add({
            **weapon,
            "focus": "",
            "infusion": ["Attack +5", "", ""],
            "reinforcement": [{"type": "", "rank": ""}] * 5,
        })
    with pytest.raises(ValueError, match="Focus must be"):
        armory.add({
            **weapon,
            "focus": "Fire",
            "infusion": ["", "", ""],
            "reinforcement": [{"type": "", "rank": ""}] * 5,
        })
    with pytest.raises(ValueError, match="requires both type and rank"):
        armory.add({
            **weapon,
            "focus": "",
            "infusion": ["", "", ""],
            "reinforcement": [
                {"type": "Attack", "rank": ""},
                {"type": "", "rank": ""},
                {"type": "", "rank": ""},
                {"type": "", "rank": ""},
                {"type": "", "rank": ""},
            ],
        })


def test_profile_specific_weapon_filter_and_modal_partial_validation(tmp_path, monkeypatch):
    profiles = ProfileStore(tmp_path)
    hunter = profiles.create("Filter Hunter")
    profiles.select(hunter.id)
    page = Mock(views=[], route="/")

    def go(route):
        page.route = route
        page.on_route_change(None)

    page.go.side_effect = go
    monkeypatch.setattr("src.skill_reroller.gui.OUTPUT_DIR", str(tmp_path))
    create_app(page)
    page.views[0].controls[-1]
    next(c for c in walk(page.views[0]) if isinstance(c, ft.ElevatedButton) and c.text == "Armory").on_click(None)

    def control(kind, field, value):
        return next(c for c in page_walk(page) if isinstance(c, kind) and getattr(c, field) == value)

    control(ft.FilledButton, "text", "Add weapon").on_click(None)
    for label, selection in (
        ("Weapon type", WEAPONS[0]), ("Element / status", ELEMENTS[0]),
        ("Primary skill", SERIES_SKILLS[0]), ("Secondary skill", GROUP_SKILLS[0]),
    ):
        control(ft.Dropdown, "label", label).value = selection
    control(ft.Dropdown, "label", "Reinforcement 1 type").value = "Attack"
    save = control(ft.FilledButton, "text", "Save weapon")
    save.on_click(None)
    assert "requires both type and rank" in control(ft.Text, "color", ft.Colors.RED_300).value

    control(ft.Dropdown, "label", "Reinforcement 1 rank").value = "2"
    control(ft.Dropdown, "label", "Focus").value = "Element"
    save.on_click(None)
    assert ArmoryStore(tmp_path, hunter).load()[0]["focus"] == "Element"

    all_button = control(ft.FilledButton, "text", "All weapons")
    assert all_button.disabled is False
    acquired_button = control(ft.FilledButton, "text", WEAPONS[0])
    unavailable_button = control(
        ft.FilledButton,
        "text",
        next(weapon_type for weapon_type in WEAPONS if weapon_type != WEAPONS[0]),
    )
    assert acquired_button.disabled is False
    assert unavailable_button.disabled is True
    acquired_button.on_click(None)
    control(ft.Text, "value", WEAPONS[0])


def _add_target(root, profile):
    targets = TargetedWeaponList(profile.output_dir(root), profile.folder)
    record = {
        "sha256": "a" * 64,
        "index": 19,
        "primary": SERIES_SKILLS[0],
        "secondary": GROUP_SKILLS[0],
    }
    image = f"bow/fire/{profile.folder}_bo_fi_19.png"
    targets.add("Bow", "Fire", image, record)
    return targets


def _modal_control(page, kind, field, value):
    return next(
        control for control in page_walk(page)
        if isinstance(control, kind) and getattr(control, field, None) == value
    )


def test_quick_add_copies_known_fields_leaves_bonuses_blank_and_preserves_sources(
    tmp_path, monkeypatch,
):
    profiles = ProfileStore(tmp_path)
    profile = profiles.create("Quick Add Hunter")
    profiles.save_resolved_count(profile.id, 73)
    targets = _add_target(tmp_path, profile)
    target_bytes = targets.path.read_bytes()
    profile_bytes = profiles.path.read_bytes()
    page = open_armory_page(tmp_path, profile, monkeypatch)

    _modal_control(page, ft.FilledButton, "text", "Add weapon").on_click(None)
    _modal_control(page, ft.TextButton, "text", "Quick-add targeted").on_click(None)
    radio_group = _modal_control(page, ft.RadioGroup, "value", None)
    assert f"Bow · Fire · #19\n{SERIES_SKILLS[0]} / {GROUP_SKILLS[0]}" in (
        radio_group.content.controls[0].label
    )
    radio_group.value = "0"
    radio_group.on_change(None)
    _modal_control(page, ft.FilledButton, "text", "Add to Armory").on_click(None)

    acquisition = ArmoryStore(tmp_path, profile).load()[0]
    assert {key: acquisition[key] for key in ("weapon", "element", "primary", "secondary")} == {
        "weapon": "Bow",
        "element": "Fire",
        "primary": SERIES_SKILLS[0],
        "secondary": GROUP_SKILLS[0],
    }
    assert acquisition["infusion"] == ["", "", ""]
    assert acquisition["focus"] == ""
    assert acquisition["reinforcement"] == [{"type": "", "rank": ""}] * 5
    assert targets.path.read_bytes() == target_bytes
    assert profiles.path.read_bytes() == profile_bytes
    assert ProfileStore(tmp_path).get(profile.id).current_confirmed_count == 73
    assert len(TargetedWeaponList(profile.output_dir(tmp_path), profile.folder).weapons) == 1


def test_quick_add_click_after_profile_switch_does_not_write_to_either_profile(
    tmp_path, monkeypatch,
):
    profiles = ProfileStore(tmp_path)
    first = profiles.create("First Hunter")
    second = profiles.create("Second Hunter")
    targets = _add_target(tmp_path, first)
    target_bytes = targets.path.read_bytes()
    page = open_armory_page(tmp_path, first, monkeypatch)

    _modal_control(page, ft.FilledButton, "text", "Add weapon").on_click(None)
    _modal_control(page, ft.TextButton, "text", "Quick-add targeted").on_click(None)
    radio_group = _modal_control(page, ft.RadioGroup, "value", None)
    radio_group.value = "0"
    radio_group.on_change(None)
    profile_selector = _modal_control(page, ft.Dropdown, "label", "Character Profile")
    profile_selector.value = second.id
    profile_selector.on_change(None)
    _modal_control(page, ft.FilledButton, "text", "Add to Armory").on_click(None)

    assert not ArmoryStore(tmp_path, first).path.exists()
    assert not ArmoryStore(tmp_path, second).path.exists()
    assert targets.path.read_bytes() == target_bytes
    assert len(TargetedWeaponList(first.output_dir(tmp_path), first.folder).weapons) == 1


def test_quick_add_reports_malformed_target_list_without_changing_it(tmp_path, monkeypatch):
    profile = ProfileStore(tmp_path).create("Malformed Targets")
    target_path = profile.output_dir(tmp_path) / f"{profile.folder}_target_upgrades.json"
    target_path.parent.mkdir(parents=True)
    target_path.write_bytes(b"{broken")
    page = open_armory_page(tmp_path, profile, monkeypatch)

    _modal_control(page, ft.FilledButton, "text", "Add weapon").on_click(None)
    _modal_control(page, ft.TextButton, "text", "Quick-add targeted").on_click(None)
    assert any(
        isinstance(control, ft.Text)
        and (control.value or "").startswith("Could not read Targeted Weapon List:")
        for control in page_walk(page)
    )
    assert _modal_control(page, ft.FilledButton, "text", "Add to Armory").disabled
    assert target_path.read_bytes() == b"{broken"


def test_quick_add_empty_target_list_has_friendly_state(tmp_path, monkeypatch):
    profile = ProfileStore(tmp_path).create("Empty Targets")
    page = open_armory_page(tmp_path, profile, monkeypatch)

    _modal_control(page, ft.FilledButton, "text", "Add weapon").on_click(None)
    _modal_control(page, ft.TextButton, "text", "Quick-add targeted").on_click(None)

    assert _modal_control(page, ft.Text, "value", "No targeted weapons saved for this profile yet.")
    assert _modal_control(page, ft.FilledButton, "text", "Add to Armory").disabled
    assert not ArmoryStore(tmp_path, profile).path.exists()


def test_canceling_add_weapon_discards_form_without_persistence(tmp_path, monkeypatch):
    profile = ProfileStore(tmp_path).create("Cancel Hunter")
    page = open_armory_page(tmp_path, profile, monkeypatch)

    _modal_control(page, ft.FilledButton, "text", "Add weapon").on_click(None)
    for label, selection in (
        ("Weapon type", WEAPONS[0]), ("Element / status", ELEMENTS[0]),
        ("Primary skill", SERIES_SKILLS[0]), ("Secondary skill", GROUP_SKILLS[0]),
    ):
        _modal_control(page, ft.Dropdown, "label", label).value = selection
    _modal_control(page, ft.TextButton, "text", "Cancel").on_click(None)

    assert not ArmoryStore(tmp_path, profile).path.exists()
    assert not (profile.output_dir(tmp_path) / f"{profile.folder}_target_upgrades.json").exists()


def test_quick_add_reports_armory_save_error_and_keeps_modal_open(tmp_path, monkeypatch):
    profile = ProfileStore(tmp_path).create("Save Error Hunter")
    targets = _add_target(tmp_path, profile)
    target_bytes = targets.path.read_bytes()
    page = open_armory_page(tmp_path, profile, monkeypatch)

    _modal_control(page, ft.FilledButton, "text", "Add weapon").on_click(None)
    _modal_control(page, ft.TextButton, "text", "Quick-add targeted").on_click(None)
    radio_group = _modal_control(page, ft.RadioGroup, "value", None)
    radio_group.value = "0"
    radio_group.on_change(None)
    with patch(
        "src.skill_reroller.armory_view.ArmoryStore.add",
        side_effect=OSError("disk locked"),
    ):
        _modal_control(page, ft.FilledButton, "text", "Add to Armory").on_click(None)

    message = _modal_control(page, ft.Text, "color", ft.Colors.RED_300)
    assert message.visible and "Could not add weapon to Armory: disk locked" in message.value
    assert not ArmoryStore(tmp_path, profile).path.exists()
    assert targets.path.read_bytes() == target_bytes
