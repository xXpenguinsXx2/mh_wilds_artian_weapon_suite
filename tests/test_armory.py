from pathlib import Path
from unittest.mock import Mock, patch

import flet as ft
import pytest

from src.skill_reroller.armory import ArmoryStore
from src.skill_reroller.armory_view import _weapon_card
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


def test_non_elemental_armory_card_keeps_label_and_icons(weapon):
    card = _weapon_card(1, {**weapon, "element": "None / Non-elemental"})
    assert len([c for c in walk(card) if isinstance(c, ft.Image)]) == 2
    assert any(isinstance(c, ft.Text) and c.value == "None / Non-elemental" for c in walk(card))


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


def grid_tiles(page):
    return [
        tile
        for control in page_walk(page) if isinstance(control, ft.GridView)
        for tile in control.controls
    ]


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
    assert all(isinstance(option.leading_icon, ft.Image)
               for option in control(ft.Dropdown, "label", "Weapon type").options)
    element_options = control(ft.Dropdown, "label", "Element / status").options
    assert all(isinstance(option.leading_icon, ft.Image) for option in element_options)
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
    grid_tiles(page)[0].on_click(None)
    control(ft.Text, "value", "2. Attack")
    control(ft.Text, "value", "5. Sharpness/Ammo Boost · Rank 2")
    assert len([c for c in page_walk(page) if isinstance(c, ft.Image)]) >= 2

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

    assert not any(isinstance(c, ft.FilledButton) and c.text == "All weapons" for c in page_walk(page))
    acquired_button = control(ft.FilledButton, "tooltip", WEAPONS[0])
    unavailable_button = control(
        ft.FilledButton,
        "tooltip",
        next(weapon_type for weapon_type in WEAPONS if weapon_type != WEAPONS[0]),
    )
    assert acquired_button.disabled is False
    assert unavailable_button.disabled is True
    assert acquired_button.text is None
    assert isinstance(acquired_button.content, ft.Image)
    assert acquired_button.content.semantics_label == WEAPONS[0]
    assert unavailable_button.content.opacity < acquired_button.content.opacity
    assert acquired_button.bgcolor == ft.Colors.YELLOW
    acquired_button.on_click(None)
    control(ft.Text, "value", "No weapons match this selection.")
    acquired_button = control(ft.FilledButton, "tooltip", WEAPONS[0])
    assert acquired_button.bgcolor != ft.Colors.YELLOW
    acquired_button.on_click(None)
    assert f"{WEAPONS[0]} / {ELEMENTS[0]}" in grid_tiles(page)[0].tooltip


def test_armory_multiselect_and_profile_changes(tmp_path, monkeypatch, weapon):
    profiles = ProfileStore(tmp_path)
    first = profiles.create("First")
    second = profiles.create("Second")
    first_store = ArmoryStore(tmp_path, first)
    first_store.add({**weapon, "weapon": "Bow"})
    first_store.add({**weapon, "weapon": "Hammer"})
    ArmoryStore(tmp_path, second).add({**weapon, "weapon": "Bow"})
    original = first_store.path.read_bytes()
    page = open_armory_page(tmp_path, first, monkeypatch)

    def button(name):
        return next(c for c in page_walk(page) if isinstance(c, ft.FilledButton) and c.tooltip == name)

    def displayed(name):
        return any(tile.tooltip.splitlines()[1].startswith(name + " / ") for tile in grid_tiles(page))

    assert displayed("Bow") and displayed("Hammer")
    assert button("Bow").bgcolor == button("Hammer").bgcolor == ft.Colors.YELLOW
    bow_semantics = next(c for c in page_walk(page) if isinstance(c, ft.Semantics) and c.content is button("Bow"))
    assert bow_semantics.selected
    assert bow_semantics._get_attr("container") is False
    assert button("Lance").disabled and button("Lance").content.opacity < button("Bow").content.opacity
    button("Bow").on_click(None)
    assert not displayed("Bow") and displayed("Hammer")
    assert button("Bow").bgcolor != ft.Colors.YELLOW
    assert not next(c for c in page_walk(page) if isinstance(c, ft.Semantics) and c.content is button("Bow")).selected
    assert button("Bow").content.opacity == 1
    button("Hammer").on_click(None)
    assert not displayed("Bow") and not displayed("Hammer")
    assert any(isinstance(c, ft.Text) and c.value == "No weapons match this selection." for c in page_walk(page))
    button("Bow").on_click(None)
    assert displayed("Bow") and not displayed("Hammer")
    button("Hammer").on_click(None)
    assert displayed("Bow") and displayed("Hammer")
    assert first_store.path.read_bytes() == original

    button("Bow").on_click(None)
    selector = next(c for c in page_walk(page) if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
    selector.value = second.id
    selector.on_change(None)
    assert displayed("Bow") and not displayed("Hammer")
    assert button("Bow").bgcolor == ft.Colors.YELLOW
    selector.value = first.id
    selector.on_change(None)
    assert displayed("Bow") and displayed("Hammer")
    assert button("Bow").bgcolor == button("Hammer").bgcolor == ft.Colors.YELLOW


def test_grid_highlight_details_back_and_duplicate_acquisitions(tmp_path, monkeypatch, weapon):
    profiles = ProfileStore(tmp_path)
    profile = profiles.create("Hunter")
    other_profile = profiles.create("Other")
    store = ArmoryStore(tmp_path, profile)
    first = {**weapon, "weapon": "Bow", "infusion": ["first bonus", "", ""]}
    second = {
        **weapon, "weapon": "Bow", "primary": SERIES_SKILLS[1],
        "infusion": ["second bonus", "", ""],
    }
    store.add(first)
    store.add(second)
    before = store.path.read_bytes()
    page = open_armory_page(tmp_path, profile, monkeypatch)
    tiles = grid_tiles(page)
    assert len(tiles) == 2
    assert len([c for c in walk(tiles[0]) if isinstance(c, ft.Image)]) == 2
    assert second["primary"] in tiles[0].tooltip and second["secondary"] in tiles[0].tooltip

    tiles[0].on_hover(Mock(data="true"))
    assert any(isinstance(c, ft.Text) and second["primary"] in (c.value or "") for c in page_walk(page))
    tiles[0].on_hover(Mock(data="false"))
    assert any(isinstance(c, ft.Text) and "Hover over or focus" in (c.value or "") for c in page_walk(page))
    tiles[1].on_focus(None)
    assert any(isinstance(c, ft.Text) and first["primary"] in (c.value or "") for c in page_walk(page))
    tiles[1].on_blur(None)

    tiles[0].on_click(None)
    assert not grid_tiles(page)
    assert any(isinstance(c, ft.Text) and c.value == "1. second bonus" for c in page_walk(page))
    back = next(c for c in page_walk(page) if isinstance(c, ft.TextButton) and c.text == "Back to inventory")
    back.on_click(None)
    assert len(grid_tiles(page)) == 2
    grid_tiles(page)[1].on_click(None)
    assert any(isinstance(c, ft.Text) and c.value == "1. first bonus" for c in page_walk(page))
    selector = next(c for c in page_walk(page) if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
    selector.value = other_profile.id
    selector.on_change(None)
    assert not any(isinstance(c, ft.TextButton) and c.text == "Back to inventory" for c in page_walk(page))
    selector.value = profile.id
    selector.on_change(None)
    assert len(grid_tiles(page)) == 2
    grid_tiles(page)[1].on_click(None)
    next(c for c in page_walk(page) if isinstance(c, ft.FilledButton) and c.tooltip == "Bow").on_click(None)
    assert not any(isinstance(c, ft.TextButton) and c.text == "Back to inventory" for c in page_walk(page))
    assert any(isinstance(c, ft.Text) and c.value == "No weapons match this selection." for c in page_walk(page))
    assert store.path.read_bytes() == before


def test_element_rail_filters_with_weapons_and_resets_for_profile(tmp_path, monkeypatch, weapon):
    profiles = ProfileStore(tmp_path)
    first = profiles.create("First")
    second = profiles.create("Second")
    store = ArmoryStore(tmp_path, first)
    for weapon_type, element in (
        ("Bow", "Fire"), ("Bow", "Ice"), ("Hammer", "Fire"),
        ("Hammer", "None / Non-elemental"),
    ):
        store.add({**weapon, "weapon": weapon_type, "element": element})
    ArmoryStore(tmp_path, second).add({**weapon, "weapon": "Bow", "element": "Ice"})
    before = store.path.read_bytes()
    page = open_armory_page(tmp_path, first, monkeypatch)

    def button(name):
        return next(c for c in page_walk(page) if isinstance(c, ft.FilledButton) and c.tooltip == name)

    def displayed():
        return {
            tuple(tile.tooltip.splitlines()[1].split(" / ", 1))
            for tile in grid_tiles(page)
        }

    rows = [c for c in page_walk(page) if isinstance(c, ft.Row) and len(c.controls) == 2]
    layout = next(
        row for row in rows
        if row.expand
        if isinstance(row.controls[0], ft.Container)
        and isinstance(row.controls[0].content, ft.Column)
        and len(row.controls[0].content.controls) == 3
    )
    sidebar = layout.controls[0]
    weapons, gap, elements = sidebar.content.controls
    assert len(weapons.controls) == 7
    assert len(elements.controls) == 5
    assert weapons.expand == 7 and elements.expand == 5
    assert isinstance(gap, ft.Divider) and gap.height == 12 and gap.thickness == 1
    assert all(len(row.controls) == 2 and row.expand for row in [*weapons.controls, *elements.controls])
    assert [c.tooltip for c in walk(weapons) if isinstance(c, ft.FilledButton)] == list(WEAPONS)
    assert [
        [c.tooltip for c in walk(row) if isinstance(c, ft.FilledButton)]
        for row in elements.controls
    ] == [
        ["Fire", "Poison"],
        ["Water", "Paralysis"],
        ["Thunder", "Sleep"],
        ["Ice", "Blast"],
        ["Dragon", "None / Non-elemental"],
    ]
    assert not any(isinstance(c, (ft.ListView, ft.GridView)) for c in walk(sidebar))
    assert layout.vertical_alignment == ft.CrossAxisAlignment.STRETCH
    assert layout.controls[1].expand
    grid = next(c for c in walk(layout.controls[1]) if isinstance(c, ft.GridView))
    assert grid.expand and grid.height is None
    body = next(
        c for c in page_walk(page)
        if isinstance(c, ft.Container) and isinstance(c.content, ft.Column)
        and layout in c.content.controls
    )
    assert body.expand and not body.content.scroll
    grid.controls[0].on_click(None)
    details = next(c for c in walk(page.views[0]) if isinstance(c, ft.ListView))
    assert details.expand and details.height is None
    next(
        c for c in walk(page.views[0])
        if isinstance(c, ft.TextButton) and c.text == "Back to inventory"
    ).on_click(None)
    assert displayed() == {
        ("Bow", "Fire"), ("Bow", "Ice"), ("Hammer", "Fire"), ("Hammer", "None / Non-elemental"),
    }
    assert button("Fire").bgcolor == button("Ice").bgcolor == ft.Colors.YELLOW
    assert button("None / Non-elemental").bgcolor == ft.Colors.YELLOW
    assert button("Water").disabled and button("Water").content.opacity < button("Fire").content.opacity
    assert next(c for c in page_walk(page) if isinstance(c, ft.Semantics) and c.content is button("Fire")).container is False

    button("Fire").on_click(None)
    assert displayed() == {("Bow", "Ice"), ("Hammer", "None / Non-elemental")}
    assert button("Fire").bgcolor != ft.Colors.YELLOW
    button("Bow").on_click(None)
    assert displayed() == {("Hammer", "None / Non-elemental")}
    button("None / Non-elemental").on_click(None)
    assert not displayed()
    assert any(isinstance(c, ft.Text) and c.value == "No weapons match this selection." for c in page_walk(page))
    button("Fire").on_click(None)
    assert displayed() == {("Hammer", "Fire")}
    assert store.path.read_bytes() == before

    selector = next(c for c in page_walk(page) if isinstance(c, ft.Dropdown) and c.label == "Character Profile")
    selector.value = second.id
    selector.on_change(None)
    assert displayed() == {("Bow", "Ice")}
    assert button("Ice").bgcolor == ft.Colors.YELLOW
    selector.value = first.id
    selector.on_change(None)
    assert len(displayed()) == 4
    assert button("Fire").bgcolor == button("Ice").bgcolor == button("None / Non-elemental").bgcolor == ft.Colors.YELLOW


def test_new_element_is_selected_without_resetting_element_filters(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    ArmoryStore(tmp_path, profile).add({**weapon, "weapon": "Bow", "element": "Fire"})
    page = open_armory_page(tmp_path, profile, monkeypatch)

    def control(kind, field, value):
        return next(c for c in page_walk(page) if isinstance(c, kind) and getattr(c, field, None) == value)

    control(ft.FilledButton, "tooltip", "Fire").on_click(None)
    control(ft.FilledButton, "text", "Add weapon").on_click(None)
    for label, selection in (
        ("Weapon type", "Bow"), ("Element / status", "Ice"),
        ("Primary skill", SERIES_SKILLS[0]), ("Secondary skill", GROUP_SKILLS[0]),
    ):
        control(ft.Dropdown, "label", label).value = selection
    control(ft.FilledButton, "text", "Save weapon").on_click(None)
    assert control(ft.FilledButton, "tooltip", "Fire").bgcolor != ft.Colors.YELLOW
    assert control(ft.FilledButton, "tooltip", "Ice").bgcolor == ft.Colors.YELLOW
    assert [tile.tooltip.splitlines()[1] for tile in grid_tiles(page)] == ["Bow / Ice"]


def test_new_weapon_type_is_selected_without_resetting_other_filters(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    store = ArmoryStore(tmp_path, profile)
    store.add({**weapon, "weapon": "Bow"})
    page = open_armory_page(tmp_path, profile, monkeypatch)

    def control(kind, field, value):
        return next(c for c in page_walk(page) if isinstance(c, kind) and getattr(c, field, None) == value)

    control(ft.FilledButton, "tooltip", "Bow").on_click(None)
    control(ft.FilledButton, "text", "Add weapon").on_click(None)
    for label, selection in (
        ("Weapon type", "Hammer"), ("Element / status", ELEMENTS[0]),
        ("Primary skill", SERIES_SKILLS[0]), ("Secondary skill", GROUP_SKILLS[0]),
    ):
        control(ft.Dropdown, "label", label).value = selection
    control(ft.FilledButton, "text", "Save weapon").on_click(None)
    assert control(ft.FilledButton, "tooltip", "Bow").bgcolor != ft.Colors.YELLOW
    assert control(ft.FilledButton, "tooltip", "Hammer").bgcolor == ft.Colors.YELLOW
    assert [tile.tooltip.splitlines()[1] for tile in grid_tiles(page)] == ["Hammer / Fire"]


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


def test_target_tab_add_delete_and_armory_filters(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    store = ArmoryStore(tmp_path, profile)
    store.add({**weapon, "weapon": "Hammer", "element": "Ice"})
    targets = _add_target(tmp_path, profile)
    target_bytes = targets.path.read_bytes()
    page = open_armory_page(tmp_path, profile, monkeypatch)

    def control(kind, field, value):
        return next(c for c in walk(page.views[0]) if isinstance(c, kind) and getattr(c, field, None) == value)

    control(ft.FilledButton, "tooltip", "Hammer").on_click(None)
    control(ft.TextButton, "text", "My Target Weapons").on_click(None)
    assert len(grid_tiles(page)) == 1
    assert "Target #19" in grid_tiles(page)[0].tooltip
    grid_tiles(page)[0].on_click(None)
    assert any(isinstance(c, ft.Text) and c.value == "Target #19" for c in walk(page.views[0]))
    control(ft.IconButton, "tooltip", "Add to My Armory").on_click(None)
    assert targets.path.read_bytes() == target_bytes
    assert len(store.load()) == 2
    added = store.load()[1]
    assert (added["weapon"], added["element"], added["primary"], added["secondary"]) == (
        "Bow", "Fire", SERIES_SKILLS[0], GROUP_SKILLS[0],
    )
    assert added["infusion"] == [""] * 3 and added["focus"] == ""
    assert added["reinforcement"] == [{"type": "", "rank": ""}] * 5

    control(ft.IconButton, "tooltip", "Delete weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    assert len(TargetedWeaponList(profile.output_dir(tmp_path), profile.folder).weapons) == 1
    next(c for c in dialog.actions if c.text == "Cancel").on_click(None)
    assert targets.path.read_bytes() == target_bytes
    control(ft.IconButton, "tooltip", "Delete weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    next(c for c in dialog.actions if c.text == "Delete weapon").on_click(None)
    assert TargetedWeaponList(profile.output_dir(tmp_path), profile.folder).weapons == []
    assert len(store.load()) == 2
    control(ft.TextButton, "text", "My Armory").on_click(None)
    assert [tile.tooltip.splitlines()[1] for tile in grid_tiles(page)] == ["Bow / Fire"]
    assert control(ft.FilledButton, "tooltip", "Hammer").bgcolor != ft.Colors.YELLOW


def test_edit_legacy_and_delete_selected_duplicate(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    store = ArmoryStore(tmp_path, profile)
    store.add(weapon)
    store.add(weapon)
    page = open_armory_page(tmp_path, profile, monkeypatch)

    grid_tiles(page)[0].on_click(None)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.IconButton) and c.tooltip == "Edit weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    controls = list(walk(dialog))
    infusion = next(c for c in controls if isinstance(c, ft.TextField) and c.label == "Infusion 2")
    assert infusion.value == "Attack +5"
    infusion.value = "Attack +10"
    legacy = next(c for c in controls if isinstance(c, ft.TextField) and c.label == "Reinforcement 5 type")
    assert legacy.value == "Sharpness +10"
    legacy.value = "Sharpness +20"
    next(c for c in dialog.actions if c.text == "Save weapon").on_click(None)
    entries = store.load()
    assert entries[0] == weapon
    assert entries[1]["infusion"] == ["", "Attack +10", ""]
    assert entries[1]["reinforcement"][4] == "Sharpness +20"

    grid_tiles(page)[0].on_click(None)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.IconButton) and c.tooltip == "Delete weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    next(c for c in dialog.actions if c.text == "Delete weapon").on_click(None)
    assert store.load() == [weapon]


def test_edit_typed_weapon_can_clear_bonuses_and_change_skills(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    store = ArmoryStore(tmp_path, profile)
    store.add({
        **weapon, "infusion": ["Attack", "", ""], "focus": "Affinity",
        "reinforcement": [{"type": "Attack", "rank": 2}] + [{"type": "", "rank": ""} for _ in range(4)],
    })
    page = open_armory_page(tmp_path, profile, monkeypatch)
    grid_tiles(page)[0].on_click(None)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.IconButton) and c.tooltip == "Edit weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    controls = list(walk(dialog))
    for label in ("Infusion 1", "Focus", "Reinforcement 1 type", "Reinforcement 1 rank"):
        dropdown = next(c for c in controls if isinstance(c, ft.Dropdown) and c.label == label)
        assert any(option.key == "" for option in dropdown.options)
        dropdown.value = ""
    next(c for c in controls if isinstance(c, ft.Dropdown) and c.label == "Primary skill").value = SERIES_SKILLS[1]
    next(c for c in dialog.actions if c.text == "Save weapon").on_click(None)
    saved = store.load()[0]
    assert saved["primary"] == SERIES_SKILLS[1]
    assert saved["infusion"] == ["", "", ""] and saved["focus"] == ""
    assert saved["reinforcement"][0] == {"type": "", "rank": ""}


def test_target_add_reports_failure_and_stale_target(tmp_path, monkeypatch):
    profile = ProfileStore(tmp_path).create("Hunter")
    targets = _add_target(tmp_path, profile)
    page = open_armory_page(tmp_path, profile, monkeypatch)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.TextButton) and c.text == "My Target Weapons").on_click(None)
    grid_tiles(page)[0].on_click(None)
    plus = next(c for c in walk(page.views[0]) if isinstance(c, ft.IconButton) and c.tooltip == "Add to My Armory")
    with patch.object(ArmoryStore, "add", side_effect=OSError("locked")):
        plus.on_click(None)
    assert "locked" in page.open.call_args.args[0].content.value
    assert not ArmoryStore(tmp_path, profile).path.exists()
    targets.remove(targets.weapons[0])
    plus.on_click(None)
    assert "collection changed" in page.open.call_args.args[0].content.value.lower()
    assert not ArmoryStore(tmp_path, profile).path.exists()


def test_delete_and_edit_reject_stale_collection_without_data_loss(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    store = ArmoryStore(tmp_path, profile)
    store.add(weapon)
    page = open_armory_page(tmp_path, profile, monkeypatch)
    grid_tiles(page)[0].on_click(None)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.IconButton) and c.tooltip == "Edit weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    store.add({**weapon, "weapon": "Bow"})
    before = store.path.read_bytes()
    next(c for c in dialog.actions if c.text == "Save weapon").on_click(None)
    assert store.path.read_bytes() == before
    assert any(isinstance(c, ft.Text) and c.visible and "collection changed" in (c.value or "").lower() for c in walk(dialog))

    next(c for c in dialog.actions if c.text == "Cancel").on_click(None)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.IconButton) and c.tooltip == "Delete weapon").on_click(None)
    dialog = page.open.call_args.args[0]
    store.add({**weapon, "weapon": "Hammer"})
    before = store.path.read_bytes()
    next(c for c in dialog.actions if c.text == "Delete weapon").on_click(None)
    assert store.path.read_bytes() == before
    assert any(isinstance(c, ft.Text) and c.visible and "collection changed" in (c.value or "").lower() for c in walk(dialog))


def test_target_tab_reports_invalid_list_without_affecting_armory(tmp_path, monkeypatch, weapon):
    profile = ProfileStore(tmp_path).create("Hunter")
    ArmoryStore(tmp_path, profile).add(weapon)
    path = profile.output_dir(tmp_path) / f"{profile.folder}_target_upgrades.json"
    path.write_text("{invalid", encoding="utf-8")
    page = open_armory_page(tmp_path, profile, monkeypatch)
    next(c for c in walk(page.views[0]) if isinstance(c, ft.TextButton) and c.text == "My Target Weapons").on_click(None)
    assert any(isinstance(c, ft.Text) and "Could not read Targeted Weapon List" in (c.value or "") for c in walk(page.views[0]))
    assert path.read_text(encoding="utf-8") == "{invalid"
    next(c for c in walk(page.views[0]) if isinstance(c, ft.TextButton) and c.text == "My Armory").on_click(None)
    assert len(grid_tiles(page)) == 1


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
    target_row = radio_group.content.controls[0]
    assert len([control for control in target_row.controls if isinstance(control, ft.Image)]) == 2
    radio = next(control for control in target_row.controls if isinstance(control, ft.Radio))
    assert f"Bow · Fire · #19\n{SERIES_SKILLS[0]} / {GROUP_SKILLS[0]}" in radio.label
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
