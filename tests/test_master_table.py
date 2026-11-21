import csv
import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from src.skill_reroller.config import ELEMENTS, GROUP_SKILLS, SERIES_SKILLS, WEAPONS
from src.skill_reroller.master_table import MasterStore, align, describe_link, preview_master_update, read_profile_cells
from src.skill_reroller.profile_report import generate_master_parquet, window_hashes
from src.skill_reroller.weapon_results import WeaponResults

rng = random.Random(7)
COLUMNS = [f"{weapon}_{ELEMENTS[0]}" for weapon in WEAPONS[:6]]
# The "true" in-game sequence everybody shares, in master coordinates 1..200.
TRUTH = {
    (column, i): (rng.choice(list(SERIES_SKILLS)), rng.choice(list(GROUP_SKILLS)))
    for column in COLUMNS for i in range(1, 201)
}


def write_profile(path: Path, start: int, stop: int, columns=COLUMNS, override=None) -> Path:
    """Profile whose iterator 1 is true position ``start``."""
    iterators = list(range(1, stop - start + 2))
    data = {"Iterator": pa.array(iterators, pa.int64())}
    for column in columns:
        cells = [override.get((column, i), TRUTH[(column, i + start - 1)]) if override else
                 TRUTH[(column, i + start - 1)] for i in iterators]
        data[f"{column}_Primary"] = pa.array([c[0] for c in cells], pa.string())
        data[f"{column}_Secondary"] = pa.array([c[1] for c in cells], pa.string())
    pq.write_table(pa.table(data), path)
    return path


class MasterTableTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = MasterStore(self.root / "master")

    def submit(self, start, stop, **kwargs):
        profile_id = str(uuid4())
        path = write_profile(self.root / f"{profile_id}.parquet", start, stop, **kwargs)
        self.store.submit(profile_id, path)
        return profile_id

    def test_local_update_merges_profile_deltas_and_renumbers_without_overwriting(self):
        path = write_profile(self.root / "master_gl.parquet", 4, 20, columns=COLUMNS[:5])
        table = pq.read_table(path).append_column("BaseMetadata", pa.array(["original"] * 17))
        pq.write_table(table, path)
        original = path.read_bytes()

        profile = self.root / "abcdef"
        profile.mkdir()
        for weapon, column in zip(WEAPONS[:5], COLUMNS[:5]):
            results = WeaponResults(profile, profile.name, weapon, ELEMENTS[0])
            for i in range(1, 21):
                results.set_manual_result(i, *TRUTH[column, i])
            results.save()
        profile_ledger = generate_master_parquet(profile)
        before = profile_ledger.read_bytes()
        results = WeaponResults(profile, profile.name, WEAPONS[0], ELEMENTS[0])
        mismatch = next(pair for pair in TRUTH.values() if pair != TRUTH[COLUMNS[0], 10])
        results.set_manual_result(10, *mismatch)
        results.set_manual_result(21, *TRUTH[COLUMNS[0], 21])
        results.save()

        update = preview_master_update(profile, path)
        self.assertEqual((update.status, update.added, update.shift), ("linked", 16, 3))
        self.assertEqual(update.alignment.disagreements, 1)
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(path.with_suffix(".csv").exists())
        update.apply()
        cells = read_profile_cells(path)
        self.assertEqual(cells, {
            (column, i): TRUTH[(column, i)] for column in COLUMNS[:5] for i in range(1, 21)
        } | {(COLUMNS[0], 21): TRUTH[COLUMNS[0], 21]})
        merged = pq.read_table(path)
        self.assertEqual(merged["Iterator"].to_pylist(), list(range(1, 22)))
        self.assertEqual(merged["BaseMetadata"].to_pylist(), [None] * 3 + ["original"] * 17 + [None])
        expected, _ = window_hashes({i: TRUTH[COLUMNS[0], i] for i in range(1, 22)}, [1])
        self.assertEqual(merged[f"{COLUMNS[0]}_Plus5Hash"][0].as_py(), expected[0])
        self.assertEqual((self.root / "master_gl.previous.parquet").read_bytes(), original)
        self.assertEqual(profile_ledger.read_bytes(), before)
        self.assertTrue(path.with_suffix(".csv").is_file())
        with self.assertRaisesRegex(ValueError, "changed after this preview"):
            update.apply()
        retry = preview_master_update(profile, path)
        self.assertEqual((retry.status, retry.added), ("linked", 0))

    def test_local_update_does_not_write_when_match_needs_review(self):
        path = write_profile(self.root / "master_gl.parquet", 4, 20)
        original = path.read_bytes()
        profile = self.root / "abcdef"
        profile.mkdir()
        for weapon, column in zip(WEAPONS[:4], COLUMNS[:4]):
            results = WeaponResults(profile, profile.name, weapon, ELEMENTS[0])
            for i in range(1, 22):
                results.set_manual_result(i, *TRUTH[column, i])
            results.save()
        update = preview_master_update(profile, path)
        self.assertEqual((update.status, update.added), ("review", 0))
        with self.assertRaisesRegex(ValueError, "no linked update"):
            update.apply()
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(path.with_suffix(".csv").exists())

    def test_submissions_align_by_pattern_and_chain_through_bridges(self):
        base = self.submit(1, 80)
        # Shares nothing with the base; it links only through the bridge's cells.
        far = self.submit(110, 150, columns=COLUMNS[:5])
        bridge = self.submit(50, 120, override={(COLUMNS[0], 3): TRUTH[(COLUMNS[1], 1)]})
        report = self.store.compile()
        self.assertEqual(report.path, self.store.folder / "master_gl.parquet")

        self.assertEqual(report.link(base).status, "base")
        self.assertEqual(report.link(bridge).offset, 49)
        self.assertEqual(report.link(far).offset, 109)
        self.assertEqual((report.first_iterator, report.last_iterator), (1, 150))
        self.assertEqual(len(report.conflicts), 1)
        self.assertEqual(report.conflicts[0]["master_iterator"], 52)
        self.assertEqual(report.conflicts[0]["master"], list(TRUTH[(COLUMNS[0], 52)]))

        rows = pq.read_table(report.path).to_pylist()
        self.assertEqual([r["Iterator"] for r in rows], list(range(1, 151)))
        self.assertEqual(rows[129][f"{COLUMNS[0]}_Primary"], TRUTH[(COLUMNS[0], 130)][0])
        self.assertEqual(rows[129][f"{COLUMNS[5]}_Primary"], "Unknown")
        self.assertEqual(rows[54][f"{COLUMNS[1]}_Sources"], ",".join(sorted([base[-6:], bridge[-6:]])))
        truth = {i: TRUTH[(COLUMNS[1], i)] for i in range(1, 201)}
        expected_plus, expected_minus = window_hashes(truth, [55])
        self.assertEqual(rows[54][f"{COLUMNS[1]}_Plus5Hash"], expected_plus[0])
        self.assertEqual(rows[54][f"{COLUMNS[1]}_Minus5Hash"], expected_minus[0])
        self.assertIsNone(rows[146][f"{COLUMNS[0]}_Plus5Hash"])  # runs past the last known row
        self.assertIsNone(rows[129][f"{COLUMNS[5]}_Minus5Hash"])  # Unknown column
        with report.path.with_suffix(".csv").open(encoding="utf-8", newline="") as file:
            reader = csv.DictReader(file)
            self.assertEqual(reader.fieldnames, list(rows[0]))
            self.assertEqual(list(reader), [
                {name: "" if value is None else str(value) for name, value in row.items()}
                for row in rows
            ])
        links = json.loads((self.store.folder / "master_links.json").read_text())
        self.assertEqual(len(links["submissions"]), 3)
        self.assertIn("iterator N is master iterator N + 109", describe_link(report.link(far), report))

    def test_too_little_overlap_stays_pending_and_is_retried(self):
        self.submit(1, 80)
        # Only 2 shared iterators: no 6-row window can match yet.
        narrow = self.submit(79, 140, columns=COLUMNS[:5])
        unrelated = str(uuid4())
        path = write_profile(self.root / "other.parquet", 1, 40, override={
            (column, i): (sorted(SERIES_SKILLS)[0], sorted(GROUP_SKILLS)[0])
            for column in COLUMNS for i in range(1, 41)
        })
        self.store.submit(unrelated, path)
        report = self.store.compile()
        self.assertEqual(report.link(narrow).status, "pending")
        self.assertEqual(report.link(unrelated).status, "pending")
        self.assertIn("Not linked yet", describe_link(report.link(narrow), report))
        self.assertEqual(report.last_iterator, 80)

        # The same submissions link once a contributor fills in the gap.
        self.submit(60, 130)
        report = self.store.compile()
        self.assertEqual(report.link(narrow).offset, 78)
        self.assertEqual(report.link(unrelated).status, "pending")

    def test_profile_starting_before_master_shifts_master_to_start_at_one(self):
        late = self.submit(100, 200)
        early = self.submit(40, 110)
        report = self.store.compile()
        self.assertEqual(report.link(late).offset, 60)
        self.assertEqual(report.link(early).offset, 0)
        self.assertEqual(report.last_iterator, 161)

    def test_invalid_submissions_are_rejected(self):
        path = self.root / "bad.parquet"
        pq.write_table(pa.table({"Iterator": [1], f"{COLUMNS[0]}_Primary": ["Nope"],
                                 f"{COLUMNS[0]}_Secondary": [sorted(GROUP_SKILLS)[0]]}), path)
        with self.assertRaisesRegex(ValueError, "Invalid cell"):
            self.store.submit(str(uuid4()), path)
        with self.assertRaises(ValueError):
            self.store.submit("../escape", write_profile(self.root / "ok.parquet", 1, 20))
        with self.assertRaisesRegex(ValueError, "No profile submissions"):
            self.store.compile()

    def test_links_need_six_consecutive_matching_rows(self):
        self.submit(1, 80)
        # 24 individually matching cells, but every 5th row is unknown so no window is complete.
        gappy = self.root / "gappy.parquet"
        iterators = list(range(1, 31))
        column = COLUMNS[0]
        cells = [None if i % 5 == 0 else TRUTH[(column, i + 9)] for i in iterators]
        pq.write_table(pa.table({
            "Iterator": iterators,
            f"{column}_Primary": [c[0] if c else "Unknown" for c in cells],
            f"{column}_Secondary": [c[1] if c else "Unknown" for c in cells],
        }), gappy)
        gappy_id = str(uuid4())
        self.store.submit(gappy_id, gappy)
        # A single complete 6-row window in one weapon matches, but needs review to link.
        single = self.submit(31, 36, columns=COLUMNS[:1])
        report = self.store.compile()
        self.assertEqual(report.link(gappy_id).status, "pending")
        self.assertIn("No 6-row window", report.link(gappy_id).note)
        self.assertEqual((report.link(single).status, report.link(single).offset), ("review", 30))
        self.assertEqual((report.link(single).windows, report.link(single).columns), (1, 1))
        self.assertIn("Submitted for review", describe_link(report.link(single), report))
        queued = json.loads((self.store.folder / "master_review.json").read_text())
        self.assertEqual([entry["profile_id"] for entry in queued], [single])

        self.store.approve(single)
        report = self.store.compile()
        self.assertEqual((report.link(single).status, report.link(single).offset), ("linked", 30))
        self.assertEqual(report.link(single).note, "Approved by review.")
        self.assertEqual(json.loads((self.store.folder / "master_review.json").read_text()), [])
        with self.assertRaisesRegex(ValueError, "not waiting for review"):
            self.store.approve(gappy_id)

    def test_five_matching_columns_link_without_review(self):
        self.submit(1, 80)
        four = self.submit(21, 26, columns=COLUMNS[:4])
        five = self.submit(41, 46, columns=COLUMNS[:5])
        report = self.store.compile()
        self.assertEqual((report.link(four).status, report.link(four).columns), ("review", 4))
        self.assertEqual(
            (report.link(five).status, report.link(five).columns, report.link(five).offset),
            ("linked", 5, 40),
        )
        self.assertEqual([link.profile_id for link in report.reviews], [four])

    def test_approval_survives_master_renumbering(self):
        self.submit(50, 150)
        single = self.submit(81, 86, columns=COLUMNS[:1])
        self.assertEqual(self.store.compile().link(single).offset, 31)
        self.store.approve(single)
        # A larger submission starting earlier becomes the base and shifts every offset.
        self.submit(1, 160)
        report = self.store.compile()
        self.assertEqual((report.link(single).status, report.link(single).offset), ("linked", 80))

    def test_matching_window_with_many_disagreements_is_conflicting(self):
        master = {(COLUMNS[0], i): TRUTH[(COLUMNS[0], i)] for i in range(1, 41)}
        fragment = {cell: (pair if cell[1] <= 6 else ("x", "y")) for cell, pair in master.items()}
        status, alignment = align(fragment, master)
        self.assertEqual((status, alignment.offset, alignment.disagreements), ("conflicting", 0, 34))

    def test_partial_repeat_does_not_block_a_unique_full_overlap(self):
        master = {(column, i): TRUTH[(column, i)] for column in COLUMNS[:5] for i in range(1, 41)}
        for i in range(1, 7):
            master[COLUMNS[0], i + 19] = master[COLUMNS[0], i]
        profile = master | {(COLUMNS[0], 41): TRUTH[COLUMNS[0], 41]}
        status, alignment = align(profile, master)
        self.assertEqual(status, "linked")
        self.assertEqual((alignment.offset, alignment.columns, alignment.agreements, alignment.disagreements),
                         (0, 5, 200, 0))

    def test_repeating_pattern_is_ambiguous(self):
        master = {(COLUMNS[c], i): (str(i % 5), "x") for c in range(5) for i in range(1, 41)}
        fragment = {(COLUMNS[c], i): (str(i % 5), "x") for c in range(5) for i in range(1, 11)}
        self.assertEqual(align(fragment, master)[0], "ambiguous")

    def test_reads_cells_from_generated_profile_parquet(self):
        path = write_profile(self.root / "p.parquet", 1, 3, columns=COLUMNS[:1])
        self.assertEqual(read_profile_cells(path)[(COLUMNS[0], 2)], TRUTH[(COLUMNS[0], 2)])


if __name__ == "__main__":
    unittest.main()
