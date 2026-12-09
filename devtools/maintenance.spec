import sys
import json
from pathlib import Path

root = Path(SPECPATH).parent
target = "windows" if sys.platform == "win32" else "linux"
metadata = root / "build" / "standalone" / target / "resources" / "data" / "release.json"
candidate = json.loads(metadata.read_text(encoding="utf-8"))["candidate"]
a = Analysis(
    [str(root / "devtools" / "maintenance_entry.py")],
    pathex=[str(root)],
    datas=[(str(metadata), "data")],
    excludes=["src.skill_reroller.gui", "flet", "paddle", "paddleocr", "paddlex", "cv2", "numpy"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="Artian-Maintenance",
    console=candidate or sys.platform != "win32",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Artian-Maintenance")
