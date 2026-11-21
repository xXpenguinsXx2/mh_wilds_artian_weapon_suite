import cv2
import numpy as np
import logging
from PIL import ImageGrab
from .config import COORDINATES
from .capture_environment import load_environment


def _is_menu_image(image: np.ndarray) -> bool:
    if image.ndim != 3 or image.shape[2] != 3:
        return False
    h, w = image.shape[:2]
    return h >= 720 and abs(w / h - 16 / 9) <= 0.02


def _selected_fraction(
    image: np.ndarray, rect: tuple[float, float, float, float], saturation: int, value: int,
) -> float:
    h, w = image.shape[:2]
    x1, y1, x2, y2 = rect
    crop = image[round(y1 * h):round(y2 * h), round(x1 * w):round(x2 * w)]
    hue, sat, brightness = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    return float(np.mean((hue >= 20) & (hue <= 44) & (sat >= saturation) & (brightness >= value)))


def has_default_menu_highlights(image: np.ndarray) -> bool:
    """Check the selected tab glow, row cursor and row fill on the 16:9 menu."""
    if not _is_menu_image(image):
        return False

    return (
        _selected_fraction(image, (0.082, 0.202, 0.105, 0.248), 60, 140) >= 0.18
        and _selected_fraction(image, (0.033, 0.318, 0.041, 0.332), 65, 180) >= 0.25
        and _selected_fraction(image, (0.153, 0.301, 0.230, 0.347), 65, 95) >= 0.45
    )


def has_return_without_saving_highlight(image: np.ndarray) -> bool:
    """Require the middle option's bright borders, with no highlight on either neighbor."""
    if not _is_menu_image(image):
        return False
    middle = ((0.354, 0.598, 0.646, 0.606), (0.354, 0.645, 0.646, 0.653))
    neighbors = (
        (0.354, 0.540, 0.646, 0.548), (0.354, 0.583, 0.646, 0.591),
        (0.354, 0.659, 0.646, 0.667), (0.354, 0.703, 0.646, 0.711),
    )
    return (
        all(_selected_fraction(image, rect, 65, 180) >= 0.07 for rect in middle)
        and all(_selected_fraction(image, rect, 65, 180) < 0.03 for rect in neighbors)
    )


class ScreenReader:
    def __init__(self, *, skill_area: tuple | None = None):
        self.logger = logging.getLogger(__name__)
        self.skill_area = COORDINATES.get("SKILL_AREA")

        if not self.skill_area:
            self.logger.error("SKILL_AREA not found in configuration.")
            raise ValueError("Configuration error: SKILL_AREA is missing.")
        self.skill_area = (
            load_environment(self.skill_area).skill_area if skill_area is None else skill_area
        )

    # Capture the full screen.
    def capture_screen(self) -> np.ndarray:
        try:
            screenshot = ImageGrab.grab()
            img_np = np.array(screenshot)
            # Convert to BGR for OpenCV.
            img_bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
            return img_bgr
        except Exception as e:
            self.logger.error(f"Screen capture failed: {e}")
            raise

    # Crop the region specified by relative coordinates.
    def crop_from_rect(self, image: np.ndarray, relative_rect: tuple) -> np.ndarray:
        if image is None or image.size == 0:
            return np.zeros((1, 1, 3), dtype=np.uint8)

        h, w = image.shape[:2]

        if len(relative_rect) == 4:
            rx1, ry1, rx2, ry2 = relative_rect
            ix1 = int(rx1 * w)
            iy1 = int(ry1 * h)
            ix2 = int(rx2 * w)
            iy2 = int(ry2 * h)

            # Clamp coordinates to the image bounds.
            ix1 = max(0, min(ix1, w))
            iy1 = max(0, min(iy1, h))
            ix2 = max(0, min(ix2, w))
            iy2 = max(0, min(iy2, h))

            return image[iy1:iy2, ix1:ix2]

        return np.zeros((1, 1, 3), dtype=np.uint8)

    # Crop the skill display area.
    def get_skill_area_image(self) -> np.ndarray:
        full_screen = self.capture_screen()
        cropped = self.crop_from_rect(full_screen, self.skill_area)

        if cropped.size == 0:
            self.logger.warning("Cropped image is empty. Check coordinates.")
            return np.zeros((1, 1, 3), dtype=np.uint8)

        return cropped
