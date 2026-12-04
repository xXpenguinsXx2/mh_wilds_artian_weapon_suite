"""Drag-select a normalized skill rectangle from a frozen primary-screen image."""

import cv2
import numpy as np

from .capture_environment import CaptureEnvironment, save_environment
from .ui_strings import ui_text


def select_skill_region(image: np.ndarray) -> tuple[float, float, float, float] | None:
    if image is None or image.size == 0:
        raise ValueError(ui_text('error_044'))
    height, width = image.shape[:2]
    scale = min(1.0, 1280 / width, 720 / height)
    preview = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))))
    title = "Select BOTH skill lines - drag, Enter/Space to accept, C/Esc to cancel"
    try:
        x, y, w, h = cv2.selectROI(title, preview, showCrosshair=True, fromCenter=False)
    finally:
        cv2.destroyWindow(title)
    if not w or not h:
        return None
    ph, pw = preview.shape[:2]
    area = (x / pw, y / ph, (x + w) / pw, (y + h) / ph)
    return CaptureEnvironment("Custom", area).skill_area


def main():
    from .input_manager import InputManager
    from .screen_reader import ScreenReader
    from .config import COORDINATES

    InputManager().focus_window(required=True)
    area = select_skill_region(ScreenReader(skill_area=COORDINATES["SKILL_AREA"]).capture_screen())
    if area is None:
        print("Selection cancelled. Settings were not changed.")
        return
    save_environment(CaptureEnvironment("Custom", area))
    print(f"Saved global custom skill rectangle: {area}")


if __name__ == "__main__":
    main()
