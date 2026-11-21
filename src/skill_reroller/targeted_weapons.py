import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypedDict

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from .weapon_results import SkillResult, valid_result_image


class TargetedWeapon(SkillResult):
    weapon: str
    element: str
    image: str


def _validate_target(target: TargetedWeapon) -> None:
    if not isinstance(target, dict) or set(target) != {
        "weapon", "element", "image", "sha256", "index", "primary", "secondary",
    }:
        raise ValueError("Invalid targeted weapon fields.")
    weapon, element = target["weapon"], target["element"]
    if weapon not in WEAPONS or element not in ELEMENTS:
        raise ValueError("Invalid targeted weapon type or element.")
    image = target["image"]
    expected_folder = f"{weapon}/{element.replace(' / ', ' - ')}".casefold()
    if (
        not isinstance(image, str) or image != image.casefold()
        or len(image.split("/")) != 3
        or image.rsplit("/", 1)[0] != expected_folder
        or type(target["index"]) is not int or target["index"] < 1
        or not isinstance(target["sha256"], str)
        or not valid_result_image(image.rsplit("/", 1)[-1], target["index"], target["sha256"])
        or target["primary"] not in SERIES_SKILLS
        or target["secondary"] not in GROUP_SKILLS
    ):
        raise ValueError("Invalid targeted weapon record.")


class TargetedWeaponList:
    def __init__(self, root: Path, profile: str):
        if not re.fullmatch(r"[0-9a-f]{6}", profile):
            raise ValueError("Invalid profile code.")
        self.path = root / f"{profile}_target_upgrades.json"
        self.profile = profile
        self.weapons: list[TargetedWeapon] = []
        source_path = self.path if self.path.exists() else root / "targeted_weapons.json"
        if source_path.exists():
            try:
                data = json.loads(source_path.read_text(encoding="utf-8"))
                if (
                    not isinstance(data, dict)
                    or type(data.get("schema_version")) is not int
                    or data["schema_version"] != 1
                    or data.get("profile") != profile
                    or not isinstance(data.get("weapons"), list)
                ):
                    raise ValueError("Invalid targeted weapon list metadata.")
                identities = set()
                for target in data["weapons"]:
                    _validate_target(target)
                    identity = (target["weapon"], target["element"], target["index"])
                    if identity in identities:
                        raise ValueError("Duplicate targeted weapon.")
                    identities.add(identity)
                    self.weapons.append(target)
            except (ValueError, TypeError) as ex:
                raise ValueError(f"Invalid targeted weapon list: {source_path}: {ex}") from ex

    def add(self, weapon: str, element: str, image: str, record: SkillResult) -> bool:
        target: TargetedWeapon = {
            "weapon": weapon, "element": element, "image": image,
            "sha256": record["sha256"], "index": record["index"],
            "primary": record["primary"], "secondary": record["secondary"],
        }
        _validate_target(target)
        updated = self.weapons.copy()
        for index, existing in enumerate(updated):
            if (existing["weapon"], existing["element"], existing["index"]) == (
                weapon, element, target["index"],
            ):
                if existing == target and self.path.exists():
                    return False
                updated[index] = target
                break
        else:
            updated.append(target)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=".targets-", suffix=".tmp", delete=False,
            ) as file:
                temp_path = Path(file.name)
                json.dump({
                    "schema_version": 1, "profile": self.profile, "weapons": updated,
                }, file, indent=2)
            temp_path.replace(self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        self.weapons = updated
        return True
