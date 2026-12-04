from bisect import bisect_left
from math import ceil
import re
from threading import Lock
from pathlib import Path
from typing import Callable

import flet as ft

from .profiles import ProfileStore
from .config import ELEMENTS, WEAPONS
from .table_manager import TableManager
from .targeted_weapons import TargetedWeaponList
from .weapon_results import SkillResult, WeaponResults
from .ui_strings import ui_text


PAGE_SIZE = 25
INDEX_WIDTH = 150
SKILL_WIDTH = 190
TABLE_WIDTH = SKILL_WIDTH * 2
HEADER_HEIGHT = 34
ROW_HEIGHT = 36
VIEWPORT_HEIGHT = 560


def weapon_table_visualizer_view(
    page: ft.Page,
    output_root: Callable[[], Path],
    profile_id: Callable[[], str | None],
    show_error: Callable[[str], None],
    shared_profile_controls,
    add_targeted_weapon: Callable[[Path, str, str, str, str, SkillResult], None] | None = None,
) -> tuple[ft.View, Callable[[], None]]:
    """Build a read-only table view from the selected profile's weapon JSON."""
    state = {"data": None, "tables": [], "selected": set(), "saved": None, "jump": None, "start": 0}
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
    saved_note = ft.Text("", color=ft.Colors.GREY_400)
    status = ft.Text("", color=ft.Colors.GREY_400)
    selector_summary = ft.Text("")
    selector_rows = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, height=210)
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
    visible_indices = []
    pan_lock = Lock()
    body_viewport = ft.Stack([table_layer], clip_behavior=ft.ClipBehavior.HARD_EDGE)
    header_viewport = ft.Stack([header_layer], clip_behavior=ft.ClipBehavior.HARD_EDGE)
    index_viewport = ft.Stack([index_layer], clip_behavior=ft.ClipBehavior.HARD_EDGE)

    def viewport_width():
        width = page.width
        if not isinstance(width, (int, float)) or width <= 0:
            width = 720
        return max(1, width - 42 - INDEX_WIDTH)

    def set_pan(x, y):
        pan["x"] = max(min(x, 0.0), -max(0.0, pan["width"] - viewport_width()))
        pan["y"] = max(min(y, 0.0), -max(0.0, pan["height"] - (VIEWPORT_HEIGHT - HEADER_HEIGHT * 2)))
        rebuild_visible_columns()
        first = column_window[0] if column_window else 0
        table_layer.left = pan["x"] + first * TABLE_WIDTH
        table_layer.top = pan["y"]
        header_layer.left = table_layer.left
        index_layer.top = pan["y"]

    def on_pan(event):
        with pan_lock:
            set_pan(pan["x"] + (event.delta_x or 0), pan["y"] + (event.delta_y or 0))
            page.update(table_layer, header_layer, index_layer)

    def reset_pan(_=None):
        set_pan(0, 0)
        page.update()

    table_scroll = ft.GestureDetector(
        content=ft.Stack(
            [
                ft.Container(body_viewport, left=INDEX_WIDTH, top=HEADER_HEIGHT * 2, right=0, bottom=0),
                ft.Container(index_viewport, left=0, top=HEADER_HEIGHT * 2, width=INDEX_WIDTH, bottom=0,
                             bgcolor=frozen_color),
                ft.Container(header_viewport, left=INDEX_WIDTH, top=0, right=0, height=HEADER_HEIGHT * 2,
                             bgcolor=frozen_color),
                corner_layer,
            ],
            clip_behavior=ft.ClipBehavior.HARD_EDGE, height=VIEWPORT_HEIGHT,
        ),
        on_pan_update=on_pan,
        drag_interval=50,
        mouse_cursor=ft.MouseCursor.MOVE,
    )
    page_label = ft.Text("")
    jump_input = ft.TextField(
        label=ui_text('label_043'),
        hint_text=ui_text('hint_002'),
        keyboard_type=ft.KeyboardType.NUMBER,
        width=210,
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
                        render()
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

    def make_skill_pair(primary, secondary, saved=False, targeted=False):
        emphasized = saved or targeted
        return ft.Container(
            content=ft.Row(
                [
                    make_cell(primary, SKILL_WIDTH, emphasized=emphasized, height=ROW_HEIGHT),
                    make_cell(secondary, SKILL_WIDTH, emphasized=emphasized, height=ROW_HEIGHT),
                ],
                spacing=0,
                tight=True,
            ),
            width=TABLE_WIDTH,
            bgcolor=ft.Colors.YELLOW if targeted else None,
        )

    def make_table_header(name):
        return ft.Column(
            [
                make_cell(name, TABLE_WIDTH, header=True, height=HEADER_HEIGHT),
                ft.Row(
                    [
                        make_cell("Primary", SKILL_WIDTH, header=True, height=HEADER_HEIGHT),
                        make_cell("Secondary", SKILL_WIDTH, header=True, height=HEADER_HEIGHT),
                    ],
                    spacing=0,
                    tight=True,
                ),
            ],
            spacing=0,
            tight=True,
            width=TABLE_WIDTH,
        )

    def make_row(cells, saved=False):
        return ft.Container(
            content=ft.Row(controls=cells, spacing=0, tight=True),
            bgcolor=ft.Colors.with_opacity(0.30, ft.Colors.AMBER) if saved else None,
            border=ft.border.all(1.5, ft.Colors.AMBER) if saved else None,
            height=ROW_HEIGHT,
        )

    def rebuild_visible_columns():
        nonlocal column_window
        selected = [name for name in state["tables"] if name in state["selected"]]
        first = max(0, min(len(selected) - 1, int(-pan["x"] // TABLE_WIDTH) - 1))
        last = min(len(selected), ceil((-pan["x"] + viewport_width()) / TABLE_WIDTH) + 1)
        window = (first, last)
        if window == column_window:
            return
        column_window = window
        table_body.controls.clear()
        header_body.controls = [make_table_header(name) for name in selected[first:last]]
        table_body.width = (last - first) * TABLE_WIDTH
        for index in visible_indices:
            saved = index == state["saved"]
            values = []
            for name in selected[first:last]:
                target = targets.get((name, index))
                record = target[-1] if target is not None else None
                targeted = record is not None and (
                    name, index, record["sha256"], record["primary"], record["secondary"],
                ) in highlighted
                cell = make_skill_pair(
                    record["primary"] if record is not None else "Unknown",
                    record["secondary"] if record is not None else "Unknown",
                    saved=saved, targeted=targeted,
                )
                if target is not None and add_targeted_weapon is not None:
                    cell = ft.GestureDetector(
                        content=cell,
                        on_secondary_tap=lambda _, snapshot=target: confirm_target(snapshot),
                        mouse_cursor=ft.MouseCursor.CLICK,
                    )
                values.append(cell)
            table_body.controls.append(make_row(values, saved=saved))

    def rebuild_selector():
        selector_rows.controls.clear()
        groups = {}
        for table_name in state["tables"]:
            weapon, element = table_name.split("_", 1)
            groups.setdefault(weapon, []).append((table_name, element))
        for weapon, tables in groups.items():
            checks = [
                ft.Checkbox(
                    label=element,
                    value=table_name in state["selected"],
                    tooltip=table_name,
                    on_change=lambda event, name=table_name: toggle_table(
                        name, event.control.value,
                    ),
                )
                for table_name, element in tables
            ]
            selector_rows.controls.append(ft.Row(
                [ft.Container(ft.Text(weapon, weight=ft.FontWeight.BOLD), width=105), *checks],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ))
        selector_summary.value = (
            ui_text('text_150', **{"len(state['selected'])": len(state['selected'])}, **{"len(state['tables'])": len(state['tables'])})
        )

    def render():
        nonlocal column_window, visible_indices
        column_window = None
        visible_indices = []
        table_body.controls.clear()
        header_body.controls.clear()
        index_body.controls.clear()
        corner_layer.content = None
        for layer in (header_layer, index_layer, corner_layer):
            layer.visible = False
        data = state["data"]
        if data is None:
            return
        if not state["selected"]:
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
        corner_layer.content = make_cell("Iterator", INDEX_WIDTH, header=True, height=HEADER_HEIGHT * 2)
        pan["width"] = TABLE_WIDTH * len(selected)
        pan["height"] = ROW_HEIGHT * len(visible)
        set_pan(pan["x"], 0)
        for index in visible:
            saved = index == state["saved"]
            index_body.controls.append(make_row([make_cell(
                ui_text('text_151', index=index) if saved else str(index), INDEX_WIDTH,
                emphasized=saved, height=ROW_HEIGHT, bold=True,
            )], saved=saved))

        end = start + len(visible)
        page_label.value = ui_text('label_045', **{'start + 1': start + 1}, end=end, **{'len(indices)': len(indices)})
        previous_button.disabled = start == 0
        next_button.disabled = end >= len(indices)
        status.value = (
            ui_text('status_051', **{'len(visible)': len(visible)})
        )

    def toggle_table(name, enabled):
        if enabled:
            state["selected"].add(name)
        else:
            state["selected"].discard(name)
        state["start"] = page_start(selected_indices(), state["saved"]) if state["selected"] else 0
        rebuild_selector()
        render()
        page.update()

    def select_all(_):
        state["selected"] = set(state["tables"])
        state["jump"] = None
        state["start"] = page_start(selected_indices(), state["saved"])
        rebuild_selector()
        render()
        page.update()

    def clear_all(_):
        state["selected"].clear()
        state["jump"] = None
        state["start"] = 0
        rebuild_selector()
        render()
        page.update()

    def go_to_saved(_):
        if state["data"] is None or not state["selected"]:
            return
        state["jump"] = None
        state["start"] = page_start(selected_indices(), state["saved"])
        render()
        page.update()

    def jump_to_iterator(_):
        value = (jump_input.value or "").strip()
        if not re.fullmatch(r"[0-9]+", value):
            status.value = ui_text('status_052')
            page.update()
            return
        if state["data"] is None:
            status.value = ui_text('status_053')
            page.update()
            return
        if not state["selected"]:
            status.value = ui_text('status_054')
            page.update()
            return
        try:
            state["jump"] = int(value)
        except ValueError:
            status.value = ui_text('status_055')
            page.update()
            return
        state["start"] = page_start(selected_indices(), state["jump"])
        render()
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
        targets.clear()
        highlighted.clear()
        state.update(data=None, tables=[], selected=set(), saved=None, jump=None, start=0)
        selector_rows.controls.clear()
        render()
        previous_button.disabled = next_button.disabled = True
        current_profile = profile_id()
        if current_profile is None:
            saved_count.value = "GP: —"
            saved_note.value = ""
            selector_summary.value = ui_text('text_152')
            status.value = ui_text('status_057')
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
            selector_summary.value = ui_text('error_239')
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
            selector_summary.value = ui_text('text_158')
            status.value = ui_text('status_058')
            page_label.value = ui_text('label_047')
            previous_button.disabled = next_button.disabled = True
            rebuild_selector()
            page.update()
            return
        state["start"] = page_start(selected_indices(), state["saved"])
        rebuild_selector()
        render()
        page.update()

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
            ft.ListView(
                controls=[
                    *shared_profile_controls,
                    saved_count,
                    saved_note,
                    ft.Text(
                        ui_text('text_159'),
                        color=ft.Colors.GREY_400,
                    ),
                    ft.Text(
                        ui_text('text_160'),
                        color=ft.Colors.GREY_400,
                    ),
                    ft.Text(
                        ui_text('error_241'),
                        color=ft.Colors.GREY_400,
                    ),
                    ft.Text(
                        ui_text('text_161'),
                        color=ft.Colors.GREY_400,
                    ),
                    ft.Row(
                        [
                            ft.Text(ui_text('text_162'), weight=ft.FontWeight.BOLD),
                            selector_summary,
                            ft.TextButton(ui_text('button_065'), on_click=select_all),
                            ft.TextButton(ui_text('button_066'), on_click=clear_all),
                        ],
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(
                        content=selector_rows,
                        border=ft.border.all(1, ft.Colors.GREY_700),
                        padding=8,
                    ),
                    ft.Row(
                        [
                            previous_button,
                            page_label,
                            next_button,
                            ft.OutlinedButton(ui_text('button_067'), on_click=go_to_saved),
                            ft.OutlinedButton(ui_text('button_068'), icon=ft.Icons.CENTER_FOCUS_STRONG, on_click=reset_pan),
                        ],
                        wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [jump_input, ft.ElevatedButton(ui_text('button_069'), on_click=jump_to_iterator)],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    status,
                    ft.Container(
                        content=table_scroll,
                        border=ft.border.all(1, ft.Colors.GREY_700),
                    ),
                ],
                spacing=12,
                padding=20,
                expand=True,
            ),
        ],
        padding=0,
    )
    reload_profile()
    return view, reload_profile
