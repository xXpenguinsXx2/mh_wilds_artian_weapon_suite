"""Read-only resources and durable user storage for installed clients."""

import json
import re
import sys
import tomllib
import uuid
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import platformdirs
import toml


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class AppPaths:
    resources: Path
    config_root: Path
    data: Path
    state: Path
    cache: Path
    installed: bool

    @classmethod
    def discover(cls):
        root = Path(__file__).resolve().parents[2]
        installed = bool(getattr(sys, "frozen", False))
        if not installed:
            return cls(root, root / "src" / "skill_reroller", root / "data",
                       root / "data", root / "build" / "cache", False)
        if sys.argv[1:] == ["--smoke-test"]:
            import os

            smoke = Path(os.environ["ARTIAN_SMOKE_ROOT"])
            return cls(root, smoke / "config", smoke / "data", smoke / "state",
                       smoke / "cache", True)
        directories = platformdirs.PlatformDirs("ArtianWeaponSuite", appauthor=False)
        return cls(root, directories.user_config_path, directories.user_data_path,
                   directories.user_state_path, directories.user_cache_path, True)

    @property
    def settings(self) -> Path:
        pointer = self.config_root / "settings-current.json"
        if not self.installed or not pointer.exists():
            return self.config_root
        token = json.loads(pointer.read_text(encoding="utf-8"))["slot"]
        if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
            raise ValueError(f"Invalid settings slot in {pointer}")
        directory = self.config_root / "imports" / token
        if directory.is_symlink() or not (directory / "config.toml").is_file():
            raise ValueError(f"Missing imported settings in {directory}")
        return directory

    def configuration(self) -> Path:
        destination = self.settings / "config.toml"
        if self.installed and not destination.exists():
            defaults = tomllib.loads(
                (self.resources / "src" / "skill_reroller" / "config.toml").read_text(encoding="utf-8")
            )
            defaults["output"]["dir"] = str(self.data / "output" / "skill_reroller")
            atomic_write(destination, toml.dumps(defaults))
        return destination

    def import_legacy(self, folder: Path) -> Path:
        if not self.installed:
            raise ValueError("Legacy import is available only in the installed application.")
        folder = folder.resolve(strict=True)
        original = folder / "src" / "skill_reroller" / "config.toml"
        legacy = tomllib.loads(original.read_text(encoding="utf-8"))
        defaults = tomllib.loads(
            (self.resources / "src" / "skill_reroller" / "config.toml").read_text(encoding="utf-8")
        )
        for section, values in defaults.items():
            provided = legacy.get(section, {})
            if not isinstance(provided, dict):
                raise ValueError(f"Invalid legacy settings section: {section}")
            for key, default in values.items():
                if key in provided:
                    value = provided[key]
                    if type(value) is not type(default) and not (
                        type(default) is float and type(value) is int
                    ):
                        raise ValueError(f"Invalid legacy setting: {section}.{key}")
                    defaults[section][key] = value
        output = Path(defaults["output"]["dir"]).expanduser()
        if not output.is_absolute():
            output = folder / output
        output = output.resolve(strict=True)
        if not output.is_dir():
            raise ValueError(f"Legacy output folder is not a directory: {output}")
        defaults["output"]["dir"] = str(output)
        if defaults["ocr"]["lang"] != "en":
            raise ValueError("The installed application bundles English OCR models only.")
        from .capture_environment import load_environment

        calibration = original.with_name("capture_environment.json")
        load_environment(tuple(defaults["coordinates"]["skill_area"]), calibration)
        preference = folder / "data" / "background.txt"
        background = preference.read_text(encoding="utf-8").strip() if preference.exists() else "off"
        if background not in {"off", "white-sands.jpg", "hoh-rainforest.jpg", "kilauea.jpg"}:
            raise ValueError("Invalid legacy background preference.")
        token = uuid.uuid4().hex
        slot = self.config_root / "imports" / token
        # The old slot is the backup. Only the final pointer write activates the import.
        atomic_write(slot / "config.toml", toml.dumps(defaults))
        atomic_write(slot / "legacy-original-config.toml", original.read_text(encoding="utf-8"))
        atomic_write(slot / "background.txt", background + "\n")
        if calibration.exists():
            atomic_write(slot / calibration.name, calibration.read_text(encoding="utf-8"))
        atomic_write(slot / "import.json", json.dumps({"schema_version": 1, "source": str(folder)}))
        atomic_write(self.config_root / "settings-current.json", json.dumps({"slot": token}))
        return output


PATHS = AppPaths.discover()
