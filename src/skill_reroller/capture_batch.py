import hashlib
import json
import logging
import re
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2
import numpy as np

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, TABLE_FILE_NAME, WEAPONS
from .weapon_tables import WeaponTables
from .weapon_results import WeaponResults
from .utils import confident_skill
from .skill_library import (
    SkillPicture, SkillPictureLibrary, keep_best_candidate, picture_scores, resolve_candidates,
)


WEAPON_ALIASES = {
    "Great Sword": "GS",
    "Long Sword": "LS",
    "Sword & Shield": "SnS",
    "Dual Blades": "DB",
    "Hammer": "Ha",
    "Hunting Horn": "HH",
    "Lance": "La",
    "Gunlance": "GL",
    "Switch Axe": "SA",
    "Charge Blade": "CB",
    "Insect Glaive": "IG",
    "Light Bowgun": "LBG",
    "Heavy Bowgun": "HBG",
    "Bow": "Bo",
}


def profile_capture_prefix(profile_suffix: str, weapon: str, element: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{6}", profile_suffix):
        raise ValueError("Capture profile suffix must contain six lowercase hexadecimal characters.")
    if weapon not in WEAPONS or weapon not in WEAPON_ALIASES or element not in ELEMENTS:
        raise ValueError("Select a valid weapon type and element with a capture alias.")
    return f"{profile_suffix}_{WEAPON_ALIASES[weapon]}_{element[:2]}_"


def capture_folder(output_dir: Path, weapon: str, element: str) -> Path:
    if weapon not in WEAPONS or element not in ELEMENTS:
        raise ValueError("Select a valid weapon type and element.")
    return output_dir / weapon / element.replace(" / ", " - ")


def validate_character_name(name: str) -> str:
    name = name.strip()
    if not name or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise ValueError("Enter a Character Profile without Windows filename characters or a trailing dot.")
    if len(name) > 100:
        raise ValueError("Character Profile must be 100 characters or fewer.")
    return name


def character_table_filename(character_name: str | None = None) -> str:
    if character_name is None:
        return TABLE_FILE_NAME
    return f"{validate_character_name(character_name)}_{TABLE_FILE_NAME}"


def capture_path(
    folder: Path, index: int, character_name: str | None = None,
    *, filename_prefix: str | None = None,
) -> Path:
    if filename_prefix is not None:
        return folder / f"{validate_character_name(filename_prefix)}{index}.png"
    prefix = (
        f"{validate_character_name(character_name)}_Idx_"
        if character_name is not None else "Run_Index"
    )
    return folder / f"{prefix}{index}.png"


def save_capture(
    folder: Path, index: int, image: np.ndarray, character_name: str | None = None,
    *, filename_prefix: str | None = None,
) -> Path:
    path = capture_path(folder, index, character_name, filename_prefix=filename_prefix)
    if image.size == 0:
        raise ValueError(f"Skill crop is empty at run index {index}.")
    success, data = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not success:
        raise OSError(f"Could not encode {path.name}.")
    temp_path = None
    try:
        with NamedTemporaryFile(
            mode="wb", dir=folder, prefix=".capture-", suffix=".tmp", delete=False
        ) as file:
            temp_path = Path(file.name)
            if file.write(data) != data.nbytes:
                raise OSError(f"Incomplete PNG write: {path}")
        if temp_path.stat().st_size != data.nbytes:
            raise OSError(f"Saved PNG size does not match encoded image: {path}")
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return path


def _read_confirmations(
    path: Path, *, legacy: bool = False
) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as ex:
        raise ValueError(f"Invalid OCR confirmation file: {path}") from ex
    if legacy:
        records = {"": records}
    if not isinstance(records, dict):
        raise ValueError(f"Invalid OCR confirmation file: {path}")
    for record in records.values():
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("sha256"), str)
            or record.get("primary") not in SERIES_SKILLS
            or record.get("secondary") not in GROUP_SKILLS
        ):
            raise ValueError(f"Invalid OCR confirmation file: {path}")
    return records


def _save_confirmations(path: Path, records: dict[str, dict[str, str]]) -> None:
    temp_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=".ocr-", suffix=".tmp", delete=False,
        ) as file:
            temp_path = Path(file.name)
            json.dump(records, file, indent=2)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _migrate_confirmations(
    output_dir: Path, character_name: str | None, destination: Path,
    records: dict[str, dict[str, str]],
) -> None:
    prefix = capture_path(output_dir, 1, character_name).name.removesuffix("1.png")
    legacy_paths = []
    folder = destination.parent
    old_path = output_dir / (
        f"{validate_character_name(character_name)}_confirmations.json"
        if character_name is not None else "confirmations.json"
    )
    old_records = _read_confirmations(old_path)
    folder_key = folder.relative_to(output_dir).as_posix().casefold() + "/"
    migrated = {key: record for key, record in old_records.items() if key.startswith(folder_key)}
    for key, record in migrated.items():
        if key in records and records[key] != record:
            raise ValueError(f"Conflicting OCR confirmations for {key}.")
        records[key] = record
    for path in folder.iterdir():
        if not re.fullmatch(
            re.escape(prefix) + r"[1-9][0-9]*\.png\.ocr\.json",
            path.name, re.IGNORECASE,
        ):
            continue
        record = _read_confirmations(path, legacy=True)[""]
        key = path.with_suffix("").with_suffix("").relative_to(
            output_dir
        ).as_posix().casefold()
        if key in records and records[key] != record:
            raise ValueError(f"Conflicting OCR confirmations for {path.name}.")
        records[key] = record
        legacy_paths.append(path)
    if migrated or legacy_paths:
        _save_confirmations(destination, records)
        for path in legacy_paths:
            path.unlink()
        if migrated:
            remaining = {key: record for key, record in old_records.items() if key not in migrated}
            if remaining:
                _save_confirmations(old_path, remaining)
            else:
                old_path.unlink()


def _read_processed_images(
    path: Path, weapon: str,
) -> dict[str, dict[str, str]]:
    try:
        records = _read_confirmations(path)
        for key, record in records.items():
            element = record.get("element")
            index = record.get("index")
            if (
                not isinstance(key, str)
                or not key.startswith(weapon.casefold() + "/")
                or not isinstance(index, str)
                or not re.fullmatch(r"[1-9][0-9]*", index)
                or element not in ELEMENTS
                or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])
                or record.get("source") not in ("ocr", "manual")
            ):
                raise ValueError("Invalid processed-image record.")
        return records
    except ValueError as ex:
        raise ValueError(f"Invalid processed-image ledger: {path}: {ex}") from ex


def indexed_captures(
    output_dir: Path, weapon: str, element: str, character_name: str | None = None,
    *, profile_suffix: str | None = None,
) -> dict[int, Path]:
    folder = capture_folder(output_dir, weapon, element)
    if not folder.is_dir():
        return {}
    captures: dict[int, Path] = {}
    prefixes = [capture_path(folder, 1, character_name).name.removesuffix("1.png")]
    if profile_suffix is not None:
        prefixes.append(profile_capture_prefix(profile_suffix, weapon, element))
    for prefix in prefixes:
        seen: set[int] = set()
        for path in folder.iterdir():
            match = re.fullmatch(re.escape(prefix) + r"([1-9][0-9]*)\.png", path.name, re.IGNORECASE)
            if match and path.is_file():
                index = int(match[1])
                if index in seen:
                    raise ValueError(f"Duplicate capture index: {path.name}")
                seen.add(index)
                captures[index] = path
    return captures


def is_pending_capture(root: Path, store: WeaponResults, index: int, path: Path) -> bool:
    record = store.records.get(path.relative_to(root).as_posix().casefold())
    return (
        record is None or record["index"] != index
        or record["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()
    )


def process_captures(
    output_dir: Path, weapon: str, element: str, character_name: str | None = None,
    *,
    review_uncertain: Callable[[Path, list[str]], tuple[str, str] | None] | None = None,
    ignore_confirmations: bool = False,
    profile_suffix: str | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    choose_library_picture: Callable[[SkillPicture, SkillPicture], bool] | None = None,
    library: SkillPictureLibrary | None = None,
    library_candidates: dict[tuple[str, str], SkillPicture] | None = None,
    pending_only: bool = False,
    maintain_library: bool = False,
) -> tuple[int, int]:
    """Process captures. In profile mode, catalog one reference picture per skill pair.

    When ``library`` is passed, the caller owns it: candidates accumulate in
    ``library_candidates`` and the caller resolves and saves them.
    """
    from .ocr_handler import OCRHandler

    def report_progress(value: float, message: str) -> None:
        if on_progress is not None:
            on_progress(value, message)

    report_progress(0.0, "Finding capture images...")
    folder = capture_folder(output_dir, weapon, element)
    if not folder.is_dir():
        raise FileNotFoundError(f"No capture folder found: {folder}")
    captures = indexed_captures(output_dir, weapon, element, character_name, profile_suffix=profile_suffix)
    if not captures:
        raise FileNotFoundError(f"No indexed PNG captures found in {folder}.")

    store = WeaponResults(output_dir, profile_suffix, weapon, element) if profile_suffix is not None else None
    if pending_only:
        if store is None:
            raise ValueError("Processing pending PNGs requires a profile.")
        captures = {
            index: path for index, path in captures.items()
            if is_pending_capture(output_dir, store, index, path)
        }
        if not captures:
            return 0, 0

    confirmation_path = folder / (
        f"{validate_character_name(character_name)}_OCR_Overides.json"
        if character_name is not None else "OCR_Overides.json"
    )
    confirmations = _read_confirmations(confirmation_path)
    _migrate_confirmations(output_dir, character_name, confirmation_path, confirmations)
    storage_label = "weapon JSON" if profile_suffix is not None else "weapon tables and ledger"
    report_progress(0.0, f"Loading {storage_label} for {len(captures)} images...")
    ledger_path = output_dir / weapon / (
        f"{validate_character_name(character_name)}_processed_images.json"
        if character_name is not None else "processed_images.json"
    )
    owns_library = library is None
    if store is not None and library is None and (maintain_library or choose_library_picture is not None):
        library = SkillPictureLibrary(output_dir.parent)
        library.seed_from_profile_archives(output_dir)
    if library_candidates is None:
        library_candidates = {}
    ledger: dict[str, dict[str, str]] = {}
    tables = None
    weapon_table = None
    if store is not None:
        if not store.has_ledger and not store.path.exists() and not store.loaded_from_legacy:
            imported_indices: set[int] = set()
            for key, record in _read_processed_images(ledger_path, weapon).items():
                if record["element"] != element:
                    continue
                image = Path(key).name
                expected_folder = capture_folder(output_dir, weapon, record["element"])
                if (
                    not image.lower().endswith(".png")
                    or key != (expected_folder.relative_to(output_dir) / image).as_posix().casefold()
                ):
                    raise ValueError(f"Invalid legacy image path: {key}")
                if int(record["index"]) in imported_indices:
                    raise ValueError(f"Duplicate legacy image index: {key}")
                imported_indices.add(int(record["index"]))
                store.set_result(
                    key, int(record["index"]), record["sha256"],
                    record["primary"], record["secondary"],
                )
    else:
        ledger = _read_processed_images(ledger_path, weapon)
        tables = WeaponTables(output_dir, character_table_filename(character_name))
        weapon_table = tables.for_weapon(weapon)
    logger = logging.getLogger(__name__)
    ocr = None
    results = {}
    reused = 0
    completed = 0

    def finish_image() -> None:
        nonlocal completed
        completed += 1
        report_progress(
            0.9 * completed / len(captures),
            f"Processed {completed} / {len(captures)} images; reused {reused} unchanged results.",
        )

    def record_result(
        index: int, key: str, digest: str, primary: str, secondary: str, source: str,
        texts: list[str] | None = None,
    ) -> None:
        results[index] = f"{primary}+{secondary}"
        ledger[key] = {
            "sha256": digest, "index": str(index), "element": element,
            "primary": primary, "secondary": secondary, "source": source,
        }
        if store is not None:
            store.set_result(key, index, digest, primary, secondary)
        if store is not None and library is not None:
            picture = SkillPicture(
                primary, secondary, digest, image_bytes, *picture_scores(texts, primary, secondary),
                source if texts is not None else "result",
                f"{output_dir.name} / {weapon} / {element} / iterator {index}",
            )
            if library.offer(picture) in ("better", "unscored"):
                keep_best_candidate(library_candidates, picture)
        finish_image()

    for index, path in sorted(captures.items()):
        image_bytes = path.read_bytes()
        digest = hashlib.sha256(image_bytes).hexdigest()
        key = path.relative_to(output_dir).as_posix().casefold()
        if not ignore_confirmations:
            confirmed = confirmations.get(key)
            if confirmed is not None and confirmed["sha256"] == digest:
                reused += 1
                record_result(index, key, digest, confirmed["primary"], confirmed["secondary"], "manual")
                continue
            cached: tuple[str, str, str] | None = None
            if store is not None:
                saved = store.records.get(key)
                if saved is not None and saved["index"] == index and saved["sha256"] == digest:
                    cached = saved["primary"], saved["secondary"], "ocr"
            else:
                processed = ledger.get(key)
                if (
                    processed is not None and processed["sha256"] == digest
                    and processed["index"] == str(index) and processed["element"] == element
                    and weapon_table is not None
                    and weapon_table.data.get(index, {}).get(f"{weapon}_{element}")
                    == f"{processed['primary']}+{processed['secondary']}"
                ):
                    cached = processed["primary"], processed["secondary"], processed["source"]
            if cached is not None:
                reused += 1
                record_result(index, key, digest, *cached)
                continue
        ledger.pop(key, None)
        data = np.frombuffer(image_bytes, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        report_progress(
            0.9 * completed / len(captures),
            f"Reading image {completed + 1} / {len(captures)}: {path.name}",
        )
        if ocr is None and image is not None:
            ocr = OCRHandler()
        texts = ocr.extract_text(image, skill_lines=True) if image is not None else []
        if len(texts) == 2:
            primary = confident_skill(texts[0], SERIES_SKILLS)
            secondary = confident_skill(texts[1], GROUP_SKILLS)
            if primary is not None and secondary is not None:
                record_result(index, key, digest, primary, secondary, "ocr", texts)
                continue
        if review_uncertain is not None and image is not None:
            report_progress(
                0.9 * completed / len(captures),
                f"Waiting for OCR review: {path.name}",
            )
            corrected = review_uncertain(path, texts)
            if corrected is not None:
                primary, secondary = corrected
                if primary not in SERIES_SKILLS or secondary not in GROUP_SKILLS:
                    raise ValueError(f"Invalid confirmed skills for {path.name}.")
                confirmations[key] = {
                    "sha256": digest, "primary": primary, "secondary": secondary,
                }
                _save_confirmations(confirmation_path, confirmations)
                record_result(index, key, digest, primary, secondary, "manual", texts)
                continue
        logger.warning(
            "Skipped %s: both skills must exceed 90%% similarity or be confirmed; read %r",
            path, texts,
        )
        finish_image()

    if store is not None:
        report_progress(0.9, f"Saving {store.path.name}...")
        store.save()
    if store is not None and library is not None:
        unscored = [
            pair for pair in library_candidates
            if (current := library.get(*pair)) is not None and current.score is None
        ]
        for count, pair in enumerate(unscored, 1):
            report_progress(0.92, f"Scoring skill picture reference {count} / {len(unscored)}...")
            reference = library.get(*pair)
            assert reference is not None
            image = cv2.imdecode(np.frombuffer(reference.png, dtype=np.uint8), cv2.IMREAD_COLOR)
            if ocr is None:
                ocr = OCRHandler()
            library.set_scores(*pair, picture_scores(
                ocr.extract_text(image, skill_lines=True), *pair,
            ))
        if owns_library:
            report_progress(0.95, "Reviewing and saving the skill picture library...")
            resolve_candidates(library, library_candidates, choose_library_picture)
            library.save()
    elif store is None:
        assert weapon_table is not None and tables is not None
        report_progress(0.9, f"Saving {weapon} CSV...")
        if results:
            weapon_table.update_indexed_results(weapon, element, results)
        report_progress(0.94, "Rebuilding combined profile CSV...")
        tables.rebuild_combined()
        report_progress(0.98, f"Saving {weapon} processed-image ledger...")
        _save_confirmations(ledger_path, ledger)
    report_progress(
        1.0, f"Finished: {len(results)} results, {len(captures) - len(results)} skipped; "
        f"reused {reused} unchanged results.",
    )
    logger.info(
        "Processed %s images for %s / %s; reused %s unchanged results.",
        len(captures), weapon, element, reused,
    )
    return len(results), len(captures) - len(results)
