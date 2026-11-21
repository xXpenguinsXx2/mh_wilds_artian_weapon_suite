"""Community master table compiled from profile submissions.

Profile iterators start wherever the profile was created, so they say nothing about the
in-game position. Submissions are therefore aligned to the master by their skill patterns:
each Plus5Hash window (6 consecutive pairs in one weapon/element) that also appears in the
master votes for an offset ``master_iterator - profile_iterator``. One offset that survives the
overlap check and has windows in at least MIN_LINK_COLUMNS columns links automatically (until a
later compile finds too many disagreements); fewer columns queue the submission for review.

The master folder is plain files so it can be a clone of a shared GitHub repository:
    submissions/<profile uuid>.parquet   one [6hash]_gl.parquet per profile
    master_gl.parquet                    compiled table (Unknown where nobody has data)
    master_gl.csv                        matching copy for spot checks
    master_links.json                    link status and offset for every submission
    master_conflicts.json                cells where a linked submission disagreed
    master_review.json                   submissions matching too few columns to auto-link
    approved_links.json                  reviewer-approved {profile uuid: matched window anchor}
"""

import json
import os
import shutil
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq

from .config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from .profile_report import UNKNOWN, WINDOW, build_profile_ledger, window_hashes, write_ledger

# Linked submissions may disagree on at most one cell per this many agreeing cells
# (OCR mistakes); every disagreement is flagged and the master value is kept.
AGREEMENTS_PER_DISAGREEMENT = 10
# Distinct weapon/element columns with matching windows needed to link without review.
MIN_LINK_COLUMNS = 5

COLUMNS = {f"{weapon}_{element}": weapon for weapon in WEAPONS for element in ELEMENTS}

Cell = tuple[str, int]
Pair = tuple[str, str]


@dataclass
class Alignment:
    offset: int
    windows: int
    columns: int
    agreements: int
    disagreements: int
    weapons: int
    anchor: dict | None = None


@dataclass
class LinkResult:
    profile_id: str
    status: str  # base, linked, review, pending, ambiguous, conflicting
    offset: int | None = None
    windows: int = 0
    columns: int = 0
    agreements: int = 0
    disagreements: int = 0
    weapons: int = 0
    cells: int = 0
    added: int = 0
    note: str = ""
    anchor: dict | None = None


@dataclass
class CompileReport:
    path: Path
    cells: int
    first_iterator: int | None
    last_iterator: int | None
    links: list[LinkResult] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
    reviews: list[LinkResult] = field(default_factory=list)

    def link(self, profile_id: str) -> LinkResult | None:
        return next((link for link in self.links if link.profile_id == profile_id), None)


def read_profile_cells(path: Path) -> dict[Cell, Pair]:
    """Read known (column, iterator) -> (primary, secondary) cells from a profile parquet."""
    return _table_cells(pq.read_table(path), path.name)


def _table_cells(table: pa.Table, name: str) -> dict[Cell, Pair]:
    if "Iterator" not in table.column_names:
        raise ValueError(f"{name} has no Iterator column.")
    indices = table["Iterator"].to_pylist()
    names = set(table.column_names)
    cells: dict[Cell, Pair] = {}
    for column in COLUMNS:
        primary_name, secondary_name = f"{column}_Primary", f"{column}_Secondary"
        if primary_name not in names or secondary_name not in names:
            continue
        for iterator, primary, secondary in zip(
            indices, table[primary_name].to_pylist(), table[secondary_name].to_pylist(), strict=True,
        ):
            if primary in (None, UNKNOWN) or secondary in (None, UNKNOWN):
                continue
            if type(iterator) is not int or primary not in SERIES_SKILLS or secondary not in GROUP_SKILLS:
                raise ValueError(f"Invalid cell in {name}: {column} at {iterator}.")
            cells[(column, iterator)] = (primary, secondary)
    return cells


def plus_windows(cells: dict[Cell, Pair]) -> dict[tuple[str, str], list[int]]:
    """Map (column, Plus5Hash) to the iterators whose 6-row window has that hash."""
    by_column: dict[str, dict[int, Pair]] = defaultdict(dict)
    for (column, iterator), pair in cells.items():
        by_column[column][iterator] = pair
    windows: dict[tuple[str, str], list[int]] = defaultdict(list)
    for column, pairs in by_column.items():
        iterators = sorted(pairs)
        plus, _ = window_hashes(pairs, iterators)
        for iterator, digest in zip(iterators, plus):
            if digest is not None:
                windows[(column, digest)].append(iterator)
    return windows


def align(
    fragment: dict[Cell, Pair], master: dict[Cell, Pair],
    master_windows: dict[tuple[str, str], list[int]] | None = None,
) -> tuple[str, Alignment | None]:
    """Place ``fragment`` onto ``master`` using matching Plus5Hash windows.

    Every window (6 consecutive known pairs in one weapon/element) whose hash also appears
    in the master votes for ``master_iterator - profile_iterator``. Compare each candidate's
    full overlap and reject offsets with too many disagreements. Multiple surviving offsets
    are ambiguous. A unique survivor links when its windows span at least MIN_LINK_COLUMNS
    weapon/element columns, else it needs review.
    Returns (status, alignment) with status linked, review, ambiguous, conflicting or pending.
    """
    if master_windows is None:
        master_windows = plus_windows(master)
    votes: Counter[int] = Counter()
    matched_columns: dict[int, set[str]] = defaultdict(set)
    anchors: dict[int, dict] = {}
    for key, iterators in sorted(plus_windows(fragment).items()):
        for master_iterator in master_windows.get(key, ()):
            for iterator in iterators:
                offset = master_iterator - iterator
                votes[offset] += 1
                matched_columns[offset].add(key[0])
                if offset not in anchors:
                    anchors[offset] = {"column": key[0], "profile_iterator": iterator, "plus5hash": key[1]}
    if not votes:
        return "pending", None
    survivor = None
    for offset, windows in votes.items():
        agree_weapons, agreements, disagreements = set(), 0, 0
        for (column, iterator), pair in fragment.items():
            known = master.get((column, iterator + offset))
            if known is None:
                continue
            if known == pair:
                agreements += 1
                agree_weapons.add(COLUMNS[column])
            else:
                disagreements += 1
        alignment = Alignment(
            offset, windows, len(matched_columns[offset]), agreements, disagreements,
            len(agree_weapons), anchors[offset],
        )
        if disagreements * AGREEMENTS_PER_DISAGREEMENT > agreements:
            if len(votes) == 1:
                return "conflicting", alignment
            continue
        if survivor is not None:
            return "ambiguous", None
        survivor = alignment
    if survivor is None:
        return "conflicting", None
    return ("review" if survivor.columns < MIN_LINK_COLUMNS else "linked"), survivor


def _approval_holds(approval: dict | None, offset: int, master_windows) -> bool:
    # Anchored to a matched window, not an offset, so a new base or shift keeps approvals valid.
    if not approval:
        return False
    key = (approval["column"], approval["plus5hash"])
    return any(
        master_iterator - approval["profile_iterator"] == offset
        for master_iterator in master_windows.get(key, ())
    )


def _write_atomic(folder: Path, name: str, write) -> Path:
    path = folder / name
    with NamedTemporaryFile(dir=folder, prefix=f".{name}.", suffix=".tmp", delete=False) as file:
        temp = Path(file.name)
    try:
        write(temp)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def _write_json(folder: Path, name: str, data) -> Path:
    return _write_atomic(
        folder, name,
        lambda temp: temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8"),
    )


@dataclass(frozen=True)
class MasterUpdate:
    path: Path
    status: str
    alignment: Alignment | None
    added: int = 0
    shift: int = 0
    original: bytes = field(default=b"", repr=False)
    table: pa.Table | None = field(default=None, repr=False)

    def apply(self) -> None:
        if self.table is None:
            raise ValueError("There is no linked update to save.")
        if self.path.read_bytes() != self.original:
            raise ValueError("The master changed after this preview. Check the link again.")
        _write_atomic(
            self.path.parent, f"{self.path.stem}.previous.parquet",
            lambda temp: temp.write_bytes(self.original),
        )
        write_ledger(self.table, self.path)


def preview_master_update(root: Path, master_path: Path) -> MasterUpdate:
    """Align the current profile to the existing master without writing either ledger."""
    if not master_path.is_file():
        raise ValueError(f"Master ledger not found: {master_path}")
    original = master_path.read_bytes()
    table = pq.read_table(pa.BufferReader(original))
    master = _table_cells(table, master_path.name)
    indices = table["Iterator"].to_pylist()
    if any(type(i) is not int or i < 1 for i in indices) or len(set(indices)) != len(indices):
        raise ValueError(f"{master_path.name} contains invalid or duplicate iterators.")
    if not master:
        raise ValueError("The master ledger has no known results to link against.")
    fragment = _table_cells(build_profile_ledger(root), root.name)
    status, alignment = align(fragment, master)
    if status != "linked" or alignment is None:
        return MasterUpdate(master_path, status, alignment)

    additions: dict[str, dict[int, Pair]] = defaultdict(dict)
    for (column, i), pair in fragment.items():
        target = i + alignment.offset
        if (column, target) not in master:
            additions[column][target] = pair
    if not additions:
        return MasterUpdate(master_path, status, alignment)

    new_positions = [i for pairs in additions.values() for i in pairs]
    shift = 1 - min(1, min(new_positions))
    old_rows = {i: row for row, i in enumerate(indices)}
    positions = list(range(1 - shift, max(max(indices), max(new_positions)) + 1))
    updated = table.take(pa.array([old_rows.get(i) for i in positions], pa.int64()))

    def set_column(table: pa.Table, name: str, values: pa.Array) -> pa.Table:
        idx = table.schema.get_field_index(name)
        if idx < 0:
            return table.append_column(name, values)
        field = table.schema.field(idx)
        return table.set_column(idx, field, values.cast(field.type))

    updated = set_column(updated, "Iterator", pa.array([i + shift for i in positions], pa.int64()))
    known_by_column: dict[str, dict[int, Pair]] = defaultdict(dict)
    for (column, i), pair in master.items():
        if column in additions:
            known_by_column[column][i] = pair
    for column, pairs in additions.items():
        for side, suffix in enumerate(("Primary", "Secondary")):
            name = f"{column}_{suffix}"
            values = updated[name].to_pylist() if name in updated.column_names else [UNKNOWN] * len(positions)
            for i, pair in pairs.items():
                values[i - positions[0]] = pair[side]
            updated = set_column(updated, name, pa.array(values, pa.string()))
        known = known_by_column[column] | pairs
        plus, minus = window_hashes(known, positions)
        updated = set_column(updated, f"{column}_Plus{WINDOW}Hash", pa.array(plus, pa.string()))
        updated = set_column(updated, f"{column}_Minus{WINDOW}Hash", pa.array(minus, pa.string()))
    return MasterUpdate(master_path, status, alignment, len(new_positions), shift, original, updated)


class MasterStore:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.submissions = self.folder / "submissions"

    def submit(self, profile_id: str, profile_parquet: Path) -> Path:
        profile_id = str(UUID(profile_id))
        cells = read_profile_cells(profile_parquet)
        if not cells:
            raise ValueError("The profile parquet has no known results to submit.")
        self.submissions.mkdir(parents=True, exist_ok=True)
        return _write_atomic(
            self.submissions, f"{profile_id}.parquet",
            lambda temp: shutil.copyfile(profile_parquet, temp),
        )

    def approvals(self) -> dict[str, dict]:
        path = self.folder / "approved_links.json"
        if not path.is_file():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(
            isinstance(value, dict) and type(value.get("profile_iterator")) is int
            and isinstance(value.get("column"), str) and isinstance(value.get("plus5hash"), str)
            for value in data.values()
        ):
            raise ValueError(
                "approved_links.json must map profile UUIDs to anchors copied from master_review.json."
            )
        return data

    def approve(self, profile_id: str) -> Path:
        """Approve the queued link listed for ``profile_id`` in master_review.json."""
        profile_id = str(UUID(profile_id))
        path = self.folder / "master_review.json"
        queued = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
        entry = next((item for item in queued if item.get("profile_id") == profile_id), None)
        if entry is None or not entry.get("anchor"):
            raise ValueError("That profile is not waiting for review. Compile the master first.")
        approvals = self.approvals()
        approvals[profile_id] = entry["anchor"]
        return _write_json(self.folder, "approved_links.json", approvals)

    def submission_ids(self) -> list[str]:
        if not self.submissions.is_dir():
            return []
        ids = []
        for path in sorted(self.submissions.glob("*.parquet")):
            try:
                ids.append(str(UUID(path.stem)))
            except ValueError:
                continue
        return ids

    def compile(self) -> CompileReport:
        fragments = {
            profile_id: read_profile_cells(self.submissions / f"{profile_id}.parquet")
            for profile_id in self.submission_ids()
        }
        fragments = {profile_id: cells for profile_id, cells in fragments.items() if cells}
        if not fragments:
            raise ValueError("No profile submissions in the master folder yet.")
        approvals = self.approvals()

        order = sorted(fragments, key=lambda profile_id: (-len(fragments[profile_id]), profile_id))
        base = order[0]
        master: dict[Cell, Pair] = dict(fragments[base])
        sources: dict[Cell, set[str]] = {cell: {base} for cell in master}
        links = {base: LinkResult(base, "base", 0, cells=len(master), added=len(master))}
        conflicts: list[dict] = []
        unlinked = order[1:]
        # A newly linked submission can bridge others, so retry until nothing changes.
        progressed = True
        while progressed and unlinked:
            progressed = False
            master_windows = plus_windows(master)
            for profile_id in list(unlinked):
                cells = fragments[profile_id]
                status, alignment = align(cells, master, master_windows)
                approved = status == "review" and _approval_holds(
                    approvals.get(profile_id), alignment.offset, master_windows,
                )
                if status != "linked" and not approved:
                    links[profile_id] = LinkResult(
                        profile_id, status, alignment.offset if status == "review" else None,
                        cells=len(cells),
                        **({
                            "anchor": alignment.anchor,
                            "windows": alignment.windows,
                            "columns": alignment.columns,
                            "agreements": alignment.agreements,
                            "disagreements": alignment.disagreements,
                            "weapons": alignment.weapons,
                        } if alignment else {}),
                        note={
                            "pending": f"No {WINDOW + 1}-row window (Plus{WINDOW}Hash) matches the master yet.",
                            "ambiguous": "More than one offset passes the overlap check.",
                            "conflicting": "Every matching offset disagrees on too many overlapping cells.",
                            "review": (
                                f"Matching windows span {alignment.columns if alignment else 0} "
                                f"weapon/element column(s); {MIN_LINK_COLUMNS} link automatically. "
                                "Queued in master_review.json until approved."
                            ),
                        }[status],
                    )
                    continue
                added = 0
                for (column, iterator), pair in cells.items():
                    cell = (column, iterator + alignment.offset)
                    known = master.get(cell)
                    if known is None:
                        master[cell] = pair
                        sources[cell] = {profile_id}
                        added += 1
                    elif known == pair:
                        sources[cell].add(profile_id)
                    else:
                        conflicts.append({
                            "column": column, "master_iterator": cell[1],
                            "profile_id": profile_id, "profile_iterator": iterator,
                            "master": list(known), "submitted": list(pair),
                        })
                links[profile_id] = LinkResult(
                    profile_id, "linked", alignment.offset, alignment.windows, alignment.columns,
                    alignment.agreements, alignment.disagreements, alignment.weapons, len(cells),
                    added, "Approved by review." if approved else "", alignment.anchor,
                )
                unlinked.remove(profile_id)
                progressed = True
                master_windows = plus_windows(master)

        # Normalize master iterators to start at 1 and keep offsets consistent.
        shift = 1 - min(iterator for _, iterator in master)
        for link in links.values():
            if link.offset is not None:
                link.offset += shift
        for conflict in conflicts:
            conflict["master_iterator"] += shift
        master = {(column, iterator + shift): pair for (column, iterator), pair in master.items()}
        sources = {(column, iterator + shift): ids for (column, iterator), ids in sources.items()}
        last = max(iterator for _, iterator in master)
        iterators = list(range(1, last + 1))
        columns: dict[str, pa.Array] = {"Iterator": pa.array(iterators, pa.int64())}
        for column in COLUMNS:
            for name, value in (
                ("Primary", lambda cell: master[cell][0]),
                ("Secondary", lambda cell: master[cell][1]),
                ("Sources", lambda cell: ",".join(sorted(p[-6:] for p in sources[cell]))),
            ):
                columns[f"{column}_{name}"] = pa.array([
                    value((column, i)) if (column, i) in master else UNKNOWN for i in iterators
                ], pa.string())
            plus, minus = window_hashes(
                {i: pair for (name, i), pair in master.items() if name == column}, iterators,
            )
            columns[f"{column}_Plus{WINDOW}Hash"] = pa.array(plus, pa.string())
            columns[f"{column}_Minus{WINDOW}Hash"] = pa.array(minus, pa.string())

        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "master_gl.parquet"
        write_ledger(pa.table(columns), path)
        ordered = [links[profile_id] for profile_id in order]
        _write_json(self.folder, "master_links.json", {
            "rule": {
                "match": f"Plus{WINDOW}Hash windows in the same weapon/element; one offset must pass overlap",
                "min_link_columns": MIN_LINK_COLUMNS,
                "review": "fewer matching columns wait in master_review.json until their anchor "
                "is copied to approved_links.json",
                "agreements_per_disagreement": AGREEMENTS_PER_DISAGREEMENT,
                "offset": "master_iterator = profile_iterator + offset",
            },
            "submissions": [asdict(link) for link in ordered],
        })
        _write_json(self.folder, "master_conflicts.json", conflicts)
        reviews = [link for link in ordered if link.status == "review"]
        _write_json(self.folder, "master_review.json", [asdict(link) for link in reviews])
        return CompileReport(path, len(master), 1, last, ordered, conflicts, reviews)


def describe_link(link: LinkResult | None, report: CompileReport) -> str:
    if link is None:
        return "This profile has no submission in the master folder."
    if link.status == "review":
        return (
            f"Submitted for review: Plus{WINDOW}Hash windows match the master at one offset in "
            f"{link.columns} weapon/element column(s) ({link.agreements} agreeing, "
            f"{link.disagreements} disagreeing cells), but {MIN_LINK_COLUMNS} are needed to link "
            "automatically. It is listed in master_review.json and links once approved, or "
            f"automatically once {MIN_LINK_COLUMNS} columns match."
        )
    if link.offset is None:
        detail = (
            f" Matched {link.windows} window(s); {link.agreements} agreeing and "
            f"{link.disagreements} disagreeing cells." if link.windows else ""
        )
        return (
            f"Not linked yet ({link.status}): {link.note}{detail} "
            "It stays in the master folder and is retried on every compile."
        )
    sign = "+" if link.offset >= 0 else "-"
    gained = report.cells - link.cells
    text = (
        f"Linked: your iterator N is master iterator N {sign} {abs(link.offset)}. "
        if link.status == "linked" else
        f"This profile is the master's base (iterator N is master iterator N {sign} {abs(link.offset)}). "
    )
    if link.status == "linked":
        text += (
            f"Matched {link.windows} Plus{WINDOW}Hash window(s) in {link.columns} "
            f"weapon/element column(s); {link.agreements} cells agree across {link.weapons} "
            f"weapon(s); {link.disagreements} flagged disagreement(s). {link.note} "
        )
    return text + (
        f"Contributed {link.added} new cell(s); the master knows {max(0, gained)} cell(s) "
        "your profile does not."
    )
