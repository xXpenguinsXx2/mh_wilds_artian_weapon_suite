import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.skill_reroller.table_manager import TableManager


class TableColumnTests(unittest.TestCase):
    def test_paired_columns_round_trip_and_route_matching(self):
        with TemporaryDirectory() as temp:
            table = TableManager(temp)
            table.update_indexed_results("Bow", "Fire", {
                897: "Mizutsune's Prowess+Imparted Wisdom",
                899: "Soul of the Dark Knight+Scale Layering",
            })
            table.update_indexed_results("Bow", "Ice", {
                897: "Rathalos's Flare+Lord's Fury",
            })
            with table.filepath.open(encoding="utf-8", newline="") as file:
                reader = csv.DictReader(file)
                self.assertEqual(reader.fieldnames, [
                    "Index", "Bow_Fire_Primary", "Bow_Fire_Secondary",
                    "Bow_Ice_Primary", "Bow_Ice_Secondary",
                ])
                rows = list(reader)
            self.assertEqual(rows[0]["Bow_Fire_Primary"], "Mizutsune's Prowess")
            self.assertEqual(rows[0]["Bow_Fire_Secondary"], "Imparted Wisdom")
            self.assertEqual(rows[1]["Bow_Ice_Primary"], "")
            self.assertEqual(rows[1]["Bow_Ice_Secondary"], "")
            restored = TableManager(temp, strict_load=True)
            for index, row in table.data.items():
                for column, value in row.items():
                    self.assertEqual(restored.data[index][column], value)
            self.assertEqual(restored.data[899]["Bow_Ice"], "")
            matches = restored.find_target_combinations(
                [["Mizutsune's Prowess", "Imparted Wisdom"]], 896, 0.65
            )
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["weapon_element"], "Bow_Fire")
            before = table.filepath.read_bytes()
            restored.save_table()
            self.assertEqual(table.filepath.read_bytes(), before)

    def test_legacy_migration_preserves_rows_and_fragments(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "reroll_table.csv"
            path.write_text(
                "Attempt,Bow_Fire\n897,Mizutsune's Prowess+Imparted Wisdom\n"
                "898,Gore+Magala's Tyranny+Scaling+Prowess\n899,\n",
                encoding="utf-8",
            )
            table = TableManager(temp, strict_load=True)
            original_data = table.data.copy()
            table.save_table()
            self.assertEqual(TableManager(temp, strict_load=True).data, original_data)
            self.assertIn("Index,Bow_Fire_Primary,Bow_Fire_Secondary", path.read_text(encoding="utf-8"))

    def test_previous_paired_headers_load_and_save_without_data_changes(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "reroll_table.csv"
            path.write_text(
                "Attempt,Bow_Fire_Primary_Skill,Bow_Fire_Secondary_Skill,"
                "Bow_Ice_Primary_Skill,Bow_Ice_Secondary_Skill\n"
                "897,Mizutsune's Prowess,Imparted Wisdom,,Lord's Fury\n"
                "899,,,Rathalos's Flare,\n",
                encoding="utf-8",
            )
            table = TableManager(temp, strict_load=True)
            self.assertEqual(table.data[897]["Bow_Fire"], "Mizutsune's Prowess+Imparted Wisdom")
            self.assertEqual(table.data[897]["Bow_Ice"], "+Lord's Fury")
            self.assertEqual(table.data[899]["Bow_Ice"], "Rathalos's Flare+")
            with path.open(encoding="utf-8", newline="") as file:
                original_rows = list(csv.reader(file))[1:]
            table.save_table()
            with path.open(encoding="utf-8", newline="") as file:
                rows = list(csv.reader(file))
            self.assertEqual(rows[0], [
                "Index", "Bow_Fire_Primary", "Bow_Fire_Secondary",
                "Bow_Ice_Primary", "Bow_Ice_Secondary",
            ])
            self.assertEqual(rows[1:], original_rows)
            self.assertEqual(TableManager(temp, strict_load=True).data, table.data)

    def test_failed_replace_preserves_existing_csv(self):
        with TemporaryDirectory() as temp:
            table = TableManager(temp)
            table.update_indexed_results("Bow", "Fire", {1: "A+B"})
            original = table.filepath.read_bytes()
            with patch.object(Path, "replace", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    table.update_indexed_results("Bow", "Fire", {2: "C+D"})
            self.assertEqual(table.filepath.read_bytes(), original)
            self.assertFalse(list(Path(temp).glob(".reroll-*.tmp")))


if __name__ == "__main__":
    unittest.main()
