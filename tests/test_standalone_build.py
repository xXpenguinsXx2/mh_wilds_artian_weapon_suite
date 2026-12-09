import hashlib
import io
import json
import tomllib
from pathlib import Path
from unittest.mock import patch

import pytest

from devtools.build_standalone import download_verified, prepare_resources
from src.skill_reroller import ocr_handler
from src.skill_reroller.scope_icons import ELEMENT_ICON_FILES, WEAPON_ICON_FILES


def test_download_verifies_before_replacing_previous_file(tmp_path):
    destination = tmp_path / "model"
    destination.write_bytes(b"previous")
    digest = hashlib.sha256(b"correct").hexdigest()
    with patch("devtools.build_standalone.urlopen", return_value=io.BytesIO(b"corrupt")):
        with pytest.raises(ValueError, match="checksum or size"):
            download_verified("https://example.test/model", destination, digest, 7)
    assert destination.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [destination]


def test_verified_download_is_reused_and_oversized_download_is_rejected(tmp_path):
    destination = tmp_path / "model"
    digest = hashlib.sha256(b"correct").hexdigest()
    with patch("devtools.build_standalone.urlopen", return_value=io.BytesIO(b"correct")):
        download_verified("https://example.test/model", destination, digest, 7)
    with patch("devtools.build_standalone.urlopen") as network:
        download_verified("https://example.test/model", destination, digest, 7)
        network.assert_not_called()
    with patch("devtools.build_standalone.urlopen", return_value=io.BytesIO(b"too long")):
        with pytest.raises(ValueError, match="exceeds expected size"):
            download_verified("https://example.test/model", destination, digest, 6)
    assert destination.read_bytes() == b"correct"


def test_resource_staging_sanitizes_config_and_excludes_private_data(tmp_path):
    root = Path(__file__).resolve().parents[1]
    original_config = (root / "src" / "skill_reroller" / "config.toml").read_bytes()
    (tmp_path / "private.txt").write_text("Never include stale staging files.")
    with patch("devtools.build_standalone.download_verified"):
        prepare_resources(root, tmp_path)
    config = tomllib.loads((tmp_path / "src" / "skill_reroller" / "config.toml").read_text())
    assert config["reroll"]["current_confirmed_count"] == 0
    assert config["reroll"]["target_combinations"] == []
    assert config["selection"]["last_character"] == ""
    assert config["output"]["dir"] == "data/output/skill_reroller"
    assert (root / "src" / "skill_reroller" / "config.toml").read_bytes() == original_config
    assert not (tmp_path / "data" / "output").exists()
    assert not (tmp_path / "src" / "skill_reroller" / "capture_environment.json").exists()
    assert not (tmp_path / "devtools").exists()
    assert (tmp_path / "data" / "gui" / "errors.json").is_file()
    for name in {*WEAPON_ICON_FILES.values(), *ELEMENT_ICON_FILES.values()}:
        path = root / "data" / "gui" / "images" / name
        assert (tmp_path / "data" / "gui" / "images" / path.name).read_bytes() == path.read_bytes()
    assert (tmp_path / "data" / "ocr" / "LICENSE-APACHE-2.0").is_file()
    manifest = json.loads((tmp_path / "resource-files.json").read_text())
    assert "private.txt" not in manifest
    assert "src/skill_reroller/config.toml" in manifest


def test_source_ocr_keeps_language_selection(monkeypatch):
    monkeypatch.delattr(ocr_handler.sys, "frozen", raising=False)
    assert ocr_handler.bundled_model_options("ja") == {"lang": "ja"}


def test_frozen_ocr_requires_complete_local_models(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_handler.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        ocr_handler, "__file__", str(tmp_path / "src" / "skill_reroller" / "ocr_handler.py")
    )
    with pytest.raises(RuntimeError, match="Reinstall"):
        ocr_handler.bundled_model_options("en")
    for model in ("PP-OCRv5_server_det", "en_PP-OCRv5_mobile_rec"):
        folder = tmp_path / "data" / "ocr" / model
        folder.mkdir(parents=True)
        for name in ("inference.json", "inference.pdiparams", "inference.yml"):
            (folder / name).write_bytes(b"model")
    options = ocr_handler.bundled_model_options("en")
    assert Path(options["text_detection_model_dir"]).name == "PP-OCRv5_server_det"
    assert Path(options["text_recognition_model_dir"]).name == "en_PP-OCRv5_mobile_rec"
    assert "lang" not in options
    with pytest.raises(RuntimeError, match="unsupported"):
        ocr_handler.bundled_model_options("ja")
