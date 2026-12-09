import flet as ft

from .armory import (
    Acquisition,
    ArmoryStore,
    FOCUS_TYPES,
    INFUSION_TYPES,
    REQUIRED_FIELDS,
    REINFORCEMENT_RANKS,
    REINFORCEMENT_TYPES,
)
from .config import ELEMENTS, WEAPONS
from .profiles import ProfileStore
from .targeted_weapons import TargetedWeapon, TargetedWeaponList
from .ui_strings import ui_join, ui_text
from .scope_icons import element_icon, element_option, scope_icons, weapon_icon, weapon_option


CHARCOAL = "#181713"
WALNUT = "#2A2118"
BRONZE = "#80633A"
AMBER = "#D7A84B"
CREAM = "#F2E7CB"
BONUS_LABEL_KEYS = {
    "Attack": "option_001",
    "Affinity": "option_002",
    "Element": "option_003",
    "Sharpness/Ammo Boost": "option_004",
}


def _bonus_label(value: str) -> str:
    return ui_text(BONUS_LABEL_KEYS[value]) if value in BONUS_LABEL_KEYS else value


def _section_label(text):
    return ft.Text(text, size=13, weight=ft.FontWeight.BOLD, color=AMBER)


def _acquisition_from_target(target: TargetedWeapon) -> Acquisition:
    return {
        "weapon": target["weapon"], "element": target["element"],
        "primary": target["primary"], "secondary": target["secondary"],
        "infusion": [""] * 3, "focus": "",
        "reinforcement": [{"type": "", "rank": ""} for _ in range(5)],
    }


def _weapon_card(number: int, weapon: Acquisition | TargetedWeapon, *, target=False):
    details = [
        ft.Text(ui_text('text_001', **{"weapon['primary']": weapon['primary']}), color=CREAM, size=13),
        ft.Text(ui_text('text_002', **{"weapon['secondary']": weapon['secondary']}), color=CREAM, size=13),
    ]

    focus = weapon.get("focus", "")
    if focus:
        details.append(ft.Row([
            ft.Icon(ft.Icons.FLARE, size=15, color=AMBER),
            ft.Text(ui_text('text_003', focus=_bonus_label(focus)), color=CREAM, size=13),
        ], spacing=6))

    infusions = weapon.get("infusion", [])
    infusion_lines = [
        ui_text('text_004', slot=slot, value=_bonus_label(value)) for slot, value in enumerate(infusions, 1)
        if isinstance(value, str) and value.strip()
    ]
    if infusion_lines:
        details.extend([
            _section_label(ui_text('label_007')),
            ft.Text(ui_join("\n", infusion_lines), color=CREAM, size=12),
        ])

    reinforcement_lines = []
    for slot, value in enumerate(weapon.get("reinforcement", []), 1):
        if isinstance(value, str):
            if value.strip():
                reinforcement_lines.append(ui_text('text_005', slot=slot, **{'value.strip()': value.strip()}))
        elif isinstance(value, dict):
            bonus_type = value.get("type", "")
            rank = value.get("rank", "")
            if bonus_type or rank:
                reinforcement_lines.append(
                    ui_text('text_006', slot=slot, **{"bonus_type or 'Partial'": _bonus_label(bonus_type) if bonus_type else ui_text('text_163')}, **{"rank or '?'": rank or '?'})
                )
    if reinforcement_lines:
        details.extend([
            _section_label(ui_text('label_008')),
            ft.Text(ui_join("\n", reinforcement_lines), color=CREAM, size=12),
        ])

    return ft.Container(
        bgcolor="#211D17",
        border=ft.border.all(1, "#51432F"),
        border_radius=6,
        padding=14,
        content=ft.Column([
            ft.Text(ui_text('text_188' if target else 'text_007', number=number), color=AMBER, size=12),
            ft.Row([
                weapon_icon(weapon["weapon"]),
                ft.Text(weapon["weapon"], size=18, weight=ft.FontWeight.BOLD, color=CREAM),
            ], spacing=6),
            ft.Row([
                element_icon(weapon["element"]),
                ft.Text(weapon["element"], size=13, color="#C7B789"),
            ], spacing=6),
            ft.Divider(height=1, color="#51432F"),
            *details,
        ], spacing=5),
    )


def armory_view(page, get_root, get_profile_id, profile_controls):
    body = ft.Container(
        padding=16,
        expand=True,
        content=ft.Column(spacing=12, expand=True),
    )
    draft = None
    filters = {name: (set(), set(), set(), set()) for name in ("armory", "targets")}
    active_collection = "armory"
    selected_weapons, known_weapon_types, selected_elements, known_elements = filters[active_collection]
    selection_context = None
    selected_item: tuple[int, Acquisition | TargetedWeapon] | None = None
    current_items = []

    def set_content(controls):
        body.content.controls = [*profile_controls, *controls]

    def update_from_top():
        page.update()

    def filter_button(value, icon, enabled, active, on_click):
        icon.exclude_from_semantics = False
        icon.semantics_label = value
        icon.opacity = 1 if enabled else 0.4
        return ft.Semantics(
            # Flet 0.28's renderer requires this attribute even when false.
            container=False,
            selected=active,
            content=ft.FilledButton(
                content=icon,
                tooltip=value,
                style=ft.ButtonStyle(padding=0),
                disabled=not enabled,
                bgcolor=ft.Colors.YELLOW if active else "#30291F",
                color=CHARCOAL if active else CREAM,
                on_click=lambda _: on_click(value),
            ),
        )

    def collection_tabs():
        return [
            ft.Container(
                expand=True,
                content=ft.Semantics(
                    container=False, selected=active_collection == "armory",
                    content=ft.TextButton(
                        ui_text('button_082'), expand=True,
                        style=ft.ButtonStyle(
                            color=AMBER if active_collection == "armory" else CREAM,
                            bgcolor="#4A3823" if active_collection == "armory" else CHARCOAL,
                        ),
                        on_click=lambda _: select_collection("armory"),
                    ),
                ),
            ),
            ft.Container(
                expand=True,
                content=ft.Semantics(
                    container=False, selected=active_collection == "targets",
                    content=ft.TextButton(
                        ui_text('button_083'), expand=True,
                        style=ft.ButtonStyle(
                            color=AMBER if active_collection == "targets" else CREAM,
                            bgcolor="#4A3823" if active_collection == "targets" else CHARCOAL,
                        ),
                        on_click=lambda _: select_collection("targets"),
                    ),
                ),
            ),
        ]

    def show_collection(profile_name=None, weapons=None, error=None):
        nonlocal selected_item, current_items
        current_items = weapons or []
        if profile_name is None:
            subtitle = ui_text('text_008')
        else:
            subtitle = ui_text('text_009', profile_name=profile_name)

        heading = ft.Row([
            ft.Column([
                ft.Text(ui_text('text_010'), size=24, weight=ft.FontWeight.BOLD, color=CREAM),
                ft.Text(subtitle, size=12, color="#C7B789"),
            ], spacing=2, expand=True),
            ft.FilledButton(
                ui_text('button_001'),
                icon=ft.Icons.ADD,
                bgcolor=AMBER,
                color=CHARCOAL,
                disabled=weapons is None,
                on_click=open_form,
            ),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

        collection = [heading]
        if error is not None:
            collection.append(ft.Row(collection_tabs()))
            collection.append(ft.Text(error, color=ft.Colors.RED_300))
            set_content(collection)
            return

        if weapons is None:
            collection.append(ft.Container(
                height=220,
                border=ft.border.all(1, "#51432F"),
                bgcolor=WALNUT,
                border_radius=8,
                alignment=ft.alignment.center,
                content=ft.Text(
                    ui_text('text_011'),
                    color="#C7B789",
                ),
            ))
            set_content(collection)
            return

        acquired_types = {weapon["weapon"] for weapon in weapons}
        selected_weapons.intersection_update(acquired_types)
        selected_weapons.update(acquired_types - known_weapon_types)
        known_weapon_types.clear()
        known_weapon_types.update(acquired_types)
        acquired_elements = {weapon["element"] for weapon in weapons}
        selected_elements.intersection_update(acquired_elements)
        selected_elements.update(acquired_elements - known_elements)
        known_elements.clear()
        known_elements.update(acquired_elements)
        visible = [
            (index, weapon) for index, weapon in enumerate(weapons)
            if weapon["weapon"] in selected_weapons and weapon["element"] in selected_elements
        ]
        if selected_item is not None and (
            selected_item[0] >= len(weapons)
            or weapons[selected_item[0]] != selected_item[1]
            or selected_item not in visible
        ):
            selected_item = None

        def filter_grid(values, icon_factory, available, selected, on_click, weight):
            return ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Container(
                                content=filter_button(
                                    value, icon_factory(value, size=28),
                                    value in available, value in selected, on_click,
                                ),
                                expand=True,
                            )
                            for value in values[start:start + 2]
                        ],
                        expand=True, spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                    )
                    for start in range(0, len(values), 2)
                ],
                expand=weight, spacing=4,
            )

        weapon_rail = filter_grid(
            WEAPONS, weapon_icon, acquired_types, selected_weapons, select_weapon, 7,
        )
        element_rail = filter_grid(
            [value for pair in zip(ELEMENTS[:5], ELEMENTS[5:]) for value in pair],
            element_icon, acquired_elements, selected_elements, select_element, 5,
        )
        sidebar = ft.Container(
            width=120,
            border=ft.Border(right=ft.BorderSide(1, BRONZE)),
            padding=ft.padding.only(right=8),
            content=ft.Column(
                [weapon_rail, ft.Divider(height=12, thickness=1, color=BRONZE), element_rail],
                spacing=0, expand=True,
            ),
        )

        if selected_item is not None:
            index, weapon = selected_item
            inventory_body = ft.ListView(
                controls=[_weapon_card(
                    weapon["index"] if active_collection == "targets" else index + 1,
                    weapon, target=active_collection == "targets",
                )],
                expand=True,
                build_controls_on_demand=False,
            )
        elif visible:
            preview = ft.Text(ui_text('text_186'), size=12, color="#C7B789")
            highlighted = {"hover": None, "focus": None}

            def preview_item(kind, index, weapon, active):
                if active:
                    highlighted[kind] = (index, weapon)
                elif highlighted[kind] is not None and highlighted[kind][0] == index:
                    highlighted[kind] = None
                current = highlighted["hover"] or highlighted["focus"]
                if current is None:
                    preview.value = ui_text('text_186')
                else:
                    item = current[1]
                    preview.value = ui_join("\n", [
                        ui_text('text_001', **{"weapon['primary']": item["primary"]}),
                        ui_text('text_002', **{"weapon['secondary']": item["secondary"]}),
                    ])
                page.update(preview)

            def grid_item(index, weapon):
                icon = weapon_icon(weapon["weapon"], size=52)
                icon.left = 3
                icon.top = 3
                overlay = ft.Container(
                    content=element_icon(weapon["element"], size=24),
                    width=30, height=30, right=0, bottom=0,
                    padding=3, bgcolor=CHARCOAL, border_radius=15,
                )
                return ft.FilledButton(
                    content=ft.Stack([icon, overlay], width=62, height=62),
                    bgcolor="#30291F",
                    style=ft.ButtonStyle(padding=0, shape=ft.RoundedRectangleBorder(radius=6)),
                    tooltip=ui_join("\n", [
                        ui_text(
                            'text_188' if active_collection == "targets" else 'text_007',
                            number=weapon["index"] if active_collection == "targets" else index + 1,
                        ),
                        ui_text('label_029', weapon=weapon["weapon"], element=weapon["element"]),
                        ui_text('text_001', **{"weapon['primary']": weapon["primary"]}),
                        ui_text('text_002', **{"weapon['secondary']": weapon["secondary"]}),
                    ]),
                    on_click=lambda _: inspect_weapon(index, weapon),
                    on_hover=lambda event: preview_item("hover", index, weapon, event.data == "true"),
                    on_focus=lambda _: preview_item("focus", index, weapon, True),
                    on_blur=lambda _: preview_item("focus", index, weapon, False),
                )

            inventory_body = ft.Column([
                ft.Container(content=preview, height=42),
                ft.GridView(
                    controls=[grid_item(index, weapon) for index, weapon in reversed(visible)],
                    max_extent=96, spacing=8, run_spacing=8,
                    expand=True, build_controls_on_demand=False,
                ),
            ], spacing=8, expand=True)
        else:
            inventory_body = ft.Container(
                expand=True,
                border=ft.border.all(1, "#51432F"),
                border_radius=6,
                alignment=ft.alignment.center,
                bgcolor="#1E1B16",
                content=ft.Text(
                    ui_text('text_012') if weapons else ui_text(
                        'text_187' if active_collection == "targets" else 'text_013'
                    ),
                    color="#C7B789",
                    text_align=ft.TextAlign.CENTER,
                ),
            )

        inventory_header = collection_tabs()
        detail_actions = []
        if selected_item is not None:
            detail_actions.append(ft.TextButton(
                ui_text('button_081'), icon=ft.Icons.ARROW_BACK, on_click=return_to_grid,
            ))
            if active_collection == "armory":
                detail_actions.append(ft.IconButton(
                    ft.Icons.EDIT, tooltip=ui_text('button_086'), on_click=open_edit_form,
                ))
            else:
                detail_actions.append(ft.IconButton(
                    ft.Icons.ADD, tooltip=ui_text('button_085'), on_click=add_target_to_armory,
                ))
            detail_actions.append(ft.IconButton(
                ft.Icons.DELETE_OUTLINE, tooltip=ui_text('button_084'), on_click=confirm_delete,
            ))
        inventory = ft.Container(
            expand=True,
            bgcolor="#232019",
            border=ft.border.all(2, BRONZE),
            border_radius=8,
            padding=12,
            content=ft.Column([
                ft.Row(inventory_header),
                *([ft.Row(detail_actions)] if detail_actions else []),
                ft.Container(
                    expand=True,
                    border=ft.Border(top=ft.BorderSide(4, "#4A3823")),
                    padding=ft.padding.only(top=8),
                    content=inventory_body,
                ),
            ], spacing=6, expand=True),
        )
        collection.append(ft.Row(
            [sidebar, inventory],
            expand=True, spacing=10, vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        ))
        set_content(collection)

    def select_collection(collection):
        nonlocal active_collection, selected_item
        nonlocal selected_weapons, known_weapon_types, selected_elements, known_elements
        if active_collection == collection:
            return
        active_collection = collection
        selected_weapons, known_weapon_types, selected_elements, known_elements = filters[collection]
        selected_item = None
        refresh()
        update_from_top()

    def inspect_weapon(index, weapon):
        nonlocal selected_item
        selected_item = (index, weapon)
        refresh()
        update_from_top()

    def return_to_grid(_):
        nonlocal selected_item
        selected_item = None
        refresh()
        update_from_top()

    def select_weapon(value):
        if value in selected_weapons:
            selected_weapons.remove(value)
        else:
            selected_weapons.add(value)
        refresh()
        update_from_top()

    def select_element(value):
        if value in selected_elements:
            selected_elements.remove(value)
        else:
            selected_elements.add(value)
        refresh()
        update_from_top()

    def refresh():
        nonlocal draft, selection_context, selected_item
        root, profile_id = get_root(), get_profile_id()
        if draft is not None and draft == (root, profile_id):
            return
        draft = None
        if selection_context != (root, profile_id):
            selection_context = (root, profile_id)
            for collection_filters in filters.values():
                for values in collection_filters:
                    values.clear()
            selected_item = None
        if profile_id is None:
            show_collection()
            return
        profile = None
        try:
            profile = ProfileStore(root).get(profile_id)
            weapons = (
                ArmoryStore(root, profile).load() if active_collection == "armory"
                else TargetedWeaponList(profile.output_dir(root), profile.folder).weapons
            )
        except (OSError, ValueError) as ex:
            show_collection(profile.name if profile else None, error=ui_text(
                'error_015' if active_collection == "armory" else 'error_016', ex=ex
            ))
        else:
            show_collection(profile.name, weapons)

    def open_edit_form(_):
        if selected_item is not None and active_collection == "armory":
            open_form(None, editing=(selected_item[0], selected_item[1], current_items.copy()))

    def confirm_delete(_):
        if selected_item is None:
            return
        context = (get_root(), get_profile_id())
        collection = active_collection
        index, item = selected_item
        expected = current_items.copy()
        error = ft.Text(color=ft.Colors.RED_300, visible=False)

        def delete(_):
            nonlocal selected_item
            try:
                if (get_root(), get_profile_id()) != context or active_collection != collection or selected_item != (index, item):
                    raise ValueError(ui_text('error_256'))
                profile = ProfileStore(context[0]).get(context[1])
                if collection == "armory":
                    ArmoryStore(context[0], profile).remove(index, expected)
                else:
                    TargetedWeaponList(profile.output_dir(context[0]), profile.folder).remove(item)
            except (OSError, ValueError) as ex:
                error.value = ui_text('error_257', ex=ex)
                error.visible = True
                page.update()
                return
            selected_item = None
            page.close(dialog)
            refresh()
            update_from_top()

        dialog = ft.AlertDialog(
            modal=True, title=ft.Text(ui_text('button_084')),
            content=ft.Column([
                ft.Text(ui_text('text_189', collection=ui_text(
                    'button_082' if collection == "armory" else 'button_083'
                ))),
                error,
            ], tight=True),
            actions=[
                ft.TextButton(ui_text('button_004'), on_click=lambda _: page.close(dialog)),
                ft.TextButton(ui_text('button_084'), on_click=delete),
            ],
        )
        page.open(dialog)

    def add_target_to_armory(_):
        if selected_item is None or active_collection != "targets":
            return
        root, profile_id = get_root(), get_profile_id()
        target = selected_item[1]
        try:
            profile = ProfileStore(root).get(profile_id)
            targets = TargetedWeaponList(profile.output_dir(root), profile.folder).weapons
            if target not in targets:
                raise ValueError(ui_text('error_256'))
            ArmoryStore(root, profile).add(_acquisition_from_target(target))
        except (OSError, ValueError) as ex:
            page.open(ft.SnackBar(ft.Text(ui_text('error_257', ex=ex)), bgcolor=ft.Colors.RED))
            return
        page.open(ft.SnackBar(ft.Text(ui_text('text_190'))))

    def open_form(_, editing=None):
        nonlocal draft
        root, profile_id = get_root(), get_profile_id()
        if profile_id is None:
            refresh()
            page.update()
            return
        try:
            profile = ProfileStore(root).get(profile_id)
        except (OSError, ValueError):
            refresh()
            page.update()
            return

        context = (root, profile_id)
        draft = context
        error = ft.Text(color=ft.Colors.RED_300, visible=False)
        try:
            targets = TargetedWeaponList(profile.output_dir(root), profile.folder).weapons
            target_error = None
        except (OSError, ValueError) as ex:
            targets = []
            target_error = ui_text('error_016', ex=ex)

        def clear_field_error(event):
            event.control.error_text = None
            error.visible = False
            page.update()

        required = [
            ft.Dropdown(
                label=label,
                value=editing[1][field] if editing else None,
                options=[
                    weapon_option(option) if field == "weapon"
                    else element_option(option) if field == "element"
                    else ft.dropdown.Option(option)
                    for option in options
                ],
                col={"xs": 12, "md": 6},
                on_change=clear_field_error,
            )
            for field, label, options in REQUIRED_FIELDS
        ]

        def infusion_field(slot):
            previous = editing[1]["infusion"][slot - 1] if editing else ""
            if previous and previous not in INFUSION_TYPES:
                return ft.TextField(
                    label=ui_text('label_009', slot=slot), value=previous,
                    expand=True, on_change=clear_field_error,
                )
            return ft.Dropdown(
                label=ui_text('label_009', slot=slot),
                value=previous or None,
                options=([ft.dropdown.Option("", ui_text('text_191'))] if editing else []) + [
                    ft.dropdown.Option(option, _bonus_label(option))
                    for option in INFUSION_TYPES
                ],
                expand=True,
                on_change=clear_field_error,
            )

        infusion_fields = [infusion_field(slot) for slot in range(1, 4)]
        focus_field = ft.Dropdown(
            label=ui_text('label_010'),
            value=editing[1].get("focus") or None if editing else None,
            options=([ft.dropdown.Option("", ui_text('text_191'))] if editing else []) + [
                ft.dropdown.Option(option, _bonus_label(option)) for option in FOCUS_TYPES
            ],
            expand=True,
            on_change=clear_field_error,
        )

        reinforcement_fields = []
        reinforcement_sections = []
        for slot in range(1, 6):
            previous = editing[1]["reinforcement"][slot - 1] if editing else None
            if isinstance(previous, str):
                legacy_field = ft.TextField(
                    label=ui_text('label_011', slot=slot), value=previous,
                    expand=True, on_change=clear_field_error,
                )
                reinforcement_fields.append((legacy_field, None))
                reinforcement_sections.append(ft.Row([legacy_field], spacing=8))
                continue
            type_field = ft.Dropdown(
                label=ui_text('label_011', slot=slot),
                value=previous.get("type") or None if previous else None,
                options=([ft.dropdown.Option("", ui_text('text_191'))] if editing else []) + [
                    ft.dropdown.Option(option, _bonus_label(option)) for option in REINFORCEMENT_TYPES
                ],
                expand=True,
                on_change=clear_field_error,
            )
            rank_field = ft.Dropdown(
                label=ui_text('label_012', slot=slot),
                value=str(previous["rank"]) if previous and previous.get("rank") else None,
                options=([ft.dropdown.Option("", ui_text('text_191'))] if editing else []) + [
                    ft.dropdown.Option(str(rank)) for rank in REINFORCEMENT_RANKS
                ],
                width=100,
                on_change=clear_field_error,
            )
            reinforcement_fields.append((type_field, rank_field))
            reinforcement_sections.append(ft.Row([type_field, rank_field], spacing=8))

        def close_dialog():
            nonlocal draft
            if draft is context:
                draft = None
            page.close(dialog)

        def finish(_):
            close_dialog()
            refresh()
            update_from_top()

        def save(_):
            nonlocal draft
            if save_button.disabled:
                return
            if draft is not context or (get_root(), get_profile_id()) != context:
                close_dialog()
                refresh()
                update_from_top()
                return

            error.visible = False
            missing = []
            for field in required:
                field.error_text = None if field.value else ui_text('text_015')
                if not field.value:
                    missing.append(field.label)

            partial = []
            for index, (type_field, rank_field) in enumerate(reinforcement_fields, 1):
                type_field.error_text = None
                if rank_field is None:
                    continue
                rank_field.error_text = None
                if bool(type_field.value) != bool(rank_field.value):
                    partial.append(str(index))
                    type_field.error_text = ui_text('text_016')
                    rank_field.error_text = ui_text('text_016')

            if missing:
                error.value = ui_text('text_017', **{"', '.join(missing)": ', '.join(missing)})
            elif partial:
                error.value = (
                    ui_text('text_018', **{"', '.join(partial)": ', '.join(partial)})
                )
            else:
                save_button.disabled = True
                try:
                    reinforcements = [
                        type_field.value or "" if rank_field is None else {
                            "type": type_field.value or "",
                            "rank": int(rank_field.value) if rank_field.value else "",
                        }
                        for type_field, rank_field in reinforcement_fields
                    ]
                    entry = {
                        "weapon": required[0].value or "",
                        "element": required[1].value or "",
                        "primary": required[2].value or "",
                        "secondary": required[3].value or "",
                        "infusion": [field.value or "" for field in infusion_fields],
                        "reinforcement": reinforcements,
                    }
                    if not editing or "focus" in editing[1] or focus_field.value:
                        entry["focus"] = focus_field.value or ""
                    if editing:
                        if active_collection != "armory" or selected_item != (editing[0], editing[1]):
                            raise ValueError(ui_text('error_256'))
                        ArmoryStore(root, profile).replace(editing[0], editing[2], entry)
                    else:
                        ArmoryStore(root, profile).add(entry)
                except (OSError, ValueError) as ex:
                    error.value = ui_text('error_017', ex=ex)
                else:
                    if draft is context and (get_root(), get_profile_id()) == context:
                        draft = None
                        page.close(dialog)
                        refresh()
                        update_from_top()
                    return
                finally:
                    save_button.disabled = False

            error.visible = True
            page.update()

        save_button = ft.FilledButton(
            ui_text('button_003'),
            icon=ft.Icons.CHECK,
            bgcolor=AMBER,
            color=CHARCOAL,
            on_click=save,
        )
        cancel_button = ft.TextButton(ui_text('button_004'), on_click=finish)
        quick_add_button = ft.FilledButton(
            ui_text('button_005'),
            icon=ft.Icons.ADD,
            bgcolor=AMBER,
            color=CHARCOAL,
            disabled=True,
        )
        quick_add_button_mode = ft.TextButton(
            ui_text('button_006'),
            icon=ft.Icons.FLASH_ON,
        )
        back_button = ft.TextButton(ui_text('button_007'))
        quick_error = ft.Text(color=ft.Colors.RED_300, visible=False, size=12)
        target_group = ft.RadioGroup(
            value=None,
            content=ft.Column(
                controls=[
                    ft.Row(
                        [
                            *scope_icons(target["weapon"], target["element"]),
                            ft.Radio(
                                value=str(index),
                                label=ui_text('label_013', **{"target['weapon']": target['weapon']}, **{"target['element']": target['element']}, **{"target['index']": target['index']}, **{"target['primary']": target['primary']}, **{"target['secondary']": target['secondary']}),
                                active_color=AMBER,
                                expand=True,
                            ),
                        ],
                        spacing=6,
                    )
                    for index, target in enumerate(targets)
                ],
                spacing=2,
            ),
        )

        details = ft.Column([
            ft.Text(
                target_error or ui_text('text_019'),
                size=12,
                color=ft.Colors.RED_300 if target_error else "#C7B789",
            ),
            _section_label(ui_text('label_014')),
            ft.ResponsiveRow([required[0]]),
            ft.Divider(height=1, color="#51432F"),
            _section_label(ui_text('label_015')),
            ft.Row(infusion_fields, spacing=8),
            ft.Divider(height=1, color="#51432F"),
            _section_label(ui_text('label_016')),
            ft.ResponsiveRow([required[1], focus_field]),
            ft.Divider(height=1, color="#51432F"),
            _section_label(ui_text('label_017')),
            ft.ResponsiveRow([required[2], required[3]]),
            ft.Divider(height=1, color="#51432F"),
            _section_label(ui_text('label_018')),
            *reinforcement_sections,
            error,
        ], spacing=8)

        scroll = ft.ListView(
            controls=[details],
            height=560,
            padding=4,
            build_controls_on_demand=False,
        )
        if target_error:
            quick_controls = [
                ft.Container(
                    padding=12,
                    bgcolor="#241B17",
                    border=ft.border.all(1, "#8B4A3C"),
                    content=ft.Text(target_error, color=ft.Colors.RED_300, size=13),
                ),
            ]
        elif not targets:
            quick_controls = [
                ft.Container(
                    height=140,
                    alignment=ft.alignment.center,
                    bgcolor="#211D17",
                    border=ft.border.all(1, "#51432F"),
                    content=ft.Text(
                        ui_text('text_020'),
                        color="#C7B789",
                        text_align=ft.TextAlign.CENTER,
                    ),
                ),
            ]
        else:
            quick_controls = [
                _section_label(ui_text('label_019')),
                ft.Text(
                    ui_text('text_021'),
                    size=12,
                    color="#C7B789",
                ),
                ft.Container(
                    height=400,
                    border=ft.border.all(1, "#51432F"),
                    border_radius=4,
                    padding=6,
                    content=ft.ListView(
                        controls=[target_group],
                        height=388,
                        padding=4,
                        build_controls_on_demand=False,
                    ),
                ),
            ]
        quick_panel = ft.Column(
            controls=[
                ft.Row([back_button], alignment=ft.MainAxisAlignment.END),
                *quick_controls,
                quick_error,
            ],
            spacing=8,
            tight=True,
        )

        def show_targeted(_):
            dialog.content = ft.Container(width=560, content=quick_panel)
            dialog.actions = [cancel_button, back_button, quick_add_button]
            page.update()

        def show_manual(_):
            dialog.content = ft.Container(width=560, content=scroll)
            dialog.actions = [cancel_button, quick_add_button_mode, save_button]
            page.update()

        def select_target(_):
            quick_add_button.disabled = not bool(target_group.value)
            quick_error.visible = False
            page.update()

        def quick_add(_):
            nonlocal draft
            if quick_add_button.disabled:
                return
            if draft is not context or (get_root(), get_profile_id()) != context:
                close_dialog()
                refresh()
                update_from_top()
                return

            try:
                target = targets[int(target_group.value)]
            except (TypeError, ValueError, IndexError):
                quick_error.value = ui_text('text_022')
                quick_error.visible = True
                page.update()
                return

            quick_add_button.disabled = True
            quick_error.visible = False
            try:
                ArmoryStore(root, profile).add(_acquisition_from_target(target))
            except (OSError, ValueError) as ex:
                quick_error.value = ui_text('error_018', ex=ex)
                quick_error.visible = True
                quick_add_button.disabled = False
                page.update()
                return

            if draft is context and (get_root(), get_profile_id()) == context:
                draft = None
                page.close(dialog)
                refresh()
                update_from_top()
            else:
                close_dialog()
                refresh()
                update_from_top()

        quick_add_button.on_click = quick_add
        quick_add_button_mode.on_click = show_targeted
        back_button.on_click = show_manual
        target_group.on_change = select_target
        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=CHARCOAL,
            title=ft.Text(ui_text('button_086' if editing else 'button_001'), color=CREAM, weight=ft.FontWeight.BOLD),
            content=ft.Container(width=560, content=scroll),
            actions=[cancel_button, *([] if editing else [quick_add_button_mode]), save_button],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.open(dialog)

    refresh()
    return ft.View(
        "/armory",
        [
            ft.AppBar(
                title=ft.Text(ui_text('text_010')),
                center_title=True,
                bgcolor="surfaceVariant",
                leading=ft.IconButton(
                    ft.Icons.ARROW_BACK,
                    tooltip=ui_text('tooltip_001'),
                    on_click=lambda _: page.go("/"),
                ),
            ),
            body,
        ],
        padding=0,
    ), refresh
