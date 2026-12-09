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
from .config import WEAPONS
from .profiles import ProfileStore
from .targeted_weapons import TargetedWeaponList
from .ui_strings import ui_join, ui_text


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


def _weapon_card(number: int, weapon: Acquisition):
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

    infusions = weapon["infusion"]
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
    for slot, value in enumerate(weapon["reinforcement"], 1):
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
            ft.Text(ui_text('text_007', number=number), color=AMBER, size=12),
            ft.Text(weapon["weapon"], size=18, weight=ft.FontWeight.BOLD, color=CREAM),
            ft.Text(weapon["element"], size=13, color="#C7B789"),
            ft.Divider(height=1, color="#51432F"),
            *details,
        ], spacing=5),
    )


def armory_view(page, get_root, get_profile_id, profile_controls):
    body = ft.ListView(
        padding=16,
        spacing=12,
        expand=True,
        build_controls_on_demand=False,
    )
    draft = None
    selected_weapon = {"value": "All"}

    def set_content(controls):
        body.controls = [*profile_controls, *controls]

    def update_from_top():
        page.update()
        if body.page is not None:
            body.scroll_to(offset=0)

    def show_collection(profile_name=None, weapons=None, error=None):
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
        if selected_weapon["value"] != "All" and selected_weapon["value"] not in acquired_types:
            selected_weapon["value"] = "All"
        visible = (
            weapons
            if selected_weapon["value"] == "All"
            else [weapon for weapon in weapons if weapon["weapon"] == selected_weapon["value"]]
        )

        rail_buttons = []
        for weapon_type in ["All", *WEAPONS]:
            enabled = weapon_type == "All" or weapon_type in acquired_types
            active = selected_weapon["value"] == weapon_type
            rail_buttons.append(ft.FilledButton(
                ui_text('button_002') if weapon_type == "All" else weapon_type,
                width=150,
                height=42,
                disabled=not enabled,
                bgcolor=AMBER if active else "#30291F",
                color=CHARCOAL if active else CREAM,
                on_click=lambda _, value=weapon_type: select_weapon(value),
            ))

        rail = ft.Container(
            width=162,
            border=ft.Border(left=ft.BorderSide(1, BRONZE)),
            padding=ft.padding.only(left=12, top=2, right=0, bottom=2),
            content=ft.ListView(
                controls=rail_buttons,
                spacing=6,
                height=610,
                build_controls_on_demand=False,
            ),
        )

        if visible:
            inventory_controls = [
                _weapon_card(number, visible[number - 1])
                for number in range(len(visible), 0, -1)
            ]
        else:
            inventory_controls = [ft.Container(
                height=180,
                border=ft.border.all(1, "#51432F"),
                border_radius=6,
                alignment=ft.alignment.center,
                bgcolor="#1E1B16",
                content=ft.Text(
                    ui_text('text_012')
                    if selected_weapon["value"] != "All"
                    else ui_text('text_013'),
                    color="#C7B789",
                    text_align=ft.TextAlign.CENTER,
                ),
            )]

        inventory = ft.Container(
            expand=True,
            bgcolor="#232019",
            border=ft.border.all(2, BRONZE),
            border_radius=8,
            padding=12,
            content=ft.Column([
                ft.Row([
                    ft.Icon(ft.Icons.INVENTORY_2_OUTLINED, color=AMBER),
                    ft.Text(ui_text('text_014'), size=14, weight=ft.FontWeight.BOLD, color=CREAM),
                ]),
                ft.Container(
                    border=ft.Border(top=ft.BorderSide(4, "#4A3823")),
                    padding=ft.padding.only(top=8),
                    content=ft.ListView(
                        controls=inventory_controls,
                        spacing=10,
                        height=555,
                        build_controls_on_demand=False,
                    ),
                ),
            ], spacing=6),
        )
        collection.append(ft.Row([inventory, rail], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START))
        set_content(collection)

    def select_weapon(value):
        selected_weapon["value"] = value
        refresh()
        update_from_top()

    def refresh():
        nonlocal draft
        root, profile_id = get_root(), get_profile_id()
        if draft is not None and draft == (root, profile_id):
            return
        draft = None
        if profile_id is None:
            show_collection()
            return
        profile = None
        try:
            profile = ProfileStore(root).get(profile_id)
            weapons = ArmoryStore(root, profile).load()
        except (OSError, ValueError) as ex:
            show_collection(profile.name if profile else None, error=ui_text('error_015', ex=ex))
        else:
            show_collection(profile.name, weapons)

    def open_form(_):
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
                options=[ft.dropdown.Option(option) for option in options],
                col={"xs": 12, "md": 6},
                on_change=clear_field_error,
            )
            for _, label, options in REQUIRED_FIELDS
        ]

        infusion_fields = [
            ft.Dropdown(
                label=ui_text('label_009', slot=slot),
                options=[ft.dropdown.Option(option, _bonus_label(option)) for option in INFUSION_TYPES],
                expand=True,
                on_change=clear_field_error,
            )
            for slot in range(1, 4)
        ]
        focus_field = ft.Dropdown(
            label=ui_text('label_010'),
            options=[ft.dropdown.Option(option, _bonus_label(option)) for option in FOCUS_TYPES],
            expand=True,
            on_change=clear_field_error,
        )

        reinforcement_fields = []
        reinforcement_sections = []
        for slot in range(1, 6):
            type_field = ft.Dropdown(
                label=ui_text('label_011', slot=slot),
                options=[ft.dropdown.Option(option, _bonus_label(option)) for option in REINFORCEMENT_TYPES],
                expand=True,
                on_change=clear_field_error,
            )
            rank_field = ft.Dropdown(
                label=ui_text('label_012', slot=slot),
                options=[ft.dropdown.Option(str(rank)) for rank in REINFORCEMENT_RANKS],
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
                        {
                            "type": type_field.value or "",
                            "rank": int(rank_field.value) if rank_field.value else "",
                        }
                        for type_field, rank_field in reinforcement_fields
                    ]
                    acquisitions = ArmoryStore(root, profile).add({
                        "weapon": required[0].value or "",
                        "element": required[1].value or "",
                        "primary": required[2].value or "",
                        "secondary": required[3].value or "",
                        "infusion": [field.value or "" for field in infusion_fields],
                        "reinforcement": reinforcements,
                        "focus": focus_field.value or "",
                    })
                except (OSError, ValueError) as ex:
                    error.value = ui_text('error_017', ex=ex)
                else:
                    if draft is context and (get_root(), get_profile_id()) == context:
                        draft = None
                        page.close(dialog)
                        show_collection(profile.name, acquisitions)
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
                    ft.Radio(
                        value=str(index),
                        label=(
                            ui_text('label_013', **{"target['weapon']": target['weapon']}, **{"target['element']": target['element']}, **{"target['index']": target['index']}, **{"target['primary']": target['primary']}, **{"target['secondary']": target['secondary']})
                        ),
                        active_color=AMBER,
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
                acquisitions = ArmoryStore(root, profile).add({
                    "weapon": target["weapon"],
                    "element": target["element"],
                    "primary": target["primary"],
                    "secondary": target["secondary"],
                    "infusion": ["", "", ""],
                    "focus": "",
                    "reinforcement": [{"type": "", "rank": ""} for _ in range(5)],
                })
            except (OSError, ValueError) as ex:
                quick_error.value = ui_text('error_018', ex=ex)
                quick_error.visible = True
                quick_add_button.disabled = False
                page.update()
                return

            if draft is context and (get_root(), get_profile_id()) == context:
                draft = None
                page.close(dialog)
                show_collection(profile.name, acquisitions)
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
            title=ft.Text(ui_text('button_001'), color=CREAM, weight=ft.FontWeight.BOLD),
            content=ft.Container(width=560, content=scroll),
            actions=[cancel_button, quick_add_button_mode, save_button],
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
