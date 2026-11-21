import json
import re
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypedDict

import pyarrow.parquet as pq

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from .table_manager import TableManager


class SkillResult(TypedDict):
    sha256: str
    index: int
    primary: str
    secondary: str


UNKNOWN = "Unknown"
MASTER_FIELDS = (("Primary", "primary"), ("Secondary", "secondary"), ("Image", None), ("SHA256", "sha256"))


def valid_result_image(basename: str, index: int, digest: str) -> bool:
    if "\\" in basename or ":" in basename or Path(basename).name != basename:
        return False
    if digest == "":
        return basename == f"{index}.manual"
    return basename.endswith(".png") and bool(re.fullmatch(r"[0-9a-f]{64}", digest))


@lru_cache(maxsize=2)
def _read_ledger(path: Path, version: tuple[int, ...]):
    columns = ["Iterator"] + [
        f"{weapon}_{element}_{name}"
        for weapon in WEAPONS for element in ELEMENTS for name, _ in MASTER_FIELDS
    ]
    return pq.read_table(path, columns=columns)


def available_profile_scopes(root: Path, profile: str) -> set[tuple[str, str]]:
    """Return weapon/element scopes containing saved ledger or JSON results."""
    return {
        (weapon, element) for weapon in WEAPONS for element in ELEMENTS
        if WeaponResults(root, profile, weapon, element).records
    }


def load_profile_results(root: Path) -> TableManager:
    """Build an in-memory search view without reading or writing CSV files."""
    table = TableManager(root, load_existing=False)
    for weapon in WEAPONS:
        for element in ELEMENTS:
            results = WeaponResults(root, root.name, weapon, element)
            if not results.records:
                continue
            column = f"{weapon}_{element}"
            table.headers.append(column)
            for record in results.records.values():
                table.data.setdefault(record["index"], {})[column] = (
                    f"{record['primary']}+{record['secondary']}"
                )
    return table


class WeaponResults:
    def __init__(self, root: Path, profile: str, weapon: str, element: str):
        if (
            not re.fullmatch(r"[0-9a-f]{6}", profile)
            or weapon not in WEAPONS or element not in ELEMENTS
        ):
            raise ValueError("Invalid profile code, weapon, or element.")
        self.profile = profile
        self.weapon = weapon
        self.element = element
        safe_element = element.replace(" / ", " - ")
        filename = f"{profile}_{weapon}_{safe_element}.json"
        self.path = root / weapon / safe_element / filename
        ledger_path = root / f"{profile}_gl.parquet"
        try:
            stamp = ledger_path.stat()
        except FileNotFoundError:
            stamp = None
        self.has_ledger = stamp is not None
        self.records: dict[str, SkillResult] = {}
        self._paths_by_index: dict[int, str] = {}
        self._load_json(root, filename, safe_element)
        self.json_records = self.records.copy() if self.path.is_file() else {}
        self.base_records: dict[str, SkillResult] = {}
        if stamp is not None:
            overlay = self.records
            self.records = {}
            self._paths_by_index = {}
            try:
                table = _read_ledger(
                    ledger_path, (stamp.st_ino, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns),
                )
                prefix = f"{weapon}_{element}"
                names = ["Iterator", *(f"{prefix}_{name}" for name, _ in MASTER_FIELDS)]
                for index, primary, secondary, image, digest in zip(
                    *(table[name].to_pylist() for name in names), strict=True,
                ):
                    if all(value == UNKNOWN for value in (primary, secondary, image, digest)):
                        continue
                    if (
                        type(index) is not int or index < 1
                        or not isinstance(image, str) or "\\" in image or ":" in image
                        or Path(image).name != image
                    ):
                        raise ValueError(f"Invalid record at {weapon}/{element}/{index}.")
                    if image == UNKNOWN and digest == UNKNOWN:
                        image, digest = f"{index}.manual", ""
                    key = f"{weapon}/{safe_element}/{image}".casefold()
                    self._add_record(key, index, {"sha256": digest, "primary": primary, "secondary": secondary})
            except (ValueError, KeyError) as ex:
                raise ValueError(f"Invalid profile ledger: {ledger_path}: {ex}") from ex
            self.base_records = self.records.copy()
            for key, record in overlay.items():
                self.set_result(key, record["index"], record["sha256"], record["primary"], record["secondary"])

    def _load_json(self, root: Path, filename: str, safe_element: str) -> None:
        profile, weapon, element = self.profile, self.weapon, self.element
        previous_paths = (root / weapon / filename, root / filename)
        existing_paths = [path for path in previous_paths if path.exists()]
        if self.path.exists():
            if any(path.read_bytes() != self.path.read_bytes() for path in existing_paths):
                raise ValueError(
                    f"Conflicting weapon JSON files exist at {self.path} and a previous location."
                )
            source_path = self.path
            duplicate_paths = existing_paths
            migrate_source = False
            self.loaded_from_legacy = False
        elif existing_paths:
            source_path = existing_paths[0]
            duplicate_paths = existing_paths[1:]
            migrate_source = True
            self.loaded_from_legacy = False
        else:
            source_path = self.path if self.has_ledger else root / weapon / f"{profile}_{weapon}.json"
            duplicate_paths = []
            migrate_source = False
            self.loaded_from_legacy = source_path.exists()
        if source_path.exists():
            try:
                data = json.loads(source_path.read_text(encoding="utf-8"))
                if (
                    not isinstance(data, dict) or type(data.get("schema_version")) is not int
                    or data.get("schema_version") not in (1, 2)
                    or data.get("profile") != profile or data.get("weapon") != weapon
                ):
                    raise ValueError("Invalid metadata.")
                if data["schema_version"] == 2:
                    if (
                        self.loaded_from_legacy or data.get("element") != element
                        or not isinstance(data.get("results"), dict)
                    ):
                        raise ValueError("Invalid element metadata or results.")
                    for key, record in data["results"].items():
                        if (
                            not isinstance(record, dict)
                            or set(record) != {"sha256", "index", "primary", "secondary"}
                            or type(record["index"]) is not int or record["index"] < 1
                        ):
                            raise ValueError("Invalid result fields or index.")
                        self._add_record(key, record["index"], record)
                    self._finish_storage_migration(source_path, duplicate_paths, migrate_source)
                    return
                if not isinstance(data.get("elements"), dict):
                    raise ValueError("Invalid legacy elements.")
                if not self.loaded_from_legacy and (
                    data.get("element") != element or set(data["elements"]) != {element}
                ):
                    raise ValueError("Invalid element metadata.")
                for stored_element, rows in data["elements"].items():
                    if stored_element not in ELEMENTS or not isinstance(rows, dict):
                        raise ValueError("Invalid element data.")
                    for index, record in rows.items():
                        if (
                            not re.fullmatch(r"[1-9][0-9]*", index)
                            or not isinstance(record, dict)
                            or not isinstance(record.get("image"), str)
                            or Path(record["image"]).name != record["image"]
                            or not record["image"].lower().endswith(".png")
                            or record.get("source") not in ("ocr", "manual")
                        ):
                            raise ValueError(f"Invalid result at {stored_element}/{index}.")
                        if stored_element == element:
                            key = (
                                f"{weapon}/{safe_element}/{record['image']}"
                            ).casefold()
                            self._add_record(key, int(index), record)
                        elif (
                            not isinstance(record.get("sha256"), str)
                            or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])
                            or record.get("primary") not in SERIES_SKILLS
                            or record.get("secondary") not in GROUP_SKILLS
                        ):
                            raise ValueError(f"Invalid result at {stored_element}/{index}.")
                self._finish_storage_migration(source_path, duplicate_paths, migrate_source)
            except (ValueError, TypeError) as ex:
                raise ValueError(f"Invalid weapon JSON: {source_path}: {ex}") from ex

    def _finish_storage_migration(
        self, source_path: Path, duplicate_paths: list[Path], migrate_source: bool,
    ) -> None:
        if migrate_source and source_path != self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                if source_path.read_bytes() != self.path.read_bytes():
                    raise ValueError(
                        f"Conflicting weapon JSON files exist at {self.path} and {source_path}."
                    )
                source_path.unlink()
            else:
                source_path.rename(self.path)
        for duplicate_path in duplicate_paths:
            if self.path.read_bytes() != duplicate_path.read_bytes():
                raise ValueError(
                    f"Conflicting weapon JSON files exist at {self.path} and {duplicate_path}."
                )
            duplicate_path.unlink()

    def _add_record(self, key: str, index: int, record: dict) -> None:
        expected_folder = f"{self.weapon}/{self.element.replace(' / ', ' - ')}".casefold()
        parts = key.split("/")
        if (
            len(parts) != 3 or "/".join(parts[:2]) != expected_folder
            or key != key.casefold()
            or type(index) is not int or index < 1
            or key in self.records or index in self._paths_by_index
            or not isinstance(record.get("sha256"), str)
            or not valid_result_image(parts[-1], index, record["sha256"])
            or record.get("primary") not in SERIES_SKILLS
            or record.get("secondary") not in GROUP_SKILLS
        ):
            raise ValueError(f"Invalid or duplicate result at {key}/{index}.")
        self.records[key] = {
            "sha256": record["sha256"], "index": index,
            "primary": record["primary"], "secondary": record["secondary"],
        }
        self._paths_by_index[index] = key

    def find_combinations(
        self, targets: list[tuple[str, str]],
    ) -> list[tuple[str, SkillResult]]:
        """Find exact saved skills, treating a blank side as a wildcard."""
        selected = [(primary, secondary) for primary, secondary in targets if primary or secondary]
        if not selected:
            raise ValueError("Select at least one primary or secondary skill.")
        if any(
            (primary and primary not in SERIES_SKILLS)
            or (secondary and secondary not in GROUP_SKILLS)
            for primary, secondary in selected
        ):
            raise ValueError("Select valid primary and secondary skills.")
        return sorted(
            (
                (key, record) for key, record in self.records.items()
                if any(
                    (not primary or record["primary"] == primary)
                    and (not secondary or record["secondary"] == secondary)
                    for primary, secondary in selected
                )
            ),
            key=lambda item: item[1]["index"],
        )

    def set_result(
        self, key: str, index: int, sha256: str, primary: str, secondary: str,
    ) -> None:
        if key in self.records and self.records[key]["index"] != index:
            del self._paths_by_index[self.records.pop(key)["index"]]
        previous_key = self._paths_by_index.pop(index, None)
        if previous_key is not None:
            del self.records[previous_key]
        self._add_record(key, index, {
            "sha256": sha256, "index": index, "primary": primary, "secondary": secondary,
        })

    def result_at(self, index: int) -> SkillResult | None:
        key = self._paths_by_index.get(index)
        return self.records[key] if key is not None else None

    def set_manual_result(self, index: int, primary: str, secondary: str) -> None:
        if type(index) is not int or index < 1:
            raise ValueError("Result index must be at least 1.")
        if primary not in SERIES_SKILLS or secondary not in GROUP_SKILLS:
            raise ValueError("Select both a primary and a secondary skill.")
        key = self._paths_by_index.get(index)
        if key is not None:
            self.set_result(key, index, self.records[key]["sha256"], primary, secondary)
        else:
            folder = f"{self.weapon}/{self.element.replace(' / ', ' - ')}".casefold()
            self.set_result(f"{folder}/{index}.manual", index, "", primary, secondary)

    def save(self) -> None:
        delta = {key: record for key, record in self.records.items() if self.base_records.get(key) != record}
        if not delta and not self.path.exists() and self.has_ledger:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=".results-", suffix=".tmp", delete=False,
            ) as file:
                temp_path = Path(file.name)
                json.dump({
                    "schema_version": 2, "profile": self.profile, "weapon": self.weapon,
                    "element": self.element,
                    "results": dict(sorted(
                        delta.items(), key=lambda item: item[1]["index"],
                    )),
                }, file, indent=2)
            temp_path.replace(self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
