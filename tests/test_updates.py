import base64
import hashlib
import io
import json
import os
import subprocess
import threading
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.skill_reroller import maintenance, updates


def signed_release(version="0.2.1", package=b"package", protocol=1):
    private = Ed25519PrivateKey.generate()
    key = base64.b64encode(private.public_key().public_bytes_raw()).decode()
    manifest = {
        "schema_version": 1, "version": version, "tag": f"v{version}", "commit": "a" * 40,
        "minimum_updater_protocol": protocol,
        "assets": [{
            "target": target, "name": updates.asset_name(version, target), "size": len(package),
            "sha256": hashlib.sha256(package).hexdigest(),
        } for target in updates.TARGETS],
    }
    raw = json.dumps(manifest, indent=2).encode()
    signature = base64.b64encode(private.sign(raw))
    return manifest, raw, signature, key


def test_signature_version_and_protocol_validation():
    manifest, raw, signature, key = signed_release()
    assert updates.verify_manifest(raw, signature, key) == manifest
    with pytest.raises(updates.UpdateError, match="signature"):
        updates.verify_manifest(raw + b" ", signature, key)
    _, raw, signature, key = signed_release(protocol=2)
    with pytest.raises(updates.UpdateError, match="Unsupported"):
        updates.verify_manifest(raw, signature, key)
    assert updates.version_tuple("0.2.10") > updates.version_tuple("0.2.9")
    for version in ("v0.2.0", "0.2.0-rc.1", "00.2.0", "0.2", "../2.0"):
        with pytest.raises(updates.UpdateError):
            updates.version_tuple(version)


def test_release_discovery_requires_matching_signed_assets():
    manifest, raw, signature, key = signed_release()
    prefix = f"{updates.RELEASES_URL}/download/v0.2.1/"
    release = {
        "draft": False, "prerelease": False, "tag_name": "v0.2.1", "body": "Release notes",
        "assets": [
            {"name": name, "browser_download_url": prefix + name, "size": 7}
            for name in ("update-manifest.json", "update-manifest.sig", *[
                asset["name"] for asset in manifest["assets"]
            ])
        ],
    }
    client = updates.ReleaseClient()
    build = updates.BuildInfo("0.2.0", "b" * 40, "windows-x64", key, False)
    with patch.object(client, "read", side_effect=[json.dumps(release).encode(), raw, signature]):
        assert client.check(build).notes == "Release notes"
    release["assets"][-2]["browser_download_url"] = "https://example.test/malware"
    with patch.object(client, "read", side_effect=[json.dumps(release).encode(), raw, signature]):
        with pytest.raises(updates.UpdateError, match="disagree"):
            client.check(build)
    release["prerelease"] = True
    with patch.object(client, "read", return_value=json.dumps(release).encode()):
        with pytest.raises(updates.UpdateError, match="stable"):
            client.check(build)


@pytest.mark.parametrize("version", ["0.2.0", "0.1.9"])
def test_equal_and_older_releases_do_not_download_manifests(version):
    build = updates.BuildInfo("0.2.0", "b" * 40, "windows-x64", "unused", False)
    client = updates.ReleaseClient()
    with patch.object(client, "read", return_value=json.dumps({
        "draft": False, "prerelease": False, "tag_name": f"v{version}",
    }).encode()) as read:
        assert client.check(build) is None
        read.assert_called_once()


def test_verified_download_preserves_exact_signed_bytes_and_cancels(tmp_path):
    manifest, raw, signature, key = signed_release()
    offer = updates.UpdateOffer(manifest, raw, signature, manifest["assets"][0], "")
    client = updates.ReleaseClient()
    with patch.object(client, "open", return_value=io.BytesIO(b"package")):
        package = client.download(offer, tmp_path, threading.Event(), lambda value: None)
    assert package.read_bytes() == b"package"
    assert (package.parent / "update-manifest.json").read_bytes() == raw
    updates.verify_manifest(raw, signature, key)
    cancel = threading.Event()
    with patch.object(client, "open", return_value=io.BytesIO(b"package")):
        with pytest.raises(updates.UpdateCancelled):
            client.download(offer, tmp_path, cancel, lambda value: cancel.set())
    with patch.object(client, "open", return_value=io.BytesIO(b"corrupt")):
        with pytest.raises(updates.UpdateError, match="checksum"):
            client.download(offer, tmp_path, threading.Event(), lambda value: None)
    assert not list(tmp_path.rglob("*.part"))


def test_untrusted_or_insecure_redirect_is_rejected():
    for url in ("http://github.com/download", "https://github.com.evil.test/file",
                "https://user:password@github.com/file", "https://example.test/update"):
        with pytest.raises(updates.UpdateError):
            updates.trusted_url(url)


def test_failed_appimage_startup_restores_previous_binary(tmp_path):
    destination, package = tmp_path / "Suite.AppImage", tmp_path / "new.AppImage"
    destination.write_bytes(b"old")
    destination.chmod(0o755)
    package.write_bytes(b"new")
    manifest = signed_release(package=b"new")[0]
    with patch.object(maintenance, "healthy_launch", side_effect=updates.UpdateError("failed startup")):
        with pytest.raises(updates.UpdateError, match="failed startup"):
            maintenance.replace_image(destination, package, manifest, tmp_path / "recovery.json")
    assert destination.read_bytes() == b"old"
    if os.name == "posix":
        assert destination.stat().st_mode & 0o100
    assert not list(tmp_path.glob("*.staged-*"))


@pytest.mark.parametrize("fails", [True, False])
def test_windows_activation_changes_pointer_only_after_verified_startup(tmp_path, fails):
    (tmp_path / ".artian-install").touch()
    pointer = tmp_path / "current.json"
    previous = json.dumps({"version": "0.2.0"})
    pointer.write_text(previous, encoding="utf-8")
    resources = tmp_path / "versions" / "0.2.1" / "_internal" / "data"
    resources.mkdir(parents=True)
    (resources / "release.json").write_text(json.dumps({
        "version": "0.2.1", "target": "windows-x64", "commit": "a" * 40,
    }), encoding="utf-8")
    error = updates.UpdateError("failed startup") if fails else None
    with (
        patch.object(maintenance, "healthy_launch", side_effect=error) as launch,
        patch.object(maintenance, "status") as status,
    ):
        if fails:
            with pytest.raises(updates.UpdateError, match="failed startup"):
                maintenance.activate(tmp_path, "0.2.1", "a" * 40)
            assert pointer.read_text(encoding="utf-8") == previous
            status.assert_not_called()
        else:
            maintenance.activate(tmp_path, "0.2.1", "a" * 40)
            assert json.loads(pointer.read_text(encoding="utf-8")) == {"version": "0.2.1"}
            status.assert_called_once()
        launch.assert_called_once_with(
            [str(tmp_path / "versions" / "0.2.1" / "Artian-Weapon-Suite.exe")],
            "0.2.1", "a" * 40, "windows-x64",
        )


def test_interrupted_appimage_recovery_checks_backup_before_restoring(tmp_path):
    transaction = tmp_path / "updates" / "transaction"
    transaction.mkdir(parents=True)
    image = tmp_path / "Suite.AppImage"
    backup = tmp_path / "Suite.AppImage.previous-token"
    backup.write_bytes(b"damaged")
    journal = transaction / "recovery.json"
    journal.write_text(json.dumps({
        "destination": str(image), "backup": str(backup),
        "sha256": hashlib.sha256(b"previous image").hexdigest(),
    }), encoding="utf-8")
    with (
        patch.object(maintenance, "PATHS", replace(maintenance.PATHS, cache=tmp_path)),
        patch.object(maintenance, "status") as status,
    ):
        with pytest.raises(updates.UpdateError, match="checksum"):
            maintenance.recover_image(journal)
        assert not image.exists()
        status.assert_not_called()
        backup.write_bytes(b"previous image")
        maintenance.recover_image(journal)
        assert image.read_bytes() == b"previous image"
        assert not backup.exists()
        status.assert_called_once_with("recovered", "Previous AppImage restored. Start it again to continue.")


def test_health_handshake_rejects_another_version(tmp_path):
    def start(command, env):
        Path(env["ARTIAN_READY_FILE"]).write_text(json.dumps({
            "version": "0.2.0", "commit": "a" * 40, "target": "windows-x64",
        }), encoding="utf-8")
        return Mock()

    with (
        patch.object(maintenance, "PATHS", replace(maintenance.PATHS, cache=tmp_path)),
        patch.object(maintenance.subprocess, "Popen", side_effect=start),
    ):
        with pytest.raises(updates.UpdateError, match="does not match"):
            maintenance.healthy_launch(["not-executed"], "0.2.1", "a" * 40, "windows-x64")


def test_children_do_not_inherit_the_frozen_library_path():
    with patch.dict(os.environ, {
        "LD_LIBRARY_PATH": "/frozen", "LD_LIBRARY_PATH_ORIG": "/system", "KEEP": "yes",
    }, clear=True):
        assert maintenance.child_environment()["LD_LIBRARY_PATH"] == "/system"
        assert maintenance.child_environment()["KEEP"] == "yes"
        assert os.environ["LD_LIBRARY_PATH"] == "/frozen"
    with patch.dict(os.environ, {"LD_LIBRARY_PATH": "/frozen"}, clear=True):
        assert "LD_LIBRARY_PATH" not in maintenance.child_environment()


def test_maintenance_reverifies_staged_package_before_installing(tmp_path):
    manifest, raw, signature, key = signed_release()
    (tmp_path / "update-manifest.json").write_bytes(raw)
    (tmp_path / "update-manifest.sig").write_bytes(signature)
    package = tmp_path / updates.asset_name("0.2.1", "windows-x64")
    package.write_bytes(b"package")
    build = updates.BuildInfo("0.2.0", "b" * 40, "windows-x64", key, False)
    assert maintenance.verified_package(tmp_path, build) == (manifest, package)
    package.write_bytes(b"changed")
    with pytest.raises(updates.UpdateError, match="checksum"):
        maintenance.verified_package(tmp_path, build)


@pytest.mark.parametrize("fails", [True, False])
def test_installer_restores_windows_library_path_even_on_failure(tmp_path, fails):
    def previous_directory(size, buffer):
        buffer.value = "original"
        return len(buffer.value)

    error = subprocess.CalledProcessError(1, "installer") if fails else None
    with (
        patch("ctypes.WinDLL", create=True) as dll,
        patch.object(maintenance.subprocess, "run", side_effect=error),
    ):
        kernel = dll.return_value
        kernel.GetDllDirectoryW.side_effect = previous_directory
        if fails:
            with pytest.raises(subprocess.CalledProcessError):
                maintenance.run_installer(tmp_path / "setup.exe", tmp_path, tmp_path / "install.log")
        else:
            maintenance.run_installer(tmp_path / "setup.exe", tmp_path, tmp_path / "install.log")
        assert [call.args[0] for call in kernel.SetDllDirectoryW.call_args_list] == [None, "original"]
