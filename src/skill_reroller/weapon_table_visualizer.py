from bisect import bisect_left
from math import ceil
import re
from threading import Lock
from pathlib import Path
from typing import Callable

import flet as ft
import flet.canvas as cv

from .profiles import ProfileStore
from .config import ELEMENTS, WEAPONS
from .scope_icons import element_icon, weapon_icon
from .table_manager import TableManager
from .targeted_weapons import TargetedWeaponList
from .weapon_results import SkillResult, WeaponResults
from .ui_strings import ui_join, ui_text


PAGE_SIZE = 25
INDEX_WIDTH = 100
WEAPON_RAIL_WIDTH = 120
TABLE_WIDTH = 72
HEADER_HEIGHT = 22
GRID_HEADER_HEIGHT = HEADER_HEIGHT * 2
ROW_HEIGHT = 66
VIEWPORT_HEIGHT = 560
BRONZE = "#80633A"


def weapon_table_visualizer_view(
    page: ft.Page,
    output_root: Callable[[], Path],
    profile_id: Callable[[], str | None],
    show_error: Callable[[str], None],
    shared_profile_controls,
    add_targeted_weapon: Callable[[Path, str, str, str, str, SkillResult], None] | None = None,
) -> tuple[ft.View, Callable[[], None]]:
    """Build a read-only table view from the selected profile's weapon JSON."""
    state = {
        "data": None, "tables": [], "selected": set(), "weapons": set(), "elements": set(),
        "saved": None, "jump": None, "start": 0,
    }
    targets = {}
    highlighted = set()

    def load_highlights(root, code):
        return {
            (f"{target['weapon']}_{target['element']}", target["index"],
             target["sha256"], target["primary"], target["secondary"])
            for target in TargetedWeaponList(root, code).weapons
        }
    saved_count = ft.Text(
        ui_text('text_148'),
        size=20,
        weight=ft.FontWeight.BOLD,
        color=ft.Colors.AMBER,
    )
    saved_note = ft.Text("", color=ft.Colors.GREY_400, expand=True)
    status = ft.Text("", color=ft.Colors.RED_300, visible=False)
    weapon_rail = ft.Column(spacing=2, expand=7)
    element_rail = ft.Column(spacing=2, expand=5)
    layout_size = {"width": None, "height": VIEWPORT_HEIGHT, "rail_width": WEAPON_RAIL_WIDTH}
    table_body = ft.Column(spacing=0, tight=True)
    pan = {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}
    table_layer = ft.Container(content=table_body, left=0, top=0)
    header_body = ft.Row(spacing=0, tight=True)
    index_body = ft.Column(spacing=0, tight=True)
    frozen_color = ft.Colors.SURFACE_CONTAINER_HIGHEST
    header_layer = ft.Container(content=header_body, left=0, top=0, bgcolor=frozen_color)
    index_layer = ft.Container(content=index_body, left=0, top=0, bgcolor=frozen_color)
    corner_layer = ft.Container(left=0, top=0, bgcolor=frozen_color)
    column_window = None
    row_window = None
    visible_indices = []
    pan_lock = Lock()
    body_viewport = ft.Stack([table_layer], clip_behavior=ft.ClipBehavior.HARD_EDGE)
    header_viewport = ft.Stack([header_layer], clip_behavior=ft.ClipBehavior.HARD_EDGE)
    index_viewport = ft.Stack([index_layer], clip_behavior=ft.ClipBehavior.HARD_EDGE)

    def viewport_width():
        if layout_size["width"] is not None:
            return max(1, layout_size["width"] - layout_size["rail_width"] - 10 - INDEX_WIDTH - 2)
        width = page.width
        if not isinstance(width, (int, float)) or width <= 0:
            width = 720
        return max(1, width - 42 - WEAPON_RAIL_WIDTH - 10 - INDEX_WIDTH)

    def viewport_height():
        return max(1, layout_size["height"] - GRID_HEADER_HEIGHT - 2)

    def set_pan(x, y):
        pan["x"] = max(min(x, 0.0), -max(0.0, pan["width"] - viewport_width()))
        pan["y"] = max(min(y, 0.0), -max(0.0, pan["height"] - viewport_height()))
        rebuild_visible_columns()
        first = column_window[0] if column_window else 0
        first_row = row_window[0] if row_window else 0
        table_layer.left = pan["x"] + first * TABLE_WIDTH
        table_layer.top = pan["y"] + first_row * ROW_HEIGHT
        header_layer.left = table_layer.left
        index_layer.top = table_layer.top

    def on_pan(event):
        with pan_lock:
            set_pan(pan["x"] + (event.delta_x or 0), pan["y"] + (event.delta_y or 0))
            page.update(table_layer, header_layer, index_layer)

    def on_scroll(event):
        if not state["selected"]:
            return
        with pan_lock:
            set_pan(
                pan["x"] - (event.scroll_delta_x or 0),
                pan["y"] - (event.scroll_delta_y or 0),
            )
            page.update(table_layer, header_layer, index_layer)

    def reset_pan(_=None):
        set_pan(0, 0)
        page.update()

    table_scroll = ft.GestureDetector(
        content=ft.Stack(
            [
                ft.Container(body_viewport, left=INDEX_WIDTH, top=GRID_HEADER_HEIGHT, right=0, bottom=0),
                ft.Container(index_viewport, left=0, top=GRID_HEADER_HEIGHT, width=INDEX_WIDTH, bottom=0,
                             bgcolor=frozen_color),
                ft.Container(header_viewport, left=INDEX_WIDTH, top=0, right=0, height=HEADER_HEIGHT * 2,
                             bgcolor=frozen_color),
                corner_layer,
            ],
            clip_behavior=ft.ClipBehavior.HARD_EDGE, height=VIEWPORT_HEIGHT,
        ),
        on_pan_update=on_pan,
        on_scroll=on_scroll,
        drag_interval=50,
        mouse_cursor=ft.MouseCursor.MOVE,
    )
    page_label = ft.Text("")
    jump_input = ft.TextField(
        label=ui_text('label_043'),
        hint_text=ui_text('hint_002'),
        keyboard_type=ft.KeyboardType.NUMBER,
        width=125,
        dense=True,
    )
    previous_button = ft.OutlinedButton(ui_text('button_061'))
    next_button = ft.OutlinedButton(ui_text('button_062'))

    def current_saved_iterator(root, code):
        profile = next(
            (p for p in ProfileStore(root.parent).profiles if p.folder == code), None,
        )
        if profile is None:
            raise ValueError(ui_text('error_234', code=code))
        return profile.current_confirmed_count

    def reject_if_not_ahead(root, code, record):
        try:
            saved = current_saved_iterator(root, code)
        except (OSError, ValueError) as ex:
            show_error(ui_text('error_235', ex=ex))
            return True
        if record["index"] <= saved:
            show_error(
                ui_text('error_236', **{"record['index']": record['index']}, saved=saved, **{'saved + 1': saved + 1})
            )
            return True
        return False

    def confirm_target(snapshot):
        root, code, weapon, element, key, record = snapshot
        if reject_if_not_ahead(root, code, record):
            return

        def confirm(_):
            page.close(dialog)
            if reject_if_not_ahead(root, code, record):
                return
            add_targeted_weapon(root, code, weapon, element, key, record)
            if Path(output_root()) == root.parent and profile_id() is not None:
                try:
                    profile = ProfileStore(root.parent).get(profile_id())
                    if profile.folder == code:
                        updated = load_highlights(root, code)
                        highlighted.clear()
                        highlighted.update(updated)
                        render(preserve_pan=True)
                        page.update()
                except (OSError, ValueError) as ex:
                    show_error(ui_text('error_237', ex=ex))

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text('title_015')),
            content=ft.Text(
                ui_text('text_149', code=code, weapon=weapon, element=element, **{"record['index']": record['index']}, **{"record['primary']": record['primary']}, **{"record['secondary']": record['secondary']})
            ),
            actions=[
                ft.TextButton(ui_text('button_063'), on_click=lambda _: page.close(dialog)),
                ft.ElevatedButton(ui_text('button_064'), on_click=confirm),
            ],
        )
        page.open(dialog)

    def selected_indices():
        data = state["data"]
        if data is None or not state["selected"]:
            return []
        indices = {
            index for index, row in data.data.items()
            if any(row.get(name) for name in state["selected"])
        }
        indices.add(state["saved"])
        if state["jump"] is not None:
            indices.add(state["jump"])
        return sorted(indices)

    def page_start(indices, position):
        middle = bisect_left(indices, position)
        return max(0, min(middle - PAGE_SIZE // 2, max(0, len(indices) - PAGE_SIZE)))

    def make_cell(text, width, header=False, emphasized=False, height=None, bold=False):
        return ft.Container(
            content=ft.Text(
                text,
                size=12 if header else 13,
                weight=ft.FontWeight.BOLD if header or emphasized or bold else ft.FontWeight.NORMAL,
                color=ft.Colors.BLACK if emphasized else (ft.Colors.AMBER if header else None),
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                tooltip=text if text != "Unknown" else ui_text('tooltip_047'),
            ),
            width=width,
            height=height,
            padding=ft.padding.symmetric(horizontal=10, vertical=8),
            border=ft.border.all(0.5, ft.Colors.GREY_700),
            alignment=ft.alignment.center_left if height else None,
        )

    def scope_image(weapon, element, index=None, targeted=False, compact=False):
        size = 40 if compact else 60
        icon = weapon_icon(weapon, size=28 if compact else 42)
        icon.left, icon.top = 1, 2
        overlay = ft.Container(
            content=element_icon(element, size=16 if compact else 23),
            width=22 if compact else 29, height=22 if compact else 29, right=0, bottom=0,
            padding=3, bgcolor="#181713", border_radius=15,
        )
        controls = [icon, overlay]
        if index is not None:
            controls.append(ft.Container(
                content=ft.Text(str(index), size=11, weight=ft.FontWeight.BOLD,
                                color=ft.Colors.BLACK if targeted else ft.Colors.WHITE),
                right=0, top=0, padding=2,
                bgcolor=None if targeted else "#181713",
                border_radius=4,
            ))
        return ft.Stack(controls, width=size, height=size)

    def make_table_header(name):
        weapon, element = name.split("_", 1)
        return ft.Container(
            content=ft.Semantics(
                container=False, label=ui_text('label_029', weapon=weapon, element=element),
                content=scope_image(weapon, element, compact=True),
            ),
            tooltip=ui_text('label_029', weapon=weapon, element=element),
            width=TABLE_WIDTH, height=HEADER_HEIGHT * 2,
            border=ft.border.all(0.5, ft.Colors.GREY_700),
            alignment=ft.alignment.center,
        )

    def make_result_cell(name, index, record, targeted):
        if record is None:
            return make_cell("Unknown", TABLE_WIDTH, height=ROW_HEIGHT)
        weapon, element = name.split("_", 1)
        skills = ui_join("\n", [
            ui_text('text_001', **{"weapon['primary']": record["primary"]}),
            ui_text('text_002', **{"weapon['secondary']": record["secondary"]}),
        ])
        details = ui_join("\n", [
            ui_text('label_029', weapon=weapon, element=element),
            ui_text('text_192', index=index),
            skills,
        ])

        return ft.Container(
            content=ft.Semantics(container=False, label=details,
                                 content=scope_image(weapon, element, index, targeted)),
            width=TABLE_WIDTH, height=ROW_HEIGHT,
            border=ft.border.all(0.5, ft.Colors.GREY_700),
            alignment=ft.alignment.center,
            bgcolor=ft.Colors.YELLOW if targeted else None,
            tooltip=details,
        )

    def make_row(cells, saved=False):
        return ft.Container(
            content=ft.Row(controls=cells, spacing=0, tight=True),
            bgcolor=ft.Colors.with_opacity(0.30, ft.Colors.AMBER) if saved else None,
            border=ft.border.all(1.5, ft.Colors.AMBER) if saved else None,
            height=ROW_HEIGHT,
        )

    def rebuild_visible_columns():
        nonlocal column_window, row_window
        selected = [name for name in state["tables"] if name in state["selected"]]
        first = max(0, min(len(selected) - 1, int(-pan["x"] // TABLE_WIDTH) - 1))
        last = min(len(selected), ceil((-pan["x"] + viewport_width()) / TABLE_WIDTH) + 1)
        window = (first, last)
        first_row = max(0, int(-pan["y"] // ROW_HEIGHT) - 1)
        last_row = min(len(visible_indices), ceil(
            (-pan["y"] + viewport_height()) / ROW_HEIGHT
        ) + 1)
        rows = (first_row, last_row)
        if window == column_window and rows == row_window:
            return
        column_window = window
        row_window = rows
        table_body.controls.clear()
        index_body.controls.clear()
        header_body.controls = [make_table_header(name) for name in selected[first:last]]
        table_body.width = (last - first) * TABLE_WIDTH
        for index in visible_indices[first_row:last_row]:
            saved = index == state["saved"]
            index_body.controls.append(make_row([make_cell(
                ui_text('text_151', index=index) if saved else str(index), INDEX_WIDTH,
                emphasized=saved, height=ROW_HEIGHT, bold=True,
            )], saved=saved))
            values = []
            for name in selected[first:last]:
                target = targets.get((name, index))
                record = target[-1] if target is not None else None
                targeted = record is not None and (
                    name, index, record["sha256"], record["primary"], record["secondary"],
                ) in highlighted
                cell = make_result_cell(name, index, record, targeted)
                if target is not None and add_targeted_weapon is not None:
                    cell = ft.GestureDetector(
                        content=cell,
                        on_secondary_tap=lambda _, snapshot=target: confirm_target(snapshot),
                        mouse_cursor=ft.MouseCursor.CLICK,
                    )
                values.append(cell)
            table_body.controls.append(make_row(values, saved=saved))

    def rebuild_selector():
        scopes = [name.split("_", 1) for name in state["tables"]]
        available_weapons = {weapon for weapon, _ in scopes}
        available_elements = {element for _, element in scopes}

        def filter_button(value, icon, enabled, active, category, width, height):
            icon.exclude_from_semantics = False
            icon.semantics_label = value
            icon.opacity = 1 if enabled else 0.4
            return ft.Semantics(
                container=False, selected=active,
                content=ft.FilledButton(
                    content=icon, tooltip=value, width=width,
                    height=height,
                    style=ft.ButtonStyle(padding=0),
                    disabled=not enabled, bgcolor=ft.Colors.YELLOW if active else "#30291F",
                    on_click=lambda _: toggle_filter(category, value),
                ),
            )

        total_height = max(1, layout_size["height"])
        divider_height = 1
        available_height = max(1, total_height - divider_height)
        weapon_section_height = available_height * 7 / 12
        element_section_height = available_height * 5 / 12
        weapon_button_height = max(1, (weapon_section_height - 6 * 2) / 7)
        element_button_height = max(1, (element_section_height - 4 * 2) / 5)
        weapon_buttons = [
            filter_button(
                weapon, weapon_icon(weapon, size=min(33.6, weapon_button_height)),
                weapon in available_weapons, weapon in state["weapons"],
                "weapons", 52, weapon_button_height,
            )
            for weapon in WEAPONS
        ]
        layout_size["rail_width"] = WEAPON_RAIL_WIDTH
        weapon_panel.width = layout_size["rail_width"]
        weapon_rail.controls = [
            ft.Row(weapon_buttons[start:start + 2], spacing=4)
            for start in range(0, len(weapon_buttons), 2)
        ]
        element_pairs = [
            value for pair in zip(ELEMENTS[:5], ELEMENTS[5:])
            for value in pair
        ]
        element_rail.controls = [
            ft.Row(
                [
                    ft.Container(
                        content=filter_button(
                            element, element_icon(element, size=min(40.8, element_button_height)),
                            element in available_elements, element in state["elements"],
                            "elements", 52, element_button_height,
                        ),
                        expand=True,
                    )
                    for element in element_pairs[start:start + 2]
                ],
                spacing=4,
                height=element_button_height,
            )
            for start in range(0, len(element_pairs), 2)
        ]

    def render(position=None, preserve_pan=False):
        nonlocal column_window, row_window, visible_indices
        status.visible = False
        column_window = None
        row_window = None
        visible_indices = []
        table_body.controls.clear()
        header_body.controls.clear()
        index_body.controls.clear()
        corner_layer.content = make_cell(
            ui_text('label_043'), INDEX_WIDTH, header=True, height=GRID_HEADER_HEIGHT,
        )
        for layer in (header_layer, index_layer):
            layer.visible = False
        data = state["data"]
        if data is None:
            return
        if not state["selected"]:
            status.visible = False
            status.value = ui_text('status_050')
            page_label.value = ui_text('label_044')
            previous_button.disabled = True
            next_button.disabled = True
            return

        indices = selected_indices()
        start = min(state["start"], max(0, len(indices) - PAGE_SIZE))
        state["start"] = start
        visible = indices[start:start + PAGE_SIZE]
        visible_indices = visible
        selected = [name for name in state["tables"] if name in state["selected"]]
        for layer in (header_layer, index_layer, corner_layer):
            layer.visible = True
        pan["width"] = TABLE_WIDTH * len(selected)
        pan["height"] = ROW_HEIGHT * len(visible)
        y = pan["y"] if preserve_pan else 0
        if position in visible:
            y = -(visible.index(position) * ROW_HEIGHT - (viewport_height() - ROW_HEIGHT) / 2)
        set_pan(pan["x"], y)

        end = start + len(visible)
        page_label.value = ui_text('label_045', **{'start + 1': start + 1}, end=end, **{'len(indices)': len(indices)})
        previous_button.disabled = start == 0
        next_button.disabled = end >= len(indices)
        status.value = (
            ui_text('status_051', **{'len(visible)': len(visible)})
        )

    def update_selection():
        state["selected"] = {
            name for name in state["tables"]
            if (parts := name.split("_", 1))[0] in state["weapons"] and parts[1] in state["elements"]
        }

    def toggle_filter(category, value):
        selected = state[category]
        if value in selected:
            selected.remove(value)
        else:
            selected.add(value)
        update_selection()
        state["start"] = page_start(selected_indices(), state["saved"]) if state["selected"] else 0
        rebuild_selector()
        render(state["saved"])
        page.update()

    def select_all(_):
        state["weapons"] = {name.split("_", 1)[0] for name in state["tables"]}
        state["elements"] = {name.split("_", 1)[1] for name in state["tables"]}
        update_selection()
        state["jump"] = None
        state["start"] = page_start(selected_indices(), state["saved"])
        rebuild_selector()
        render(state["saved"])
        page.update()

    def clear_all(_):
        state["weapons"].clear()
        state["elements"].clear()
        update_selection()
        state["jump"] = None
        state["start"] = 0
        rebuild_selector()
        render(state["saved"])
        page.update()

    def go_to_saved(_):
        if state["data"] is None or not state["selected"]:
            return
        state["jump"] = None
        state["start"] = page_start(selected_indices(), state["saved"])
        render(state["saved"])
        page.update()

    def jump_to_iterator(_):
        value = (jump_input.value or "").strip()
        if not re.fullmatch(r"[0-9]+", value):
            status.visible = True
            status.value = ui_text('status_052')
            page.update()
            return
        if state["data"] is None:
            status.visible = True
            status.value = ui_text('status_053')
            page.update()
            return
        if not state["selected"]:
            status.visible = True
            status.value = ui_text('status_054')
            page.update()
            return
        try:
            state["jump"] = int(value)
        except ValueError:
            status.visible = True
            status.value = ui_text('status_055')
            page.update()
            return
        state["start"] = page_start(selected_indices(), state["jump"])
        status.visible = False
        render(state["jump"])
        status.value = (
            ui_text('status_056', **{"state['jump']": state['jump']})
        )
        page.update()

    def shift_page(delta):
        indices = selected_indices()
        if not indices:
            return
        state["start"] = max(
            0, min(state["start"] + delta * PAGE_SIZE, max(0, len(indices) - PAGE_SIZE)),
        )
        render()
        page.update()

    previous_button.on_click = lambda _: shift_page(-1)
    next_button.on_click = lambda _: shift_page(1)

    def reload_profile():
        status.visible = False
        targets.clear()
        highlighted.clear()
        state.update(data=None, tables=[], selected=set(), weapons=set(), elements=set(),
                     saved=None, jump=None, start=0)
        rebuild_selector()
        render()
        previous_button.disabled = next_button.disabled = True
        current_profile = profile_id()
        if current_profile is None:
            saved_count.value = "GP: —"
            saved_note.value = ""
            status.value = ui_text('status_057')
            status.visible = True
            page_label.value = "No profile selected"
            previous_button.disabled = next_button.disabled = True
            page.update()
            return
        try:
            root = Path(output_root())
            profile = ProfileStore(root).get(current_profile)
            folder = profile.output_dir(root)
            data = TableManager(folder, load_existing=False)
            highlighted.update(load_highlights(profile.output_dir(root), profile.folder))
            for weapon in WEAPONS:
                for element in ELEMENTS:
                    results = WeaponResults(folder, profile.folder, weapon, element)
                    if not results.records:
                        continue
                    name = f"{weapon}_{element}"
                    data.headers.append(name)
                    for key, record in results.records.items():
                        data.data.setdefault(record["index"], {})[name] = (
                            f"{record['primary']}+{record['secondary']}"
                        )
                        targets[(name, record["index"])] = (
                            folder, profile.folder, weapon, element, key, record,
                        )
        except (OSError, ValueError, TypeError) as ex:
            targets.clear()
            saved_count.value = ui_text('text_153')
            saved_note.value = ""
            status.value = ui_text('error_238', ex=ex)
            status.visible = True
            page_label.value = ui_text('label_046')
            table_body.controls.clear()
            show_error(ui_text('error_240', ex=ex))
            page.update()
            return

        state["data"] = data
        state["saved"] = profile.current_confirmed_count
        state["tables"] = [
            name for name in data.headers[1:]
            if any(row.get(name) for row in data.data.values())
        ]
        saved_count.value = ui_text('text_154', **{"state['saved']": state['saved']})
        next_upgrade = state["saved"] + 1
        saved_note.value = (
            ui_text('text_155', next_upgrade=next_upgrade)
            + (
                ui_text('text_156')
                if state["saved"] == 0 else
                ui_text('text_157')
            )
        )
        if not state["tables"]:
            status.value = ui_text('status_058')
            status.visible = True
            page_label.value = ui_text('label_047')
            previous_button.disabled = next_button.disabled = True
            rebuild_selector()
            page.update()
            return
        state["start"] = page_start(selected_indices(), state["saved"])
        rebuild_selector()
        render(state["saved"])
        page.update()

    weapon_panel = ft.Container(
        content=ft.Column(
            [
                weapon_rail,
                ft.Divider(height=1, thickness=1, color=BRONZE),
                element_rail,
            ],
            spacing=0,
            expand=True,
        ),
        width=WEAPON_RAIL_WIDTH,
        padding=ft.padding.only(right=8),
        border=ft.Border(right=ft.BorderSide(1, BRONZE)),
    )
    table_panel = ft.Container(
        content=table_scroll, expand=True,
        border=ft.border.all(1, ft.Colors.GREY_700),
    )
    grid_layout = ft.Row(
        [weapon_panel, table_panel], spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.STRETCH,
        expand=True,
    )

    def resize_grid(event):
        with pan_lock:
            layout_size.update(width=event.width, height=event.height)
            table_scroll.content.height = max(1, event.height - 2)
            rebuild_selector()
            set_pan(pan["x"], pan["y"])
            page.update()

    responsive_grid = cv.Canvas(
        content=grid_layout, expand=True, on_resize=resize_grid, resize_interval=50,
    )

    view = ft.View(
        "/visualize",
        [
            ft.AppBar(
                title=ft.Text(ui_text('title_016')),
                leading=ft.IconButton(
                    ft.Icons.ARROW_BACK,
                    tooltip=ui_text('tooltip_048'),
                    on_click=lambda _: page.go("/"),
                ),
            ),
            ft.Column(
                controls=[
                    *shared_profile_controls,
                    ft.Row([
                        saved_count,
                        ft.Icon(ft.Icons.INFO_OUTLINE, tooltip=ui_join("\n", [
                            ui_text('text_159'), ui_text('text_160'),
                            ui_text('error_241'), ui_text('text_161'),
                        ])),
                        saved_note,
                    ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.Row([
                        previous_button,
                        page_label,
                        next_button,
                        ft.OutlinedButton(ui_text('button_067'), on_click=go_to_saved),
                    ], scroll=ft.ScrollMode.AUTO, spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.Row(
                        [
                            jump_input,
                            ft.ElevatedButton(ui_text('button_069'), on_click=jump_to_iterator),
                            ft.OutlinedButton(ui_text('button_068'), icon=ft.Icons.CENTER_FOCUS_STRONG, on_click=reset_pan),
                            ft.TextButton(ui_text('button_066'), on_click=clear_all),
                            ft.TextButton(ui_text('button_065'), on_click=select_all),
                        ],
                        scroll=ft.ScrollMode.AUTO,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    status,
                    responsive_grid,
                ],
                spacing=6,
                expand=True,
            ),
        ],
        padding=12,
    )
    reload_profile()
    return view, reload_profile
