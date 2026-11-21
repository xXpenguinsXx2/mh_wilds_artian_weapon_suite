import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TypedDict

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from .profiles import Profile


class Acquisition(TypedDict, total=False):
    weapon: str
    element: str
    primary: str
    secondary: str
    infusion: list[str]
    reinforcement: list[str]
    focus: str


REQUIRED_FIELDS = (
    ("weapon", "Weapon type", WEAPONS),
    ("element", "Element / status", ELEMENTS),
    ("primary", "Primary skill", SERIES_SKILLS),
    ("secondary", "Secondary skill", GROUP_SKILLS),
)
BONUS_GROUPS = (("infusion", "Infusion", 3), ("reinforcement", "Reinforcement", 5))
INFUSION_TYPES = ("Attack", "Affinity", "Element")
FOCUS_TYPES = INFUSION_TYPES
REINFORCEMENT_TYPES = ("Attack", "Affinity", "Element", "Sharpness/Ammo Boost")
REINFORCEMENT_RANKS = (1, 2, 3, 4)
_write_lock = Lock()


def _validate_weapon(entry: Acquisition, schema_version: int = 1, strict: bool = False) -> None:
    if not isinstance(entry, dict):
        raise ValueError("Invalid Armory weapon fields.")
    allowed = {"weapon", "element", "primary", "secondary", "infusion", "reinforcement", "focus"}
    if not {"weapon", "element", "primary", "secondary", "infusion", "reinforcement"} <= set(entry):
        raise ValueError("Invalid Armory weapon fields.")
    if set(entry) - allowed:
        raise ValueError("Invalid Armory weapon fields.")
    for key, label, options in REQUIRED_FIELDS:
        value = entry[key]
        if not isinstance(value, str) or value not in options:
            raise ValueError(f"{label} must be selected from the catalog.")
    infusions = entry["infusion"]
    if not isinstance(infusions, list) or len(infusions) != 3:
        raise ValueError("Infusion bonuses must have 3 text slots.")
    if any(not isinstance(value, str) for value in infusions):
        raise ValueError("Infusion bonuses must have 3 text slots.")
    if strict and any(value and value not in INFUSION_TYPES for value in infusions):
        raise ValueError("Infusion must be Attack, Affinity, or Element.")

    if "focus" in entry:
        focus = entry["focus"]
        if not isinstance(focus, str) or (focus and focus not in FOCUS_TYPES):
            raise ValueError("Focus must be Attack, Affinity, or Element.")

    reinforcements = entry["reinforcement"]
    if not isinstance(reinforcements, list) or len(reinforcements) != 5:
        raise ValueError("Reinforcement bonuses must have 5 text slots.")
    if any(not isinstance(value, (str, dict)) for value in reinforcements):
        raise ValueError("Reinforcement bonuses must have 5 text slots.")
    if all(isinstance(value, str) for value in reinforcements):
        return
    for index, value in enumerate(reinforcements, 1):
        if isinstance(value, str):
            continue
        if not isinstance(value, dict):
            raise ValueError("Reinforcement bonuses must use text or type/rank rows.")
        if set(value) != {"type", "rank"}:
            raise ValueError(f"Reinforcement {index} must contain type and rank.")
        bonus_type = value["type"]
        rank = value["rank"]
        if bonus_type not in ("", *REINFORCEMENT_TYPES):
            raise ValueError(f"Reinforcement {index} type is invalid.")
        if isinstance(rank, str):
            if rank:
                try:
                    rank = int(rank)
                except (TypeError, ValueError):
                    rank = 0
        if rank not in ("", *REINFORCEMENT_RANKS):
            raise ValueError(f"Reinforcement {index} rank is invalid.")
        if bool(bonus_type) != bool(rank):
            raise ValueError(f"Reinforcement {index} requires both type and rank.")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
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
                raise ValueError("Invalid Armory metadata.")
            for entry in data["weapons"]:
                _validate_weapon(entry, schema_version=data["schema_version"])
            return data["weapons"]
        except (ValueError, RecursionError) as ex:
            raise ValueError(f"Invalid Armory file {self.path}: {ex}") from ex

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
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp_path = None
            try:
                with NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=self.path.parent,
                    prefix=".armory-", suffix=".tmp", delete=False,
                ) as file:
                    temp_path = Path(file.name)
                    json.dump({
                        "schema_version": 2 if is_typed or any(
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
        return weapons
