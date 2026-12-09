"""Out-of-process installation and stable Windows launch entry point."""

import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psutil
from filelock import FileLock

from .app_paths import PATHS, atomic_write
from .updates import BuildInfo, UpdateError, asset_name, verify_manifest, version_tuple


def child_environment() -> dict[str, str]:
    environment = dict(os.environ)
    if "LD_LIBRARY_PATH_ORIG" in environment:
        environment["LD_LIBRARY_PATH"] = environment["LD_LIBRARY_PATH_ORIG"]
    else:
        environment.pop("LD_LIBRARY_PATH", None)
    return environment


def app_lock() -> FileLock:
    PATHS.state.mkdir(parents=True, exist_ok=True)
    return FileLock(PATHS.state / "application.lock")


def status(state: str, message: str) -> None:
    atomic_write(PATHS.state / "update-status.json", json.dumps({"state": state, "message": message}))


def windows_root() -> Path:
    root = Path(sys.executable).resolve().parents[2]
    if not (root / ".artian-install").is_file() or root / "versions" / BuildInfo.load().version != Path(sys.executable).parent:
        raise UpdateError("Use the installed Start Menu launcher, or download the installer manually.")
    return root


def image_path() -> Path:
    value = os.environ.get("APPIMAGE")
    if not value:
        raise UpdateError("Automatic installation requires the original AppImage, not an extracted payload.")
    image = Path(value).resolve(strict=True)
    if image.stat().st_uid != os.getuid() or not os.access(image.parent, os.W_OK):
        raise UpdateError("This AppImage is not user-writable. Download and replace it manually.")
    return image


def start_install(package: Path) -> None:
    build = BuildInfo.load()
    if build.candidate or not PATHS.installed:
        raise UpdateError("Only installed stable releases can install updates.")
    folder = package.parent.resolve(strict=True)
    if not folder.is_relative_to((PATHS.cache / "updates").resolve()):
        raise UpdateError("Update package is outside the application cache.")
    destination = windows_root() if sys.platform == "win32" else image_path()
    helper = Path(sys.executable).parent / "maintenance"
    worker = folder / ("worker-" + uuid.uuid4().hex)
    shutil.copytree(helper, worker)
    request = {
        "destination": str(destination),
        "parent": os.getpid(),
        "parent_start": psutil.Process().create_time(),
    }
    atomic_write(folder / "request.json", json.dumps(request))
    executable = worker / ("Artian-Maintenance.exe" if sys.platform == "win32" else "Artian-Maintenance")
    subprocess.Popen(
        [str(executable), "install", "--request", str(folder / "request.json")],
        env=child_environment(),
    )


def mark_ready() -> None:
    value = os.environ.get("ARTIAN_READY_FILE")
    if not value:
        return
    path = Path(value).resolve()
    if not path.is_relative_to(PATHS.cache.resolve()):
        raise UpdateError("Invalid update readiness destination.")
    build = BuildInfo.load()
    atomic_write(path, json.dumps({
        "version": build.version, "commit": build.commit, "target": build.target,
    }))


def healthy_launch(command: list[str], version: str, commit: str, target: str) -> None:
    folder = PATHS.cache / "health" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    ready = folder / "ready.json"
    env = dict(child_environment(), ARTIAN_READY_FILE=str(ready))
    child = subprocess.Popen(command, env=env)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if ready.exists():
            result = json.loads(ready.read_text(encoding="utf-8"))
            if result != {"version": version, "commit": commit, "target": target}:
                raise UpdateError("The restarted app does not match the verified release.")
            return
        if child.poll() is not None:
            raise UpdateError(f"The updated app exited before becoming ready (exit {child.returncode}).")
        time.sleep(0.2)
    raise UpdateError("Updated app did not confirm startup. Close it before using the recovery launcher.")


def activate(root: Path, version: str, expected_commit: str | None = None) -> None:
    version_tuple(version)
    root = root.resolve(strict=True)
    if not (root / ".artian-install").is_file():
        raise UpdateError("This is not an Artian per-user installation.")
    payload = root / "versions" / version
    metadata = json.loads((payload / "_internal" / "data" / "release.json").read_text(encoding="utf-8"))
    if (
        metadata["version"] != version or metadata["target"] != "windows-x64"
        or (expected_commit is not None and metadata["commit"] != expected_commit)
    ):
        raise UpdateError("Installer payload does not match the requested release.")
    healthy_launch([str(payload / "Artian-Weapon-Suite.exe")], version, metadata["commit"], "windows-x64")
    atomic_write(root / "current.json", json.dumps({"version": version}))
    status("ready", f"Version {version} started successfully.")


def launch(root: Path) -> None:
    root = root.resolve(strict=True)
    if not (root / ".artian-install").is_file():
        raise UpdateError("Invalid application installation.")
    with FileLock(PATHS.state / "installation.lock").acquire(timeout=0):
        version = json.loads((root / "current.json").read_text(encoding="utf-8"))["version"]
        version_tuple(version)
        subprocess.Popen(
            [str(root / "versions" / version / "Artian-Weapon-Suite.exe")],
            env=child_environment(),
        )


def run_installer(package: Path, destination: Path, log: Path) -> None:
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetDllDirectoryW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p]
    kernel.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
    previous = ctypes.create_unicode_buffer(32768)
    if kernel.GetDllDirectoryW(len(previous), previous) >= len(previous):
        raise UpdateError("The current Windows library path is too long.")
    if not kernel.SetDllDirectoryW(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        subprocess.run([
            str(package), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
            "/ARTIANUPDATE=1", f"/DIR={destination}", f"/LOG={log}",
        ], check=True, env=child_environment())
    finally:
        if not kernel.SetDllDirectoryW(previous.value or None):
            raise ctypes.WinError(ctypes.get_last_error())


def verified_package(folder: Path, build: BuildInfo) -> tuple[dict, Path]:
    if not build.public_key:
        raise UpdateError("This client has no update verification key.")
    manifest = verify_manifest(
        (folder / "update-manifest.json").read_bytes(),
        (folder / "update-manifest.sig").read_bytes(), build.public_key,
    )
    if version_tuple(manifest["version"]) <= version_tuple(build.version):
        raise UpdateError("Refusing to reinstall or downgrade the current version.")
    asset = next(item for item in manifest["assets"] if item["target"] == build.target)
    package = folder / asset_name(manifest["version"], build.target)
    if package.is_symlink() or package.stat().st_size != asset["size"]:
        raise UpdateError("Staged update package size changed.")
    with package.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != asset["sha256"]:
            raise UpdateError("Staged update package checksum changed.")
    return manifest, package


def replace_image(destination: Path, package: Path, manifest: dict, journal: Path, before_launch=lambda: None) -> None:
    token = uuid.uuid4().hex
    backup = destination.with_name(destination.name + f".previous-{token}")
    staged = destination.with_name(destination.name + f".staged-{token}")
    with destination.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    atomic_write(journal, json.dumps({
        "destination": str(destination), "backup": str(backup), "sha256": digest,
    }))
    try:
        shutil.copyfile(package, staged)
        expected = next(asset["sha256"] for asset in manifest["assets"] if asset["target"] == "linux-x86_64")
        with staged.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise UpdateError("AppImage checksum changed during staging.")
        staged.chmod(destination.stat().st_mode | 0o100)
        destination.replace(backup)
        staged.replace(destination)
        before_launch()
        healthy_launch([str(destination)], manifest["version"], manifest["commit"], "linux-x86_64")
    except (OSError, ValueError, UpdateError, subprocess.SubprocessError):
        if backup.exists():
            failed = destination.with_name(destination.name + f".failed-{token}")
            if destination.exists():
                destination.replace(failed)
            backup.replace(destination)
        raise
    finally:
        staged.unlink(missing_ok=True)


def recover_image(journal: Path) -> None:
    if not journal.resolve(strict=True).is_relative_to((PATHS.cache / "updates").resolve()):
        raise UpdateError("Recovery journal is outside the application cache.")
    data = json.loads(journal.read_text(encoding="utf-8"))
    destination, backup = Path(data["destination"]), Path(data["backup"])
    if (
        destination.parent != backup.parent or backup.is_symlink()
        or not backup.name.startswith(destination.name + ".previous-")
    ):
        raise UpdateError("Invalid image recovery journal.")
    with backup.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != data["sha256"]:
            raise UpdateError("Recovery image checksum mismatch.")
    if destination.exists():
        raise UpdateError("An AppImage already exists at the destination. Close and move it before recovery.")
    backup.replace(destination)
    status("recovered", "Previous AppImage restored. Start it again to continue.")


def install(request_path: Path) -> None:
    folder = request_path.parent.resolve(strict=True)
    if not folder.is_relative_to((PATHS.cache / "updates").resolve()):
        raise UpdateError("Invalid update transaction location.")
    build = BuildInfo.load()
    manifest, package = verified_package(folder, build)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    try:
        parent = psutil.Process(request["parent"])
        if abs(parent.create_time() - request["parent_start"]) > 0.1:
            raise UpdateError("The application process identity changed. Retry from the app.")
        parent.wait(timeout=120)
    except psutil.NoSuchProcess:
        pass
    destination = Path(request["destination"]).resolve(strict=True)
    with FileLock(PATHS.state / "installation.lock").acquire(timeout=0):
        lock = app_lock()
        lock.acquire(timeout=0)
        try:
            status("installing", f"Installing version {manifest['version']}.")
            if build.target == "windows-x64":
                if not (destination / ".artian-install").is_file():
                    raise UpdateError("Invalid Windows installation destination.")
                run_installer(package, destination, folder / "installer.log")
                lock.release()
                activate(destination, manifest["version"], manifest["commit"])
            else:
                if destination.stat().st_uid != os.getuid():
                    raise UpdateError("Cannot replace another user's AppImage.")
                replace_image(destination, package, manifest, folder / "recovery.json", lock.release)
                status("ready", f"Version {manifest['version']} started successfully.")
        finally:
            if lock.is_locked:
                lock.release()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["launch", "activate", "install", "recover"])
    parser.add_argument("--root", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    PATHS.state.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=PATHS.state / "maintenance.log", level=logging.INFO)
    try:
        if args.action == "launch" and args.root is not None:
            launch(args.root)
        elif args.action == "activate" and args.root is not None and args.version:
            with FileLock(PATHS.state / "installation.lock").acquire(timeout=0):
                activate(args.root, args.version)
        elif args.action == "install" and args.request is not None:
            install(args.request)
        elif args.action == "recover" and args.request is not None:
            with FileLock(PATHS.state / "installation.lock").acquire(timeout=0), app_lock().acquire(timeout=0):
                recover_image(args.request)
        else:
            parser.error("Missing action arguments.")
    except (OSError, ValueError, KeyError, UpdateError, subprocess.SubprocessError, psutil.Error) as ex:
        logging.exception("Application maintenance failed")
        status("failed", str(ex))
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, str(ex), "Artian Weapon Suite update failed", 0x10)
        raise SystemExit(str(ex)) from ex
