import base64
import hashlib
import json

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from devtools import release_tools as release
from src.skill_reroller.updates import verify_manifest


@pytest.mark.parametrize("version", ["1.2", "01.2.3", "1.2.3-rc1", "1.2.3+build", "v1.2.3"])
def test_rejects_nonstable_versions(version):
    with pytest.raises(ValueError):
        release.version_tuple(version)


def test_tag_must_match_exactly():
    release.validate_tag("v0.2.0", "0.2.0")
    for tag in ("0.2.0", "v0.2.1", "v0.2.0-rc1", "v00.2.0"):
        with pytest.raises(ValueError):
            release.validate_tag(tag, "0.2.0")


def test_signed_manifest_and_checksums(tmp_path, monkeypatch):
    private = Ed25519PrivateKey.generate()
    raw_private = private.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    raw_public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setenv("ARTIAN_UPDATE_PRIVATE_KEY", base64.b64encode(raw_private).decode())
    monkeypatch.setenv("ARTIAN_UPDATE_PUBLIC_KEY", base64.b64encode(raw_public).decode())
    contents = (b"windows contents", b"linux contents")
    for target, content in zip(release.TARGETS, contents):
        (tmp_path / release.asset_name("0.2.0", target)).write_bytes(content)
    commit = "a" * 40
    release.sign_manifest("0.2.0", commit, tmp_path)
    data = (tmp_path / "update-manifest.json").read_bytes()
    signature = base64.b64decode((tmp_path / "update-manifest.sig").read_text())
    private.public_key().verify(signature, data)
    assert verify_manifest(data, base64.b64encode(signature), base64.b64encode(raw_public).decode()) == json.loads(data)
    with pytest.raises(InvalidSignature):
        private.public_key().verify(signature, data + b" ")
    assert json.loads(data) == {
        "schema_version": 1, "version": "0.2.0", "tag": "v0.2.0", "commit": commit,
        "minimum_updater_protocol": 1,
        "assets": [
            {"target": target, "name": release.asset_name("0.2.0", target),
             "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            for target, content in zip(release.TARGETS, contents)
        ],
    }
    sums = (tmp_path / "SHA256SUMS").read_text()
    for target in release.TARGETS:
        name = release.asset_name("0.2.0", target)
        assert f"{hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()}  {name}\n" in sums
    monkeypatch.setenv("ARTIAN_UPDATE_PUBLIC_KEY", base64.b64encode(b"x" * 32).decode())
    with pytest.raises(ValueError, match="does not match"):
        release.sign_manifest("0.2.0", commit, tmp_path)


def test_manifest_rejects_invalid_assets_and_commit(tmp_path):
    with pytest.raises(ValueError, match="Commit"):
        release.manifest("0.2.0", "bad", tmp_path)
    for target in release.TARGETS:
        (tmp_path / release.asset_name("0.2.0", target)).write_bytes(b"")
    with pytest.raises(ValueError, match="Invalid release asset"):
        release.manifest("0.2.0", "a" * 40, tmp_path)


def test_immutable_release_and_latest_policy():
    release.ensure_absent(None)
    with pytest.raises(ValueError, match="already exists"):
        release.ensure_absent({"draft": True, "assets": []})
    assert not release.should_make_latest("0.2.0", None, False)
    assert release.should_make_latest("0.2.0", None, True)
    assert not release.should_make_latest("0.2.0", "v0.3.0", True)
    assert not release.should_make_latest("0.2.0", "v0.2.0", True)
    assert release.should_make_latest("0.10.0", "v0.9.9", True)
    with pytest.raises(ValueError):
        release.should_make_latest("0.2.0", "experimental", True)


def test_remote_tag_must_resolve_to_built_commit(monkeypatch):
    commit = "a" * 40
    tag = "v0.2.0"
    monkeypatch.setattr(release, "git", lambda *args: f"{commit}\trefs/tags/{tag}")
    release.ensure_remote_tag(tag, commit)
    monkeypatch.setattr(
        release, "git",
        lambda *args: f"{'b' * 40}\trefs/tags/{tag}\n{commit}\trefs/tags/{tag}^{{}}",
    )
    release.ensure_remote_tag(tag, commit)
    monkeypatch.setattr(release, "git", lambda *args: f"{'b' * 40}\trefs/tags/{tag}")
    with pytest.raises(ValueError, match="moved"):
        release.ensure_remote_tag(tag, commit)
    monkeypatch.setattr(release, "git", lambda *args: "")
    with pytest.raises(ValueError, match="disappeared"):
        release.ensure_remote_tag(tag, commit)


def test_appimage_metadata_uses_lf_with_crlf_checkout(tmp_path):
    source = tmp_path / "source"
    destination = tmp_path / "appdir"
    source.mkdir()
    destination.mkdir()
    for name in ("AppRun", "artian-weapon-suite.desktop", "artian-weapon-suite.svg"):
        (source / name).write_bytes(b"first\r\nsecond\r\n")
    release.copy_appimage_metadata(source, destination)
    for name in ("AppRun", "artian-weapon-suite.desktop", "artian-weapon-suite.svg"):
        assert (destination / name).read_bytes() == b"first\nsecond\n"
    icon = (destination / ".DirIcon").read_bytes()
    assert icon.startswith(b"\x89PNG\r\n\x1a\n")
    assert icon == (destination / "artian-weapon-suite.png").read_bytes()
