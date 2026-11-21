from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypedDict

import pyarrow.parquet as pq

from .config import GROUP_SKILLS, SERIES_SKILLS
from .weapon_results import UNKNOWN


class PositionRow(TypedDict):
    index: int
    primary: str
    secondary: str


class PositionFinder:
    """Track candidate current indices across consecutive observed rerolls."""

    def __init__(self, records: Mapping[str, PositionRow]):
        self.rows = {record["index"]: record for record in records.values()}
        if not self.rows:
            raise ValueError("This profile/weapon/element has no recorded results. Process captures first.")
        self.observations: list[tuple[str, str] | None] = []
        self.observation_tables: list[dict[int, PositionRow]] = []
        self.candidates: list[int] = []

    def set_records(self, records: Mapping[str, PositionRow]) -> None:
        rows = {record["index"]: record for record in records.values()}
        if not rows:
            raise ValueError("This weapon/element has no recorded results. Choose a table with known data.")
        self.rows = rows

    def observe(self, skills: tuple[str, str] | None) -> None:
        if skills is not None and (skills[0] not in SERIES_SKILLS or skills[1] not in GROUP_SKILLS):
            raise ValueError("Select valid primary and secondary skills.")
        self.observations.append(skills)
        self.observation_tables.append(self.rows)
        count = len(self.observations)
        # Include gaps within recorded coverage, but do not invent unbounded
        # candidates beyond that coverage before an initial match is known.
        starts = range(min(self.rows) - 1, max(self.rows)) if count == 1 else (
            index - count + 1 for index in self.candidates
        )
        self.candidates = [
            start + count for start in starts
            if all(
                observed is None or table.get(start + offset) is None
                or (
                    table[start + offset]["primary"],
                    table[start + offset]["secondary"],
                ) == observed
                for offset, (observed, table) in enumerate(
                    zip(self.observations, self.observation_tables), 1,
                )
            )
        ]

    def unknown_count(self, current: int) -> int:
        start = current - len(self.observations)
        return sum(
            observed is None or start + offset not in table
            for offset, (observed, table) in enumerate(
                zip(self.observations, self.observation_tables), 1,
            )
        )

    def starting_count(self, current: int) -> int:
        if current not in self.candidates:
            raise ValueError("Select a current candidate from this finder session.")
        return current - len(self.observations)

    def compare_master(self, path: Path, scopes: Sequence[tuple[str, str]]) -> "PositionFinder":
        if not self.observations or len(scopes) != len(self.observations):
            raise ValueError("Check a scouting sequence against your profile first.")
        prefixes = [f"{weapon}_{element}" for weapon, element in scopes]
        fields = ["Iterator"]
        for prefix in dict.fromkeys(prefixes):
            fields.extend((f"{prefix}_Primary", f"{prefix}_Secondary"))
        table = pq.read_table(path, columns=fields)
        indices = table["Iterator"].to_pylist()
        if any(type(index) is not int or index < 1 for index in indices) or len(set(indices)) != len(indices):
            raise ValueError("Invalid or duplicate iterator in the master ledger.")
        tables: dict[str, dict[str, PositionRow]] = {}
        for prefix in dict.fromkeys(prefixes):
            rows: dict[str, PositionRow] = {}
            for index, primary, secondary in zip(
                indices, table[f"{prefix}_Primary"].to_pylist(), table[f"{prefix}_Secondary"].to_pylist(),
                strict=True,
            ):
                if primary in (None, UNKNOWN) or secondary in (None, UNKNOWN):
                    continue
                if primary not in SERIES_SKILLS or secondary not in GROUP_SKILLS:
                    raise ValueError(f"Invalid skills in the master ledger at {prefix}, index {index}.")
                rows[str(index)] = {"index": index, "primary": primary, "secondary": secondary}
            tables[prefix] = rows
        first_table = tables[prefixes[0]]
        if not first_table:
            scope = " / ".join(scopes[0])
            raise ValueError(f"The master ledger has no recorded results for the first observation ({scope}).")
        comparison = PositionFinder(first_table)
        indexed = {prefix: {row["index"]: row for row in rows.values()} for prefix, rows in tables.items()}
        for observed, prefix in zip(self.observations, prefixes, strict=True):
            comparison.rows = indexed[prefix]
            comparison.observe(observed)
        return comparison
