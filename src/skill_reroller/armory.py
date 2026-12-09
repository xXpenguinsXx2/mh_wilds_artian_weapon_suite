import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TypedDict

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from .profiles import Profile
from .ui_strings import ui_text


class Reinforcement(TypedDict):
    type: str
    rank: int | str


class Acquisition(TypedDict, total=False):
    weapon: str
    element: str
    primary: str
    secondary: str
    infusion: list[str]
    reinforcement: list[str | Reinforcement]
    focus: str


REQUIRED_FIELDS = (
    ("weapon", ui_text("label_001"), WEAPONS),
    ("element", ui_text("label_002"), ELEMENTS),
    ("primary", ui_text("label_003"), SERIES_SKILLS),
    ("secondary", ui_text("label_004"), GROUP_SKILLS),
)
BONUS_GROUPS = (("infusion", ui_text("label_005"), 3), ("reinforcement", ui_text("label_006"), 5))
INFUSION_TYPES = ("Attack", "Affinity", "Element")
FOCUS_TYPES = INFUSION_TYPES
REINFORCEMENT_TYPES = ("Attack", "Affinity", "Element", "Sharpness/Ammo Boost")
REINFORCEMENT_RANKS = (1, 2, 3, 4)
_write_lock = Lock()


def _validate_weapon(entry: Acquisition, schema_version: int = 1, strict: bool = False) -> None:
    if not isinstance(entry, dict):
        raise ValueError(ui_text('error_001'))
    allowed = {"weapon", "element", "primary", "secondary", "infusion", "reinforcement", "focus"}
    if not {"weapon", "element", "primary", "secondary", "infusion", "reinforcement"} <= set(entry):
        raise ValueError(ui_text('error_001'))
    if set(entry) - allowed:
        raise ValueError(ui_text('error_001'))
    for key, label, options in REQUIRED_FIELDS:
        value = entry[key]
        if not isinstance(value, str) or value not in options:
            raise ValueError(ui_text('error_002', label=label))
    infusions = entry["infusion"]
    if not isinstance(infusions, list) or len(infusions) != 3:
        raise ValueError(ui_text('error_003'))
    if any(not isinstance(value, str) for value in infusions):
        raise ValueError(ui_text('error_003'))
    if strict and any(value and value not in INFUSION_TYPES for value in infusions):
        raise ValueError(ui_text('error_004'))

    if "focus" in entry:
        focus = entry["focus"]
        if not isinstance(focus, str) or (focus and focus not in FOCUS_TYPES):
            raise ValueError(ui_text('error_005'))

    reinforcements = entry["reinforcement"]
    if not isinstance(reinforcements, list) or len(reinforcements) != 5:
        raise ValueError(ui_text('error_006'))
    if any(not isinstance(value, (str, dict)) for value in reinforcements):
        raise ValueError(ui_text('error_006'))
    if all(isinstance(value, str) for value in reinforcements):
        return
    for index, value in enumerate(reinforcements, 1):
        if isinstance(value, str):
            continue
        if not isinstance(value, dict):
            raise ValueError(ui_text('error_007'))
        if set(value) != {"type", "rank"}:
            raise ValueError(ui_text('error_008', index=index))
        bonus_type = value["type"]
        rank = value["rank"]
        if bonus_type not in ("", *REINFORCEMENT_TYPES):
            raise ValueError(ui_text('error_009', index=index))
        if isinstance(rank, str):
            if rank:
                try:
                    rank = int(rank)
                except (TypeError, ValueError):
                    rank = 0
        if rank not in ("", *REINFORCEMENT_RANKS):
            raise ValueError(ui_text('error_010', index=index))
        if bool(bonus_type) != bool(rank):
            raise ValueError(ui_text('error_011', index=index))


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(ui_text('error_012', key=key))
        result[key] = value
    return result


class ArmoryStore:
    def __init__(self, root: Path, profile: Profile):
        self.path = profile.output_dir(root) / f"{profile.folder}_armory.json"
        self.profile_id = profile.id

    def load(self) -> list[Acquisition]:
        try:
            file = self.path.open(encoding="utf-8")
        except FileNotFoundError:
            return []
        try:
            with file:
                data = json.load(file, object_pairs_hook=_unique_object)
            if (
                not isinstance(data, dict)
                or set(data) != {"schema_version", "profile", "weapons"}
                or type(data["schema_version"]) is not int
                or data["schema_version"] not in (1, 2)
                or data["profile"] != self.profile_id
                or not isinstance(data["weapons"], list)
            ):
                raise ValueError(ui_text('error_013'))
            for entry in data["weapons"]:
                _validate_weapon(entry, schema_version=data["schema_version"])
            return data["weapons"]
        except (ValueError, RecursionError) as ex:
            raise ValueError(ui_text('error_014', **{'self.path': self.path}, ex=ex)) from ex

    def add(self, entry: Acquisition) -> list[Acquisition]:
        is_typed = "focus" in entry or any(isinstance(value, dict) for value in entry.get("reinforcement", []))
        schema_version = 2 if is_typed else 1
        _validate_weapon(entry, schema_version=schema_version, strict=is_typed)
        # Re-read before appending so a stale view cannot replace a newer or malformed file.
        with _write_lock:
            weapons = self.load()
            if is_typed:
                reinforcements = []
                for value in entry["reinforcement"]:
                    if isinstance(value, dict):
                        rank = value["rank"]
                        reinforcements.append({
                            "type": value["type"] or "",
                            "rank": int(rank) if rank not in ("", None) else "",
                        })
                    else:
                        reinforcements.append(value.strip())
                new_entry = {
                    "weapon": entry["weapon"],
                    "element": entry["element"],
                    "primary": entry["primary"],
                    "secondary": entry["secondary"],
                    "infusion": [value.strip() for value in entry["infusion"]],
                    "reinforcement": reinforcements,
                    "focus": entry.get("focus", ""),
                }
            else:
                new_entry = {
                    "weapon": entry["weapon"],
                    "element": entry["element"],
                    "primary": entry["primary"],
                    "secondary": entry["secondary"],
                    "infusion": [value.strip() for value in entry["infusion"]],
                    "reinforcement": [value.strip() for value in entry["reinforcement"]],
                }
            weapons.append(new_entry)
            self._write(weapons)
        return weapons

    def remove(self, index: int, expected: list[Acquisition]) -> list[Acquisition]:
        with _write_lock:
            weapons = self.load()
            if weapons != expected or not 0 <= index < len(weapons):
                raise ValueError(ui_text('error_256'))
            weapons.pop(index)
            self._write(weapons)
        return weapons

    def replace(self, index: int, expected: list[Acquisition], entry: Acquisition) -> list[Acquisition]:
        _validate_weapon(entry)
        with _write_lock:
            weapons = self.load()
            if weapons != expected or not 0 <= index < len(weapons):
                raise ValueError(ui_text('error_256'))
            weapons[index] = entry
            self._write(weapons)
        return weapons

    def _write(self, weapons: list[Acquisition]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=".armory-", suffix=".tmp", delete=False,
            ) as file:
                temp_path = Path(file.name)
                json.dump({
                    "schema_version": 2 if any(
                        "focus" in weapon or any(isinstance(value, dict) for value in weapon["reinforcement"])
                        for weapon in weapons
                    ) else 1,
                    "profile": self.profile_id,
                    "weapons": weapons,
                }, file, indent=2)
            temp_path.replace(self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
