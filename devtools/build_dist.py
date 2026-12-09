import re
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile
from shutil import copyfileobj

PROJECT_ROOT = Path(__file__).resolve().parents[1]
UV_PLATFORM = "x86_64-pc-windows-msvc"
OUTPUT_ZIP_NAME = "Artian-Weapon-Suite-Windows.zip"

RELEASE_FILES = (
    "main.py", "pyproject.toml", "uv.lock", ".python-version", "LICENSE", "README.md",
    "data/master_gl.parquet",
    "data/backgrounds/white-sands.jpg", "data/backgrounds/hoh-rainforest.jpg",
    "data/backgrounds/kilauea.jpg",
    "data/gui/errors.json", "data/gui/warnings.json", "data/gui/buttons.json",
    "data/gui/titles.json", "data/gui/labels.json", "data/gui/tooltips.json",
    "data/gui/hints.json", "data/gui/options.json", "data/gui/statuses.json",
    "data/gui/help.json", "data/gui/text.json",
    "data/gui/images/GS.png", "data/gui/images/LS.png", "data/gui/images/SnS.png",
    "data/gui/images/DB.png", "data/gui/images/Ha.png", "data/gui/images/HH.png",
    "data/gui/images/La.png", "data/gui/images/GL.png", "data/gui/images/SA.png",
    "data/gui/images/CB.png", "data/gui/images/IG.png", "data/gui/images/LBG.png",
    "data/gui/images/HBG.png", "data/gui/images/Bow.png",
    "data/gui/images/Fire.png", "data/gui/images/Water.png", "data/gui/images/Thunder.png",
    "data/gui/images/Ice.png", "data/gui/images/Dragon.png", "data/gui/images/Poison.png",
    "data/gui/images/Paralysis.png", "data/gui/images/Sleep.png", "data/gui/images/Blast.png",
    "data/gui/images/Non-elemental.png",
)

LAUNCHER = r"""@echo off
setlocal
if not exist "%~dp0uv\uv.exe" (
    echo Extract the entire ZIP before starting Artian Weapon Suite.
    pause
    exit /b 1
)
cd /d "%~dp0" || exit /b 1
"%~dp0uv\uv.exe" run --locked main.py
set "APP_EXIT=%ERRORLEVEL%"
if not "%APP_EXIT%"=="0" pause
exit /b %APP_EXIT%
"""

NOTICES = """This release includes uv (MIT), from https://github.com/astral-sh/uv.
See uv/LICENSE-MIT for its license.
"""


def release_config(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    expected = tomllib.loads(text)
    for section, key, literal in (
        ("output", "dir", '"data/output/skill_reroller"'),
        ("reroll", "current_confirmed_count", "0"),
        ("reroll", "target_combinations", "[]"),
        ("selection", "last_character", '""'),
        ("selection", "last_weapon", '""'),
        ("selection", "last_element", '""'),
    ):
        if key in expected[section]:
            expected[section][key] = tomllib.loads(f"value = {literal}")["value"]
            pattern = rf"(^\[{section}\][^\n]*\n(?:(?!\[)[^\n]*\n)*?[ \t]*{key}[ \t]*=)[^\n]*"
            text = re.sub(pattern, lambda match: f"{match[1]} {literal}", text, flags=re.MULTILINE)
    if tomllib.loads(text) != expected or expected["output"].get("dir") != "data/output/skill_reroller":
        raise ValueError(f"Could not reset personal settings in {path}; ZIP not created.")
    return text


def download_uv(work: Path) -> Path:
    destination = work / "uv.zip"
    url = f"https://github.com/astral-sh/uv/releases/latest/download/uv-{UV_PLATFORM}.zip"
    print(f"Downloading uv for Windows x64: {url}", flush=True)
    with urlopen(url, timeout=60) as response, destination.open("wb") as file:
        copyfileobj(response, file)
    return destination


def read_uv_license() -> bytes:
    url = "https://raw.githubusercontent.com/astral-sh/uv/main/LICENSE-MIT"
    with urlopen(url, timeout=60) as response:
        license_text = response.read()
    if b"Permission is hereby granted" not in license_text:
        raise ValueError("Could not verify the uv MIT license text.")
    return license_text


def build_zip(root: Path = PROJECT_ROOT) -> Path:
    output = root / "dist" / OUTPUT_ZIP_NAME
    inputs = [root / name for name in RELEASE_FILES]
    source = root / "src" / "skill_reroller"
    inputs.extend(sorted(source.glob("*.py")))
    config = source / "config.toml"
    clean_config = release_config(config)
    for path in inputs:
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Missing or invalid release input: {path}")
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="release-", dir=output.parent) as temp:
        work = Path(temp)
        uv_package = download_uv(work)
        staged = work / output.name
        with ZipFile(uv_package) as uv_zip, ZipFile(staged, "w", ZIP_DEFLATED) as archive:
            members = [member for member in uv_zip.namelist() if member.rsplit("/", 1)[-1] == "uv.exe"]
            if len(members) != 1 or not uv_zip.getinfo(members[0]).file_size:
                raise ValueError("uv download does not contain a single valid uv.exe.")
            archive.writestr("uv/uv.exe", uv_zip.read(members[0]))
            archive.writestr("uv/LICENSE-MIT", read_uv_license())
            for path in inputs:
                archive.write(path, path.relative_to(root).as_posix())
            archive.writestr(config.relative_to(root).as_posix(), clean_config)
            archive.writestr("Start Artian Weapon Suite.bat", LAUNCHER.replace("\n", "\r\n"))
            archive.writestr("ThirdPartyNotices.txt", NOTICES)
        with ZipFile(staged) as archive:
            if broken := archive.testzip():
                raise ValueError(f"ZIP verification failed for {broken}.")
        staged.replace(output)
    return output


if __name__ == "__main__":
    print(f"Ready to share: {build_zip()}")
