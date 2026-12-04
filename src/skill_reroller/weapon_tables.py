from pathlib import Path

from .config import ELEMENTS, TABLE_FILE_NAME, WEAPONS
from .table_manager import TableManager
from .ui_strings import ui_text


class WeaponTables:
    """Weapon CSVs own their data; the root CSV is a merged view by index."""

    def __init__(self, output_dir: Path, filename: str = TABLE_FILE_NAME):
        self.output_dir = output_dir
        self.filename = filename
        combined = TableManager(output_dir, filename, strict_load=True)
        allowed = {f"{weapon}_{element}" for weapon in WEAPONS for element in ELEMENTS}
        if not set(combined.headers[1:]) <= allowed:
            raise ValueError(ui_text('error_242', **{'combined.filepath': combined.filepath}))
        self.tables: dict[str, TableManager] = {}
        pending_imports = []
        for weapon in WEAPONS:
            folder = output_dir / weapon
            columns = [f"{weapon}_{element}" for element in ELEMENTS]
            if (folder / filename).exists():
                table = TableManager(folder, filename, strict_load=True)
                if not set(table.headers[1:]) <= set(columns):
                    raise ValueError(ui_text('error_243', **{'table.filepath': table.filepath}))
                self.tables[weapon] = table
            else:
                imported = [column for column in columns if column in combined.headers]
                if imported:
                    pending_imports.append((weapon, folder, imported))
        # Validate all existing tables before writing any imported partitions.
        for weapon, folder, columns in pending_imports:
            table = TableManager(folder, filename, strict_load=True)
            table.headers = ["Index", *columns]
            table.data = {
                index: {column: row.get(column, "") for column in columns}
                for index, row in combined.data.items()
                if any(row.get(column, "") for column in columns)
            }
            table.save_table()
            self.tables[weapon] = table

    def for_weapon(self, weapon: str) -> TableManager:
        if weapon not in WEAPONS:
            raise ValueError(ui_text('error_244', weapon=weapon))
        if weapon not in self.tables:
            self.tables[weapon] = TableManager(
                self.output_dir / weapon, self.filename, strict_load=True,
            )
        return self.tables[weapon]

    def rebuild_combined(self) -> TableManager:
        combined = TableManager(self.output_dir, self.filename, strict_load=True)
        combined.headers = ["Index"]
        combined.data = {}
        for table in self.tables.values():
            combined.headers.extend(table.headers[1:])
            for index, row in table.data.items():
                combined.data.setdefault(index, {}).update(row)
        combined.save_table()
        return combined
