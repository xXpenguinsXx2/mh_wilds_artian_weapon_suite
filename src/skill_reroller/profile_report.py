import hashlib
import os
from collections.abc import Callable, Collection
from pathlib import Path
from tempfile import NamedTemporaryFile

import pyarrow as pa
import pyarrow.csv as arrow_csv
import pyarrow.parquet as pq

from .capture_batch import indexed_captures, is_pending_capture, process_captures
from .config import ELEMENTS, WEAPONS
from .skill_library import SkillPicture, SkillPictureLibrary, resolve_candidates
from .weapon_results import MASTER_FIELDS, UNKNOWN, WeaponResults, load_profile_results


def pending_profile_captures(root: Path) -> dict[tuple[str, str], int]:
    pending = {}
    for weapon in WEAPONS:
        for element in ELEMENTS:
            captures = indexed_captures(root, weapon, element, profile_suffix=root.name)
            if not captures:
                continue
            store = WeaponResults(root, root.name, weapon, element)
            count = sum(is_pending_capture(root, store, index, path) for index, path in captures.items())
            if count:
                pending[weapon, element] = count
    return pending


def process_profile_captures(
    root: Path,
    *,
    review_uncertain: Callable[[Path, list[str]], tuple[str, str] | None],
    on_progress: Callable[[float, str], None],
    choose_library_picture: Callable[[SkillPicture, SkillPicture], bool] | None = None,
    selected_groups: Collection[tuple[str, str]] | None = None,
) -> tuple[int, int]:
    if selected_groups is not None and not selected_groups:
        raise ValueError("Select at least one weapon and element to process.")
    batches = [
        (weapon, element) for weapon in WEAPONS for element in ELEMENTS
        if (selected_groups is None or (weapon, element) in selected_groups)
        and indexed_captures(root, weapon, element, profile_suffix=root.name)
    ]
    if not batches:
        raise FileNotFoundError(f"No indexed captures found for profile {root.name}.")

    imported = skipped = 0
    library = SkillPictureLibrary(root.parent) if choose_library_picture is not None else None
    if library is not None:
        library.seed_from_profile_archives(root)
    candidates: dict[tuple[str, str], SkillPicture] = {}
    for batch_index, (weapon, element) in enumerate(batches):
        def progress(value: float, message: str) -> None:
            on_progress(
                (batch_index + value) / len(batches),
                f"{weapon} / {element}: {message}",
            )

        updated, ignored = process_captures(
            root, weapon, element, profile_suffix=root.name,
            review_uncertain=review_uncertain, on_progress=progress,
            library=library, library_candidates=candidates,
            pending_only=selected_groups is not None,
        )
        imported += updated
        skipped += ignored
        if library is not None:
            library.save()

    if library is not None:
        on_progress(1.0, "Reviewing and saving the skill picture library...")
        resolve_candidates(library, candidates, choose_library_picture)
        library.save()
    on_progress(1.0, "Profile captures processed.")
    return imported, skipped


def generate_profile_report(root: Path) -> Path:
    table = load_profile_results(root)
    if not table.data:
        raise ValueError("No results found. Process profile captures or enter results in No OCR mode.")
    table.filepath = root / f"{root.name}_report.csv"
    table.save_table()
    return table.filepath


WINDOW = 5


def window_hashes(
    pairs: dict[int, tuple[str, str]], iterators: list[int], window: int = WINDOW,
) -> tuple[list[str | None], list[str | None]]:
    """SHA-256 of each row's pair joined with the next (Plus) or previous (Minus) ``window`` pairs.

    Pairs are always joined in ascending iterator order, so a row's Plus hash equals the
    Minus hash ``window`` rows later. A hash is None (never joinable) unless every pair in
    its window is known.
    """
    def digest(start: int) -> str | None:
        cells = [pairs.get(i) for i in range(start, start + window + 1)]
        if any(cell is None for cell in cells):
            return None
        text = "|".join(f"{primary}+{secondary}" for primary, secondary in cells)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    return [digest(i) for i in iterators], [digest(i - window) for i in iterators]


def write_ledger(table: pa.Table, path: Path) -> None:
    """Write the Parquet and its matching CSV before replacing either export."""
    staged: dict[Path, Path] = {}
    try:
        for target in (path, path.with_suffix(".csv")):
            with NamedTemporaryFile(
                dir=target.parent, prefix=f".{target.name}.", suffix=".tmp", delete=False,
            ) as file:
                staged[target] = Path(file.name)
        pq.write_table(table, staged[path])
        arrow_csv.write_csv(table, staged[path.with_suffix(".csv")])
        for target, temp in staged.items():
            os.replace(temp, target)
    finally:
        for temp in staged.values():
            temp.unlink(missing_ok=True)


def build_profile_ledger(root: Path) -> pa.Table:
    """Build the ledger from processed results, including active JSON deltas.

    Each iterator from 1 to the highest explored index gets one row and every configured
    weapon/element gets its columns; anything not yet explored is "Unknown".
    """
    columns: dict[str, dict[int, str]] = {}
    highest = 0
    for weapon in WEAPONS:
        for element in ELEMENTS:
            results = WeaponResults(root, root.name, weapon, element)
            values = {name: {} for name, _ in MASTER_FIELDS}
            for key, record in results.records.items():
                index = record["index"]
                highest = max(highest, index)
                for name, field in MASTER_FIELDS:
                    if name in ("Image", "SHA256") and not record["sha256"]:
                        values[name][index] = UNKNOWN
                    else:
                        values[name][index] = key.rsplit("/", 1)[-1] if field is None else record[field]
            for name, _ in MASTER_FIELDS:
                columns[f"{weapon}_{element}_{name}"] = values[name]
    if not highest:
        raise ValueError("No results found. Process profile captures or enter results in No OCR mode.")
    iterators = list(range(1, highest + 1))
    arrays = {"Iterator": pa.array(iterators, pa.int64())}
    for weapon in WEAPONS:
        for element in ELEMENTS:
            prefix = f"{weapon}_{element}"
            for name, _ in MASTER_FIELDS:
                values = columns[f"{prefix}_{name}"]
                arrays[f"{prefix}_{name}"] = pa.array(
                    [values.get(i, UNKNOWN) for i in iterators], pa.string(),
                )
            primaries, secondaries = columns[f"{prefix}_Primary"], columns[f"{prefix}_Secondary"]
            plus, minus = window_hashes(
                {i: (primaries[i], secondaries[i]) for i in primaries}, iterators,
            )
            arrays[f"{prefix}_Plus{WINDOW}Hash"] = pa.array(plus, pa.string())
            arrays[f"{prefix}_Minus{WINDOW}Hash"] = pa.array(minus, pa.string())
    return pa.table(arrays)


def generate_master_parquet(root: Path) -> Path:
    """Save the merged profile ledger as [6hash]_gl.parquet and CSV."""
    table = build_profile_ledger(root)
    path = root / f"{root.name}_gl.parquet"
    write_ledger(table, path)
    return path


def compactable_result_files(root: Path) -> dict[Path, bytes]:
    """Snapshot only per-element JSONs whose records are already in the ledger."""
    ledger_path = root / f"{root.name}_gl.parquet"
    if not ledger_path.is_file():
        return {}
    candidates = {}
    for weapon in WEAPONS:
        for element in ELEMENTS:
            safe_element = element.replace(" / ", " - ")
            path = root / weapon / safe_element / f"{root.name}_{weapon}_{safe_element}.json"
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                continue
            before = path.read_bytes()
            results = WeaponResults(root, root.name, weapon, element)
            if (
                results.has_ledger and path.read_bytes() == before
                and all(results.base_records.get(key) == record for key, record in results.json_records.items())
            ):
                candidates[path] = hashlib.sha256(before).digest()
    return candidates


def archive_compacted_results(root: Path, candidates: dict[Path, bytes]) -> tuple[int, int]:
    current = compactable_result_files(root)
    archived = 0
    for path, digest in candidates.items():
        if current.get(path) != digest:
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).digest() != digest:
            continue
        folder = path.parent / "archive"
        folder.mkdir(exist_ok=True)
        if folder.is_symlink() or folder.resolve().parent != path.parent.resolve():
            raise ValueError(f"Archive folder is outside the weapon/element folder: {folder}")
        part = 1
        while True:
            destination = folder / f"{path.stem}_part_{part}.json"
            try:
                file = destination.open("xb")
            except FileExistsError:
                part += 1
                continue
            try:
                with file:
                    file.write(data)
                if destination.read_bytes() != data:
                    raise OSError(f"Could not verify the archived copy: {destination}")
            except OSError:
                destination.unlink(missing_ok=True)
                raise
            break
        if path.read_bytes() == data:
            path.unlink()
            archived += 1
    return archived, len(candidates) - archived


def process_profile_report(
    root: Path,
    *,
    review_uncertain: Callable[[Path, list[str]], tuple[str, str] | None],
    on_progress: Callable[[float, str], None],
    choose_library_picture: Callable[[SkillPicture, SkillPicture], bool] | None = None,
) -> tuple[Path, int, int]:
    imported, skipped = process_profile_captures(
        root, review_uncertain=review_uncertain,
        on_progress=lambda value, message: on_progress(0.95 * value, message),
        choose_library_picture=choose_library_picture,
    )
    on_progress(0.95, "Compiling profile report...")
    path = generate_profile_report(root)
    on_progress(1.0, f"Saved {path.name}")
    return path, imported, skipped
