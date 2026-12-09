import importlib.metadata
import json
import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files, collect_dynamic_libs, copy_metadata, get_package_paths,
)

root = Path(SPECPATH).parent
target = "windows" if sys.platform == "win32" else "linux"
stage = root / "build" / "standalone" / target / "resources"
metadata = json.loads((stage / "data" / "release.json").read_text(encoding="utf-8"))
resources = json.loads((stage / "resource-files.json").read_text(encoding="utf-8"))
datas = [(str(stage / name), str(Path(name).parent)) for name in resources]
binaries = []
for package in ("paddle", "paddlex", "paddleocr"):
    datas += collect_data_files(package, include_py_files=True)
    binaries += collect_dynamic_libs(package)

if sys.platform == "linux":
    # Paddle dlopens these by basename; the ELF loader searches the bundle root.
    paddle_libs = Path(get_package_paths("paddle")[1]) / "libs"
    binaries += [(str(path), ".") for path in paddle_libs.glob("*.so*") if path.is_file()]

# PaddleX checks optional dependencies through distribution metadata at runtime.
for distribution in importlib.metadata.distributions():
    name = distribution.metadata["Name"]
    if name and name.lower() not in {
        "pyinstaller", "pyinstaller-hooks-contrib", "pytest", "pluggy", "iniconfig",
    }:
        datas += copy_metadata(name)

a = Analysis(
    [str(root / "devtools" / "standalone_entry.py")],
    pathex=[str(root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["flet_desktop", "paddleocr", "pyarrow.parquet"],
    hookspath=[str(root / "devtools" / "pyinstaller_hooks")],
    excludes=["devtools.gui_text_editor", "pytest", "IPython", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="Artian-Weapon-Suite", console=metadata["candidate"] or sys.platform != "win32",
)
coll = COLLECT(
    exe, a.binaries, a.datas, strip=False, upx=False,
    name="Artian-Weapon-Suite",
)
