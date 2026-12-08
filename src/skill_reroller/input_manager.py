import time
import logging
import ctypes
from typing import TYPE_CHECKING

from .platform_support import pydirectinput, require_automation
from .config import KEYBINDS, DELAYS, WINDOW_TITLE
from .screen_reader import (
    ScreenReader, menu_cursor_text_regions, has_return_without_saving_highlight,
    save_error_screenshot,
)
from .ui_strings import ui_text

if TYPE_CHECKING:
    from .ocr_handler import OCRHandler


class ReturnToTitleError(RuntimeError):
    """The return-to-title sequence stopped or could not be verified."""


class InputManager:
    def __init__(self):
        require_automation()
        self.logger = logging.getLogger(__name__)

    def focus_window(self, *, required: bool = False):
        try:
            hwnd = ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE)

            if hwnd:
                if ctypes.windll.user32.GetForegroundWindow() != hwnd:
                    self.logger.info(f"Activating window: {WINDOW_TITLE} (HWND: {hwnd})")
                    self._force_focus(hwnd)
                if required and ctypes.windll.user32.GetForegroundWindow() != hwnd:
                    raise RuntimeError(ui_text('error_139'))
            else:
                if required:
                    raise RuntimeError(ui_text('error_140', WINDOW_TITLE=WINDOW_TITLE))
                self.logger.warning(
                    f"Window '{WINDOW_TITLE}' not found. Please activate it manually."
                )

        except Exception as e:
            self.logger.error(f"Failed to activate window logic: {e}")
            if required:
                raise

    def _force_focus(self, hwnd):
        """Use an Alt-key press to work around the Windows foreground lock."""
        self.logger.info("Simulating ALT key press to bypass foreground lock...")
        pydirectinput.press("alt")
        time.sleep(0.1)
        ctypes.windll.user32.SetForegroundWindow(hwnd)
        time.sleep(1.0)

    def _require_foreground(self):
        windows = ctypes.windll.user32
        hwnd = windows.FindWindowW(None, WINDOW_TITLE)
        if not hwnd or windows.GetForegroundWindow() != hwnd:
            raise ReturnToTitleError(ui_text('error_141'))

    def _press(self, key: str, delay: float = 0.0, *, refocus: bool = True):
        if refocus:
            self.focus_window(required=True)
        else:
            self._require_foreground()
        try:
            self.logger.debug(f"Pressing key: {key}")
            pydirectinput.press(key)
            if delay > 0:
                time.sleep(delay)
        except Exception as e:
            self.logger.error(f"Key press failed: {e}")
            raise

    def execute_reroll_sequence(self):
        self.logger.info("Executing reroll sequence (G -> Space -> Space)...")
        self._press(KEYBINDS["AUTO_SELECT"], delay=DELAYS["AFTER_CLICK"])
        self._press(KEYBINDS["CONFIRM"], delay=DELAYS["AFTER_CLICK"])
        self._press(KEYBINDS["CONFIRM"])
        self.logger.info("Reroll sequence initiated.")

    def return_to_title(self):
        try:
            self._return_to_title()
        except ReturnToTitleError:
            save_error_screenshot("return_to_title")
            raise
        except Exception as ex:
            save_error_screenshot("return_to_title")
            raise ReturnToTitleError(ui_text('error_142', ex=ex)) from ex

    def _return_to_title(self):
        from .ocr_handler import OCRHandler

        self.logger.info("Executing return to title sequence...")
        for _ in range(5):
            self._press(KEYBINDS["MENU"], delay=DELAYS["RETURN_TO_TITLE"], refocus=False)

        screen = ScreenReader()
        ocr = OCRHandler()
        if not self._verify_menu_selection(screen, ocr):
            self._press(KEYBINDS["TAB_LEFT"], delay=DELAYS["RETURN_TO_TITLE"], refocus=False)
            for _ in range(2):
                self._press(KEYBINDS["UP"], delay=DELAYS["AFTER_CLICK"], refocus=False)
            if not self._verify_menu_selection(screen, ocr):
                raise ReturnToTitleError(
                    ui_text('error_143')
                )

        self._press(KEYBINDS["CONFIRM"], delay=DELAYS["AFTER_CLICK"], refocus=False)
        self._press(KEYBINDS["DOWN"], delay=DELAYS["AFTER_CLICK"], refocus=False)

        self._verify_return_without_saving()
        for _ in range(2):
            self._press(KEYBINDS["CONFIRM"], delay=DELAYS["RETURN_TO_TITLE"], refocus=False)

        self.logger.info("Return to title sequence finished.")

    def _verify_menu_selection(self, screen: ScreenReader, ocr: "OCRHandler") -> bool:
        previous: tuple[int, int, int, int] | None = None
        for _ in range(2):
            self._require_foreground()
            image = screen.capture_screen()
            matches: list[tuple[int, int, int, int]] = []
            readings = []
            for rect in menu_cursor_text_regions(image):
                x1, y1, x2, y2 = rect
                text = " ".join(" ".join(ocr.extract_text(image[y1:y2, x1:x2])).casefold().split())
                readings.append((rect, text))
                if text == "return to title screen":
                    matches.append(rect)
            self.logger.info("Menu cursor OCR candidates: %r", readings)
            if len(matches) != 1:
                self.logger.warning(
                    "Could not identify exactly one yellow cursor beside Return to Title Screen. "
                    "Cursor OCR readings: %r.", readings,
                )
                return False
            current = matches[0]
            if previous is not None and any(
                abs(a - b) > image.shape[0] * 0.01 for a, b in zip(current, previous)
            ):
                self.logger.warning("The menu cursor selection changed during verification.")
                return False
            previous = current
        self._require_foreground()
        return True

    def _verify_return_without_saving(self):
        from .ocr_handler import OCRHandler

        screen = ScreenReader()
        ocr = OCRHandler()
        for _ in range(2):
            self._require_foreground()
            image = screen.capture_screen()
            if not has_return_without_saving_highlight(image):
                raise ReturnToTitleError(
                    ui_text('error_144')
                )
            prompt = screen.crop_from_rect(image, (0.39, 0.375, 0.61, 0.421))
            option = screen.crop_from_rect(image, (0.405, 0.607, 0.600, 0.640))
            prompt_text = " ".join(" ".join(ocr.extract_text(prompt)).casefold().split())
            option_text = " ".join(" ".join(ocr.extract_text(option)).casefold().split())
            if prompt_text != "return to the title screen?" or option_text != "return without saving":
                raise ReturnToTitleError(
                    ui_text('error_145')
                )
        self._require_foreground()
        if not has_return_without_saving_highlight(screen.capture_screen()):
            raise ReturnToTitleError(
                ui_text('error_146')
            )

    def select_no_and_confirm(self):
        self.logger.info("Actions: Select No (Up -> Space)")
        self._press(KEYBINDS["UP"])
        time.sleep(DELAYS["AFTER_CLICK"])
        self._press(KEYBINDS["CONFIRM"])

    def cancel_selection(self):
        self.logger.info("Actions: Cancel")
        self._press(KEYBINDS["CANCEL"])
