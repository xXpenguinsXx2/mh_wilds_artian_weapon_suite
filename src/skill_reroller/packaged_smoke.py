"""Offline packaging acceptance checks, invoked explicitly by the build runner."""

import json
import hashlib
import sys
from pathlib import Path


def run() -> None:
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Run --smoke-test using the frozen application.")

    import cv2
    import numpy as np
    import pyarrow.parquet as pq
    import flet_desktop
    from .ocr_handler import OCRHandler
    from .ui_strings import ui_text
    from .updates import BuildInfo

    build = BuildInfo.load()

    resources = Path(__file__).resolve().parents[2]
    viewer_dir = Path(flet_desktop.get_package_bin_dir())
    if sys.platform == "win32":
        viewer = viewer_dir / "flet" / "flet.exe"
    else:
        viewer = viewer_dir / "flet-linux-amd64.tar.gz"
    if not viewer.is_file():
        raise RuntimeError(f"Missing packaged Flet viewer: {viewer}")
    if not ui_text("title_002"):
        raise RuntimeError("GUI dictionary failed to load.")
    models = json.loads((resources / "data" / "ocr" / "models.json").read_text(encoding="utf-8"))
    for model in models["models"]:
        for name, (digest, size) in model["files"].items():
            path = resources / "data" / "ocr" / model["name"] / name
            with path.open("rb") as file:
                if path.stat().st_size != size or hashlib.file_digest(file, "sha256").hexdigest() != digest:
                    raise RuntimeError(f"Bundled OCR model checksum mismatch: {path}")
    rows = pq.read_metadata(resources / "data" / "master_gl.parquet").num_rows
    if rows < 1:
        raise RuntimeError("Bundled master ledger is empty.")
    for name in ("white-sands.jpg", "hoh-rainforest.jpg", "kilauea.jpg"):
        if cv2.imread(str(resources / "data" / "backgrounds" / name)) is None:
            raise RuntimeError(f"Bundled background cannot be read: {name}")

    image = np.full((160, 900, 3), 255, dtype=np.uint8)
    cv2.putText(image, "Scaling Prowess", (25, 100), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3)

    text = OCRHandler().extract_text(image)
    if not any("scaling prowess" in value.lower() for value in text):
        raise RuntimeError(f"Packaged OCR did not recognize the acceptance image: {text!r}")

    print(json.dumps({
        "version": build.version, "target": build.target, "candidate": build.candidate,
        "offline_ocr": text, "master_rows": rows, "flet_viewer": str(viewer),
    }))
