import json
import shutil
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest
import toml

from src.skill_reroller.app_paths import AppPaths


def paths(tmp_path):
    root = Path(__file__).resolve().parents[1]
    return AppPaths(root, tmp_path / "config", tmp_path / "data", tmp_path / "state",
                    tmp_path / "cache", True)


def legacy_folder(tmp_path):
    root = Path(__file__).resolve().parents[1]
    folder = tmp_path / "legacy"
    config = folder / "src" / "skill_reroller" / "config.toml"
    config.parent.mkdir(parents=True)
    shutil.copyfile(root / "src" / "skill_reroller" / "config.toml", config)
    (folder / "data" / "output" / "skill_reroller").mkdir(parents=True)
    return folder


def test_installed_config_is_persistent_and_output_is_not_relative(tmp_path):
    app = paths(tmp_path)
    config = app.configuration()
    value = tomllib.loads(config.read_text())
    assert Path(value["output"]["dir"]) == app.data / "output" / "skill_reroller"
    config.write_text("# existing settings")
    assert app.configuration().read_text() == "# existing settings"


def test_legacy_import_preserves_original_and_uses_absolute_existing_output(tmp_path):
    app = paths(tmp_path)
    previous = app.configuration().read_bytes()
    folder = legacy_folder(tmp_path)
    original = (folder / "src" / "skill_reroller" / "config.toml").read_bytes()
    output = app.import_legacy(folder)
    assert output == (folder / "data" / "output" / "skill_reroller").resolve()
    assert tomllib.loads(app.configuration().read_text())["output"]["dir"] == str(output)
    assert (app.config_root / "config.toml").read_bytes() == previous
    assert (folder / "src" / "skill_reroller" / "config.toml").read_bytes() == original


def test_failed_import_does_not_activate_partial_settings(tmp_path):
    app = paths(tmp_path)
    original = app.configuration()
    folder = legacy_folder(tmp_path)
    with patch("src.skill_reroller.app_paths.atomic_write", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            app.import_legacy(folder)
    assert app.configuration() == original
    assert not (app.config_root / "settings-current.json").exists()
    shutil.rmtree(folder / "data" / "output" / "skill_reroller")
    with pytest.raises(FileNotFoundError):
        app.import_legacy(folder)
    assert app.configuration() == original


def test_import_pointer_cannot_escape_settings_directory(tmp_path):
    app = paths(tmp_path)
    app.config_root.mkdir()
    (app.config_root / "settings-current.json").write_text(json.dumps({"slot": "../../elsewhere"}))
    with pytest.raises(ValueError, match="Invalid settings slot"):
        app.configuration()


def test_invalid_legacy_capture_area_does_not_replace_active_settings(tmp_path):
    app = paths(tmp_path)
    original = app.configuration()
    before = original.read_bytes()
    folder = legacy_folder(tmp_path)
    config = folder / "src" / "skill_reroller" / "config.toml"
    values = tomllib.loads(config.read_text(encoding="utf-8"))
    values["coordinates"]["skill_area"] = [0.8, 0.5]
    config.write_text(toml.dumps(values), encoding="utf-8")
    with pytest.raises(ValueError):
        app.import_legacy(folder)
    assert app.configuration() == original
    assert original.read_bytes() == before
    assert not (app.config_root / "settings-current.json").exists()
