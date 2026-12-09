import json
import re
from functools import lru_cache
from pathlib import Path
from string import Formatter


UI_STRINGS_DIR = Path(__file__).resolve().parents[2] / "data" / "gui"
_CATEGORIES = {
    "error": "errors",
    "warning": "warnings",
    "button": "buttons",
    "title": "titles",
    "label": "labels",
    "tooltip": "tooltips",
    "hint": "hints",
    "option": "options",
    "status": "statuses",
    "help": "help",
    "text": "text",
}


class _ExpressionFormatter(Formatter):
    def get_field(self, field_name, args, kwargs):
        return kwargs[field_name], field_name


_FORMATTER = _ExpressionFormatter()
_track_text = False


class TrackedText(str):
    def __new__(cls, text: str, key=None, values=None, *, parts=None):
        instance = super().__new__(cls, text)
        instance.parts = parts if parts is not None else ((key, values),)
        return instance

    def __add__(self, other):
        if not isinstance(other, str):
            return NotImplemented
        parts = other.parts if isinstance(other, TrackedText) else (other,)
        return TrackedText(str(self) + str(other), parts=self.parts + parts)

    def __radd__(self, other):
        if not isinstance(other, str):
            return NotImplemented
        return TrackedText(str(other) + str(self), parts=(other,) + self.parts)

    def refresh(self):
        parts = tuple(
            part if isinstance(part, str) else (part[0], {
                key: value.refresh() if isinstance(value, TrackedText) else value
                for key, value in part[1].items()
            })
            for part in self.parts
        )
        text = "".join(part if isinstance(part, str) else ui_text(part[0], **part[1]) for part in parts)
        return TrackedText(text, parts=parts)

    @property
    def keys(self):
        for part in self.parts:
            if not isinstance(part, str):
                yield part[0]
                for value in part[1].values():
                    if isinstance(value, TrackedText):
                        yield from value.keys


def enable_text_tracking():
    global _track_text
    _track_text = True


def ui_join(separator: str, values) -> str:
    parts = list(values)
    if not any(isinstance(part, TrackedText) for part in parts):
        return separator.join(parts)
    result = parts[0]
    for part in parts[1:]:
        result = result + separator + part
    return result


@lru_cache(maxsize=None)
def _load_category(category: str) -> dict[str, str]:
    path = UI_STRINGS_DIR / f"{category}.json"
    with path.open(encoding="utf-8") as file:
        try:
            document = json.load(file)
        except json.JSONDecodeError as ex:
            raise ValueError(f"Invalid GUI string JSON in {path}: {ex}") from ex
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError(f"Invalid GUI string dictionary schema: {path}")
    entries = document.get(category)
    if not isinstance(entries, dict):
        raise ValueError(f"Missing GUI string dictionary '{category}' in {path}")
    result = {}
    for key, entry in entries.items():
        if not isinstance(key, str) or not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
            raise ValueError(f"Invalid GUI string entry {key!r} in {path}")
        result[key] = entry["text"]
    return result


def ui_text(key: str, /, **values: object) -> str:
    match = re.fullmatch(r"([a-z]+)_\d+", key)
    if match is None or match[1] not in _CATEGORIES:
        raise KeyError(f"Invalid GUI string key: {key!r}")
    category = _CATEGORIES[match[1]]
    entries = _load_category(category)
    if key not in entries:
        raise KeyError(f"GUI string {key!r} is missing from {UI_STRINGS_DIR / (category + '.json')}")
    text = entries[key]
    if values:
        try:
            text = _FORMATTER.vformat(text, (), values)
        except (KeyError, ValueError, IndexError) as ex:
            raise ValueError(f"Invalid template for GUI string {key!r}: {ex}") from ex
    if _track_text:
        return TrackedText(text, key, values)
    return text
