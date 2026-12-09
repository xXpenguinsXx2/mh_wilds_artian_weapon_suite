"""Build a native, offline-capable payload before wrapping it in an installer."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.request import urlopen

from devtools.build_dist import PROJECT_ROOT, RELEASE_FILES, release_config

APP_NAME = "Artian-Weapon-Suite"


def verified_file(path: Path, digest: str, size: int) -> bool:
    if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == digest


def download_verified(url: str, destination: Path, digest: str, size: int) -> None:
    if verified_file(destination, digest, size):
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=destination.parent, delete=False) as file:
            temporary = Path(file.name)
            received = 0
            with urlopen(url, timeout=60) as response:
                while chunk := response.read(1024 * 1024):
                    received += len(chunk)
                    if received > size:
                        raise ValueError(f"Download exceeds expected size: {url}")
                    file.write(chunk)
        if not verified_file(temporary, digest, size):
            raise ValueError(f"Download checksum or size mismatch: {url}")
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def prepare_resources(root: Path, stage: Path) -> None:
    resources = []
    for name in RELEASE_FILES:
        if name in {"main.py", "pyproject.toml", "uv.lock", ".python-version"}:
            continue
        source = root / name
        if source.is_symlink() or not source.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Invalid release resource: {source}")
        destination = stage / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        resources.append(name)
    config = Path("src") / "skill_reroller" / "config.toml"
    destination = stage / config
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(release_config(root / config), encoding="utf-8")
    resources.append(config.as_posix())

    model_lock = root / "devtools" / "ocr_models.json"
    models = json.loads(model_lock.read_text(encoding="utf-8"))
    (stage / "data" / "ocr").mkdir(parents=True, exist_ok=True)
    for model in models["models"]:
        for name, (digest, size) in model["files"].items():
            url = (
                f"https://huggingface.co/PaddlePaddle/{model['name']}"
                f"/resolve/{model['revision']}/{name}"
            )
            download_verified(url, stage / "data" / "ocr" / model["name"] / name, digest, size)
            resources.append(f"data/ocr/{model['name']}/{name}")
    shutil.copyfile(model_lock, stage / "data" / "ocr" / "models.json")

    # PaddlePaddle and the two selected model cards declare Apache-2.0.
    distribution = importlib.metadata.distribution("paddlepaddle")
    licenses = [
        path for path in distribution.files or []
        if path.name == "LICENSE" and ".dist-info" in str(path)
    ]
    if len(licenses) != 1:
        raise ValueError("Cannot locate the PaddlePaddle Apache-2.0 license.")
    license_path = distribution.locate_file(licenses[0])
    shutil.copyfile(license_path, stage / "data" / "ocr" / "LICENSE-APACHE-2.0")
    (stage / "data" / "ocr" / "NOTICE.txt").write_text(
        "OCR models: Copyright PaddlePaddle Authors, licensed under Apache-2.0.\n"
        "Models are redistributed unmodified. See models.json for immutable revisions\n"
        "and each model's README.md for attribution and original model-card information.\n"
        "Source: https://huggingface.co/PaddlePaddle\n",
        encoding="utf-8",
    )
    resources.extend([
        "data/ocr/models.json", "data/ocr/LICENSE-APACHE-2.0", "data/ocr/NOTICE.txt",
    ])
    (stage / "resource-files.json").write_text(json.dumps(resources), encoding="utf-8")


def build_metadata(root: Path, release: bool) -> dict:
    import tomllib
    from src.skill_reroller.updates import public_key_bytes, version_tuple

    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    version_tuple(version)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    key = os.environ.get("ARTIAN_UPDATE_PUBLIC_KEY") or None
    if key is not None:
        public_key_bytes(key)
    if release:
        if key is None:
            raise ValueError("ARTIAN_UPDATE_PUBLIC_KEY must be configured for a production release.")
        changed = subprocess.check_output(["git", "status", "--porcelain"], cwd=root, text=True)
        if changed:
            raise ValueError("Production builds require a clean, committed checkout.")
    return {
        "version": version, "commit": commit,
        "target": "windows-x64" if sys.platform == "win32" else "linux-x86_64",
        "updater_protocol": 1, "public_key": key, "candidate": not release,
    }


def build(root: Path = PROJECT_ROOT, *, release: bool = False) -> Path:
    if sys.platform not in {"win32", "linux"}:
        raise ValueError("Standalone packaging supports Windows and Linux only.")
    if platform.machine().lower() not in {"amd64", "x86_64"}:
        raise ValueError("Standalone packaging currently supports x64 only.")
    target = "windows" if sys.platform == "win32" else "linux"
    work = root / "build" / "standalone" / target
    stage = work / "resources"
    metadata = build_metadata(root, release)
    if sys.platform == "linux":
        subprocess.run(
            [sys.executable, "-c", "import paddle"],
            check=True,
        )
    prepare_resources(root, stage)
    (stage / "data" / "release.json").write_text(json.dumps(metadata), encoding="utf-8")
    resources = json.loads((stage / "resource-files.json").read_text(encoding="utf-8"))
    resources.append("data/release.json")
    (stage / "resource-files.json").write_text(json.dumps(resources), encoding="utf-8")
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm",
            "--distpath", str(root / "dist" / "standalone" / target),
            "--workpath", str(work / "pyinstaller"),
            str(root / "devtools" / "standalone.spec"),
        ],
        cwd=root,
        check=True,
    )
    payload = root / "dist" / "standalone" / target / APP_NAME
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm",
            "--distpath", str(work / "helper-output"),
            "--workpath", str(work / "helper-pyinstaller"),
            str(root / "devtools" / "maintenance.spec"),
        ], cwd=root, check=True,
    )
    shutil.copytree(work / "helper-output" / "Artian-Maintenance", payload / "maintenance")
    helper = payload / "maintenance" / ("Artian-Maintenance.exe" if sys.platform == "win32" else "Artian-Maintenance")
    subprocess.run([str(helper), "--help"], check=True)
    executable = payload / (f"{APP_NAME}.exe" if sys.platform == "win32" else APP_NAME)
    environment = dict(os.environ)
    environment.pop("LD_LIBRARY_PATH", None)
    with TemporaryDirectory(prefix="artian-smoke-") as cwd:
        subprocess.run(
            [str(executable), "--smoke-test"], cwd=cwd, env=environment, check=True,
        )
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="Require a clean checkout and update verification key")
    args = parser.parse_args()
    print(f"Standalone payload: {build(release=args.release)}")
