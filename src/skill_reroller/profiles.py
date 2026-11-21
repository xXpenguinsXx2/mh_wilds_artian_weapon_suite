import hashlib
import json
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from .capture_batch import (
    _read_confirmations, _save_confirmations, capture_folder, capture_path,
    character_table_filename, validate_character_name,
    profile_capture_prefix,
)
from .config import DELAYS, ELEMENTS, WEAPONS

MIN_REROLL_DELAY = 0.5
MAX_REROLL_DELAY = 30.0
DEFAULT_REROLL_DELAY = float(DELAYS["REROLL_ANIMATION"])


def validate_reroll_delay(value) -> float:
    if type(value) not in (int, float) or not MIN_REROLL_DELAY <= value <= MAX_REROLL_DELAY:
        raise ValueError(
            f"Reroll delay must be between {MIN_REROLL_DELAY:g} and {MAX_REROLL_DELAY:g} seconds."
        )
    return float(value)


@dataclass(frozen=True)
class CaptureSettings:
    max_attempts: int = 10
    current_confirmed_count: int = 0
    weapon: str = WEAPONS[0]
    element: str = ELEMENTS[0]
    return_to_title: bool = True
    reroll_delay: float = DEFAULT_REROLL_DELAY

    def __post_init__(self):
        if any(
            type(value) is not int or value < 0
            for value in (self.max_attempts, self.current_confirmed_count)
        ):
            raise ValueError("Capture counts must be non-negative integers.")
        if self.weapon not in WEAPONS or self.element not in ELEMENTS:
            raise ValueError("Select a valid weapon type and element.")
        if type(self.return_to_title) is not bool:
            raise ValueError("Return to title must be a boolean.")
        validate_reroll_delay(self.reroll_delay)


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    max_attempts: int = 10
    current_confirmed_count: int = 0
    weapon: str = WEAPONS[0]
    element: str = ELEMENTS[0]
    return_to_title: bool = True
    reroll_delay: float = DEFAULT_REROLL_DELAY

    @property
    def folder(self) -> str:
        return self.id[-6:]

    def output_dir(self, root: Path) -> Path:
        return root / self.folder


class ProfileStore:
    def __init__(self, root: Path):
        self.root = root
        self.path = root / "profiles.json"
        self.profiles: list[Profile] = []
        self.selected_id: str | None = None
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                for item in data["profiles"]:
                    settings = CaptureSettings(
                        item.get("max_attempts", 10), item.get("current_confirmed_count", 0),
                        item.get("weapon", WEAPONS[0]), item.get("element", ELEMENTS[0]),
                        item.get("return_to_title", True),
                        item.get("reroll_delay", DEFAULT_REROLL_DELAY),
                    )
                    profile = Profile(
                        str(UUID(item["id"])), validate_character_name(item["name"]),
                        settings.max_attempts, settings.current_confirmed_count,
                        settings.weapon, settings.element,
                        settings.return_to_title, float(settings.reroll_delay),
                    )
                    if any(
                        p.folder == profile.folder or p.name.casefold() == profile.name.casefold()
                        for p in self.profiles
                    ):
                        raise ValueError("Duplicate profile name or UUID suffix.")
                    self.profiles.append(profile)
                self.selected_id = data["selected_id"]
                if self.selected_id is not None:
                    self.get(self.selected_id)
            except (ValueError, KeyError, TypeError) as ex:
                raise ValueError(f"Invalid profile registry: {self.path}: {ex}") from ex

    def get(self, profile_id: str | None) -> Profile:
        for profile in self.profiles:
            if profile.id == profile_id:
                return profile
        raise ValueError("Select a Character Profile or create a new one.")

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.root,
                prefix=".profiles-", suffix=".tmp", delete=False,
            ) as file:
                temp_path = Path(file.name)
                json.dump({
                    "profiles": [{
                        "id": p.id, "name": p.name,
                        "max_attempts": p.max_attempts,
                        "current_confirmed_count": p.current_confirmed_count,
                        "weapon": p.weapon, "element": p.element,
                        "return_to_title": p.return_to_title,
                        "reroll_delay": p.reroll_delay,
                    } for p in self.profiles],
                    "selected_id": self.selected_id,
                }, file, indent=2)
            temp_path.replace(self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def create(self, name: str) -> Profile:
        name = validate_character_name(name)
        if any(p.name.casefold() == name.casefold() for p in self.profiles):
            raise ValueError("A profile with that name already exists.")
        for _ in range(100):
            profile = Profile(str(uuid4()), name)
            if not any(p.folder == profile.folder for p in self.profiles) and not profile.output_dir(self.root).exists():
                break
        else:
            raise RuntimeError("Could not allocate a unique profile folder.")
        previous = self.selected_id
        self.profiles.append(profile)
        self.selected_id = profile.id
        try:
            self._save()
        except OSError:
            self.profiles.remove(profile)
            self.selected_id = previous
            raise
        return profile

    def select(self, profile_id: str | None) -> Profile:
        profile = self.get(profile_id)
        previous = self.selected_id
        self.selected_id = profile.id
        try:
            self._save()
        except OSError:
            self.selected_id = previous
            raise
        return profile

    def save_resolved_count(self, profile_id: str | None, count: int) -> None:
        if type(count) is not int or count < 0:
            raise ValueError("Resolved count must be a non-negative integer.")
        profile = self.get(profile_id)
        self.save_capture_settings(profile_id, CaptureSettings(
            profile.max_attempts, count, profile.weapon, profile.element, profile.return_to_title,
            profile.reroll_delay,
        ))

    def save_reroll_delay(self, profile_id: str | None, delay: float) -> Profile:
        delay = validate_reroll_delay(delay)
        profile = self.get(profile_id)
        self.save_capture_settings(profile_id, CaptureSettings(
            profile.max_attempts, profile.current_confirmed_count, profile.weapon,
            profile.element, profile.return_to_title, delay,
        ))
        return self.get(profile_id)

    def save_capture_settings(self, profile_id: str | None, settings: CaptureSettings) -> None:
        profile = self.get(profile_id)
        index = self.profiles.index(profile)
        self.profiles[index] = replace(
            profile, max_attempts=settings.max_attempts,
            current_confirmed_count=settings.current_confirmed_count,
            weapon=settings.weapon, element=settings.element,
            return_to_title=settings.return_to_title,
            reroll_delay=float(settings.reroll_delay),
        )
        try:
            self._save()
        except OSError:
            self.profiles[index] = profile
            raise


def migrate_profile(root: Path, profile: Profile) -> None:
    """Copy and verify all legacy data before removing any original files."""
    destination = profile.output_dir(root)
    copies: list[tuple[Path, Path]] = []
    originals: set[Path] = set()
    overrides: dict[Path, dict[str, dict[str, str]]] = {}
    source_prefix = re.escape(profile.name) + r"_Idx_([1-9][0-9]*)\.png"
    old_root = root / f"{profile.name}_confirmations.json"
    root_records = _read_confirmations(old_root)
    remaining = dict(root_records)

    def add_record(
        folder: Path, key: str, record: dict[str, str], filename_prefix: str,
    ) -> None:
        match = re.fullmatch(source_prefix, Path(key).name, re.IGNORECASE)
        if match is None:
            raise ValueError(f"Unrecognized legacy confirmation key: {key}")
        new_key = (folder.relative_to(root) / capture_path(
            folder, int(match[1]), filename_prefix=filename_prefix,
        ).name).as_posix().casefold()
        target = destination / folder.relative_to(root) / "OCR_Overides.json"
        if target not in overrides:
            overrides[target] = _read_confirmations(target)
        existing = overrides[target].get(new_key)
        if existing is not None and existing != record:
            raise ValueError(f"Conflicting OCR overrides for {key}.")
        overrides[target][new_key] = record

    table = root / character_table_filename(profile.name)
    if table.exists():
        copies.append((table, destination / character_table_filename()))
        originals.add(table)
    for weapon in WEAPONS:
        for element in ELEMENTS:
            folder = capture_folder(root, weapon, element)
            if not folder.is_dir():
                continue
            filename_prefix = profile_capture_prefix(profile.folder, weapon, element)
            for image_folder in (folder, folder / "diagnostics"):
                if not image_folder.is_dir():
                    continue
                for path in image_folder.iterdir():
                    match = re.fullmatch(source_prefix, path.name, re.IGNORECASE)
                    if match:
                        target = capture_path(
                            destination / image_folder.relative_to(root), int(match[1]),
                            filename_prefix=filename_prefix,
                        )
                        copies.append((path, target))
                        originals.add(path)
                    elif image_folder == folder and re.fullmatch(
                        source_prefix + r"\.ocr\.json", path.name, re.IGNORECASE
                    ):
                        add_record(folder, path.name.removesuffix(".ocr.json"), _read_confirmations(path, legacy=True)[""], filename_prefix)
                        originals.add(path)
            old_overrides = folder / f"{profile.name}_OCR_Overides.json"
            if old_overrides.exists():
                for key, record in _read_confirmations(old_overrides).items():
                    add_record(folder, key, record, filename_prefix)
                originals.add(old_overrides)
            folder_key = folder.relative_to(root).as_posix().casefold() + "/"
            for key, record in root_records.items():
                if key.startswith(folder_key):
                    add_record(folder, key, record, filename_prefix)
                    remaining.pop(key)

    for source, target in copies:
        if target.exists() and source.read_bytes() != target.read_bytes():
            raise FileExistsError(f"Migration would overwrite different data: {target}")
    for source, target in copies:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            temp_path = None
            try:
                with NamedTemporaryFile(dir=target.parent, prefix=".migration-", delete=False) as file:
                    temp_path = Path(file.name)
                    with source.open("rb") as original:
                        shutil.copyfileobj(original, file)
                if hashlib.sha256(temp_path.read_bytes()).digest() != hashlib.sha256(source.read_bytes()).digest():
                    raise OSError(f"Migration verification failed for {source}")
                temp_path.replace(target)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)
    for target, records in overrides.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        _save_confirmations(target, records)
    if remaining != root_records:
        if remaining:
            _save_confirmations(old_root, remaining)
        else:
            originals.add(old_root)
    for source in originals:
        source.unlink()
