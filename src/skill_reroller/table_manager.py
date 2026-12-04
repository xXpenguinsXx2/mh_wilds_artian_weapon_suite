import csv
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import List, Dict, Optional
from .config import (
    TABLE_FILE_NAME,
    OUTPUT_DIR,
    CURRENT_CONFIRMED_COUNT,
    WEAPONS,
    ELEMENTS,
    SERIES_SKILLS,
    GROUP_SKILLS,
)
from .utils import is_fuzzy_match, calculate_similarity
from .ui_strings import ui_text

# Build the complete skill list.
ALL_SKILLS = SERIES_SKILLS + GROUP_SKILLS
PRIMARY_SUFFIX = "_Primary"
SECONDARY_SUFFIX = "_Secondary"


class TableManager:
    def __init__(
        self, output_dir: str | Path = OUTPUT_DIR, filename: str = TABLE_FILE_NAME,
        *, strict_load: bool = False, load_existing: bool = True,
    ):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.filepath = self.output_dir / filename
        self.logger = logging.getLogger(__name__)
        self.data: Dict[int, Dict[str, str]] = {}
        self.headers: List[str] = ["Index"]
        if load_existing:
            self.load_table(strict=strict_load)

    def load_table(self, *, strict: bool = False):
        """Load data from the CSV file."""
        if not self.filepath.exists():
            self.logger.info(
                f"Existing table not found at {self.filepath}. Starting fresh."
            )
            return

        try:
            with open(self.filepath, mode="r", encoding="utf-8", newline="") as f:
                reader = csv.reader(f)
                try:
                    headers = [
                        header.removesuffix("_Skill")
                        if header.endswith(("_Primary_Skill", "_Secondary_Skill")) else header
                        for header in next(reader)
                    ]
                    if strict and (
                        not headers or headers[0] not in ("Index", "Attempt")
                        or len(headers) != len(set(headers))
                    ):
                        raise ValueError(ui_text('error_205', **{'self.filepath': self.filepath}))
                    self.headers = ["Index"]
                    for header in headers[1:]:
                        base = header.removesuffix(PRIMARY_SUFFIX).removesuffix(SECONDARY_SUFFIX)
                        if base not in self.headers:
                            self.headers.append(base)
                except StopIteration:
                    self.logger.warning("Empty CSV file found.")
                    return

                for row in reader:
                    if not row:
                        continue
                    try:
                        if strict and len(row) != len(headers):
                            raise ValueError(ui_text('error_206', row=row))
                        count = int(row[0])
                        if strict and (count < 1 or count in self.data):
                            raise ValueError(ui_text('error_207', count=count))
                        row_data = {}
                        for i, cell in enumerate(row[1:], start=1):
                            if i < len(headers):
                                column_name = headers[i]
                                row_data[column_name] = cell
                        combined = {}
                        for base in self.headers[1:]:
                            primary = row_data.get(base + PRIMARY_SUFFIX, "")
                            secondary = row_data.get(base + SECONDARY_SUFFIX, "")
                            if base + PRIMARY_SUFFIX in headers or base + SECONDARY_SUFFIX in headers:
                                combined[base] = f"{primary}+{secondary}" if primary or secondary else ""
                            else:
                                combined[base] = row_data.get(base, "")
                        self.data[count] = combined
                    except ValueError:
                        if strict:
                            raise
                        self.logger.warning(
                            f"Skipping invalid row (invalid count): {row}"
                        )
                        continue

            self.logger.info(
                f"Loaded table with {len(self.data)} rows and {len(self.headers)-1} data columns."
            )

        except Exception as e:
            self.logger.error(f"Failed to load table: {e}")
            if strict:
                raise

    def update_table(
        self,
        weapon: str,
        element: str,
        new_results: List[str],
        confirmed_count: int = CURRENT_CONFIRMED_COUNT,
    ):
        """
        Update the table with results for the selected weapon and element.
        Only update or add entries after ``confirmed_count``.
        """
        indexed = dict(enumerate(new_results, start=confirmed_count + 1))
        self.update_indexed_results(weapon, element, indexed)

    def update_indexed_results(
        self, weapon: str, element: str, results: dict[int, str]
    ):
        if not results:
            return
        column_name = f"{weapon}_{element}"
        if column_name not in self.headers:
            self.headers.append(column_name)
            self.logger.info(f"Added new column: {column_name}")

        for index, skills in results.items():
            self.data.setdefault(index, {})[column_name] = skills

        self.save_table()

    def save_table(self):
        """Save the in-memory data to the CSV file."""
        temp_path = None
        try:
            all_counts = sorted(self.data.keys())

            # Sort data columns by weapon and element order.
            data_headers = self.headers[1:]

            def sort_key(header):
                try:
                    parts = header.split("_")
                    if len(parts) >= 2:
                        weapon = parts[0]
                        element = parts[1]
                        w_idx = WEAPONS.index(weapon) if weapon in WEAPONS else 999
                        e_idx = ELEMENTS.index(element) if element in ELEMENTS else 999
                        return (w_idx, e_idx)
                    return (999, 999)
                except Exception:
                    return (999, 999)

            data_headers.sort(key=sort_key)
            self.headers = ["Index"] + data_headers

            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", dir=self.output_dir,
                prefix=".reroll-", suffix=".tmp", delete=False,
            ) as f:
                temp_path = Path(f.name)
                writer = csv.writer(f)
                writer.writerow([
                    "Index",
                    *[
                        header + suffix
                        for header in data_headers
                        for suffix in (PRIMARY_SUFFIX, SECONDARY_SUFFIX)
                    ],
                ])

                for count in all_counts:
                    row = [str(count)]
                    row_data = self.data[count]

                    for header in self.headers[1:]:
                        skills = row_data.get(header, "")
                        primary, _, secondary = skills.partition("+")
                        row.extend([primary, secondary])

                    writer.writerow(row)

            temp_path.replace(self.filepath)
            self.logger.info(f"Table saved to {self.filepath}")
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def find_target_combinations(
        self, targets: List[List[str]], min_count: int, threshold: float
    ) -> List[Dict]:
        """
        Search for the specified target skill combinations.
        Only include data after ``min_count`` (the confirmed attempt count).
        """
        results = []

        for count, row_data in self.data.items():
            if count <= min_count:
                continue

            for weapon_element, skills_str in row_data.items():
                if not skills_str:
                    continue

                detected_skills = skills_str.split("+")

                for combination in targets:
                    # Match regardless of order.
                    all_matched = True
                    all_exact_match = True

                    for target_skill in combination:
                        found_this_skill = False
                        found_exact_skill = False

                        for detected in detected_skills:
                            if is_fuzzy_match(target_skill, detected, threshold):
                                # Verify that the detected text is actually the target skill.
                                # Check whether another skill in the full list is a closer match.
                                score_target = calculate_similarity(
                                    detected, target_skill
                                )

                                best_match_other_score = 0.0
                                # best_match_other_skill = ""

                                for skill in ALL_SKILLS:
                                    if skill == target_skill:
                                        continue

                                    score = calculate_similarity(detected, skill)
                                    if score > best_match_other_score:
                                        best_match_other_score = score
                                        # best_match_other_skill = skill

                                # Treat the detection as a false positive if another skill is clearly closer.
                                # Keep it as a possible target when the scores are tied.
                                if best_match_other_score > score_target:
                                    continue

                                found_this_skill = True
                                if target_skill in detected:
                                    found_exact_skill = True
                                break
                        if not found_this_skill:
                            all_matched = False
                            break

                        if not found_exact_skill:
                            all_exact_match = False

                    if all_matched:
                        results.append(
                            {
                                "count": count,
                                "weapon_element": weapon_element,
                                "matched_combo": combination,
                                "raw_skills": skills_str,
                                "is_exact_match": all_exact_match,
                            }
                        )
                        break

        results.sort(key=lambda x: x["count"])
        return results
