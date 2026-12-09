"""Source-only, separate-window editor for dictionary-backed interface text."""

import ast
import json
import multiprocessing
import re
import threading
import types
from collections import Counter
from functools import lru_cache
from pathlib import Path
from string import Formatter
from tempfile import NamedTemporaryFile

import flet as ft

from src.skill_reroller import ui_strings


_KEY = re.compile(r"(?:error|warning|button|title|label|tooltip|hint|option|status|help|text)_\d+")
_ATTRIBUTES = ("text", "label", "tooltip", "hint_text", "helper_text", "error_text")


def _controls(control, visible=True):
    if not isinstance(control, ft.Control):
        return
    visible = visible and control.visible is not False
    yield control, visible
    if isinstance(control, ft.Tabs):
        selected = control.selected_index or 0
        for index, tab in enumerate(control.tabs or []):
            tab_visible = visible and tab.visible is not False
            yield tab, tab_visible
            for child in tab._get_children():
                yield from _controls(child, tab_visible and (child is not tab.content or index == selected))
        return
    if isinstance(control, ft.Dropdown):
        options = control.options or []
        for child in control._get_children():
            yield from _controls(child, visible and child not in options)
        return
    for child in control._get_children():
        yield from _controls(child, visible)


def _attributes(control):
    for name in _ATTRIBUTES + (("value",) if isinstance(control, ft.Text) else ()):
        value = getattr(control, name, None)
        if isinstance(value, ui_strings.TrackedText):
            yield name, value


def _constants(code):
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from _constants(value)
        elif isinstance(value, tuple):
            for item in value:
                if isinstance(item, str) and _KEY.fullmatch(item):
                    yield item
        elif isinstance(value, str) and _KEY.fullmatch(value):
            yield value


def _callback_keys(callback, seen):
    if not isinstance(callback, types.FunctionType) or id(callback) in seen:
        return set()
    if not callback.__module__.startswith("src.skill_reroller"):
        return set()
    seen.add(id(callback))
    result = set(_constants(callback.__code__))

    def follow(value):
        if isinstance(value, dict) and value and all(
            isinstance(item, str) and _KEY.fullmatch(item) for item in value.values()
        ):
            result.update(value.values())
        result.update(_callback_keys(value, seen))

    for cell in callback.__closure__ or ():
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        follow(value)
    for name in callback.__code__.co_names:
        follow(callback.__globals__.get(name))
    return result


@lru_cache(maxsize=1)
def _object_types():
    result = {}

    def visit(node, parents):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "ui_text" and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            for parent in reversed(parents):
                if (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute)
                        and isinstance(parent.func.value, ast.Name) and parent.func.value.id == "ft"):
                    result.setdefault(node.args[0].value, parent.func.attr)
                    break
        for child in ast.iter_child_nodes(node):
            visit(child, (*parents, node))

    for path in (Path(__file__).resolve().parents[1] / "src" / "skill_reroller").glob("*.py"):
        visit(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)), ())
    return result


def _entries(page):
    visible = {}
    hidden = {}
    seen = set()
    roots = list(page.views)
    roots.extend(c for c in page.overlay if isinstance(c, ft.Control) and getattr(c, "open", False))
    for root in roots:
        for control, is_visible in _controls(root):
            for name, value in _attributes(control):
                group = type(control).__name__
                for key in value.keys:
                    (visible if is_visible and name != "tooltip" else hidden).setdefault(key, group)
            for callback in control._Control__event_handlers.values():
                for key in _callback_keys(callback, seen):
                    group = _object_types().get(key, key.split("_", 1)[0].title())
                    hidden.setdefault(key, group)
    return visible, hidden


def _template_fields(text):
    fields = []
    for _, name, spec, conversion in Formatter().parse(text):
        if name is not None:
            fields.append((name, spec, conversion))
            fields.extend(_template_fields(spec))
    return Counter(fields)


def save_text(key, original, replacement):
    match = _KEY.fullmatch(key)
    if not match:
        raise ValueError(f"Invalid GUI string key: {key!r}")
    category = ui_strings._CATEGORIES[key.split("_", 1)[0]]
    path = ui_strings.UI_STRINGS_DIR / f"{category}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    entry = document[category][key]
    if entry["text"] != original:
        raise ValueError(ui_strings.ui_text("error_246"))
    if _template_fields(original) != _template_fields(replacement):
        raise ValueError(ui_strings.ui_text("error_247"))
    temporary = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, newline="\n") as file:
            temporary = Path(file.name)
            entry["text"] = replacement
            json.dump(document, file, ensure_ascii=False, indent=2)
            file.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    ui_strings._load_category.cache_clear()


def _update_page(page, key, extra_controls=()):
    roots = list(page.views)
    roots.extend(c for c in page.overlay if isinstance(c, ft.Control) and getattr(c, "open", False))
    roots.extend(extra_controls)
    seen = set()
    for root in roots:
        for control, _ in _controls(root):
            if id(control) in seen:
                continue
            seen.add(id(control))
            for attribute, value in _attributes(control):
                if key in value.keys:
                    setattr(control, attribute, value.refresh())
    page.update()


def _snapshot(page):
    visible, hidden = _entries(page)
    entries = []
    for key in sorted(visible.keys() | hidden.keys()):
        category = ui_strings._CATEGORIES[key.split("_", 1)[0]]
        values = ui_strings._load_category(category)
        if key in values:
            entries.append((key, values[key], visible.get(key, hidden.get(key)), key in visible))
    return str(page.route), entries


class TextEditor:
    def __init__(self):
        self.process = None
        self.controls = []

    def set_controls(self, controls):
        self.controls = controls

    def open(self, page):
        if self.process is not None and self.process.is_alive():
            return
        parent, child = multiprocessing.Pipe()
        self.process = multiprocessing.Process(target=_editor_window, args=(child,), daemon=True)
        self.process.start()
        child.close()

        def serve():
            try:
                while True:
                    request = parent.recv()
                    try:
                        if request[0] == "snapshot":
                            parent.send(("snapshot", _snapshot(page)))
                        elif request[0] == "save":
                            _, key, original, replacement = request
                            visible, hidden = _entries(page)
                            if key not in visible and key not in hidden:
                                raise ValueError(ui_strings.ui_text("error_248"))
                            save_text(key, original, replacement)
                            try:
                                _update_page(page, key, self.controls)
                            except (OSError, ValueError, KeyError, RuntimeError) as ex:
                                raise RuntimeError(ui_strings.ui_text("error_249", ex=ex)) from ex
                            parent.send(("saved", key))
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as ex:
                        parent.send(("error", str(ex)))
            except (EOFError, OSError):
                pass
            finally:
                parent.close()

        threading.Thread(target=serve, daemon=True).start()


def _editor_window(connection):
    import tkinter as tk
    from tkinter import messagebox, ttk

    window = tk.Tk()
    window.title(ui_strings.ui_text("title_017"))
    window.geometry("850x700")
    window.minsize(600, 400)
    window.columnconfigure(0, weight=1)
    window.rowconfigure(2, weight=1)
    window.rowconfigure(4, weight=1)
    route = ttk.Label(window)
    route.grid(row=0, column=0, sticky="w", padx=10, pady=5)
    tree = ttk.Treeview(window, show="tree", selectmode="browse")
    tree.grid(row=2, column=0, sticky="nsew", padx=10)
    show_hidden = tk.BooleanVar(value=False)
    ttk.Checkbutton(window, text=ui_strings.ui_text("text_166"), variable=show_hidden,
                    command=lambda: render()).grid(row=3, column=0, sticky="w", padx=10, pady=5)
    editor = tk.Text(window, wrap="word", height=5, undo=True)
    editor.grid(row=4, column=0, sticky="nsew", padx=10)
    info = ttk.Label(window, text=ui_strings.ui_text("text_167"))
    info.grid(row=1, column=0, sticky="w", padx=10)
    save_button = ttk.Button(window, text=ui_strings.ui_text("button_072"), state="disabled")
    save_button.grid(row=5, column=0, sticky="e", padx=10, pady=10)
    state = {"entries": {}, "selected": None, "original": None, "pending": False}

    def render():
        selected = state["selected"]
        tree.delete(*tree.get_children())
        groups = {}
        for key, (text, group, visible) in state["entries"].items():
            if not visible and not show_hidden.get():
                continue
            group = ui_strings.ui_text("text_169" if visible else "text_170", group=group)
            if group not in groups:
                groups[group] = tree.insert("", "end", text=group, open=True)
            tree.insert(groups[group], "end", iid=key, text=f"{key}: {text.replace(chr(10), ' ')[:100]}")
        if selected and tree.exists(selected):
            tree.selection_set(selected)

    def select(_):
        selection = tree.selection()
        if not selection or selection[0] not in state["entries"]:
            return
        key = selection[0]
        if key == state["selected"]:
            return
        state["selected"] = key
        state["original"] = state["entries"][key][0]
        editor.delete("1.0", "end")
        editor.insert("1.0", state["original"])
        save_button.config(state="normal")

    def save():
        key = state["selected"]
        if key:
            state["pending"] = True
            save_button.config(state="disabled")
            connection.send(("save", key, state["original"], editor.get("1.0", "end-1c")))

    def poll():
        try:
            while connection.poll():
                kind, value = connection.recv()
                if kind == "snapshot":
                    path, entries = value
                    route.config(text=ui_strings.ui_text("text_168", route=path))
                    new_entries = {key: (text, group, visible) for key, text, group, visible in entries}
                    if new_entries != state["entries"]:
                        state["entries"] = new_entries
                        render()
                        if state["selected"] not in new_entries:
                            save_button.config(state="disabled")
                elif kind == "saved":
                    state["pending"] = False
                    state["selected"] = None
                    tree.selection_remove(tree.selection())
                    editor.delete("1.0", "end")
                    connection.send(("snapshot",))
                elif kind == "error":
                    state["pending"] = False
                    save_button.config(state="normal")
                    messagebox.showerror(ui_strings.ui_text("title_018"), value, parent=window)
                elif kind == "close":
                    window.destroy()
                    return
            if not state["pending"]:
                connection.send(("snapshot",))
            window.after(1000, poll)
        except (EOFError, OSError):
            messagebox.showerror(ui_strings.ui_text("title_017"), ui_strings.ui_text("text_171"), parent=window)
            window.destroy()

    tree.bind("<<TreeviewSelect>>", select)
    save_button.config(command=save)
    window.protocol("WM_DELETE_WINDOW", window.destroy)
    window.after(0, poll)
    window.mainloop()
    connection.close()
