import pydirectinput
import time
import logging
import ctypes

from .config import KEYBINDS, DELAYS, WINDOW_TITLE
from .screen_reader import ScreenReader, has_default_menu_highlights, has_return_without_saving_highlight


pydirectinput.FAILSAFE = True


class ReturnToTitleError(RuntimeError):
    """The return-to-title sequence stopped or could not be verified."""


class InputManager:
    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def focus_window(self, *, required: bool = False):
        try:
            hwnd = ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE)

            if hwnd:
                if ctypes.windll.user32.GetForegroundWindow() != hwnd:
                    self.logger.info(f"Activating window: {WINDOW_TITLE} (HWND: {hwnd})")
                    self._force_focus(hwnd)
                if required and ctypes.windll.user32.GetForegroundWindow() != hwnd:
                    raise RuntimeError("Could not focus the game window. Operation stopped before further input or capture.")
            else:
                if required:
                    raise RuntimeError(f"Game window '{WINDOW_TITLE}' not found. Operation stopped before further input or capture.")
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
            raise ReturnToTitleError("The game lost focus during the return-to-title sequence.")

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
            raise
        except Exception as ex:
            raise ReturnToTitleError(f"Could not complete the return-to-title sequence: {ex}") from ex

    def _return_to_title(self):
        self.logger.info("Executing return to title sequence...")
        for _ in range(5):
            self._press(KEYBINDS["MENU"], delay=DELAYS["RETURN_TO_TITLE"], refocus=False)

        self._verify_default_menu()
        self._press(KEYBINDS["TAB_LEFT"], delay=DELAYS["RETURN_TO_TITLE"], refocus=False)

        for _ in range(2):
            self._press(KEYBINDS["UP"], delay=DELAYS["AFTER_CLICK"], refocus=False)

        self._press(KEYBINDS["CONFIRM"], delay=DELAYS["AFTER_CLICK"], refocus=False)
        self._press(KEYBINDS["DOWN"], delay=DELAYS["AFTER_CLICK"], refocus=False)

        self._verify_return_without_saving()
        for _ in range(2):
            self._press(KEYBINDS["CONFIRM"], delay=DELAYS["RETURN_TO_TITLE"], refocus=False)

        self.logger.info("Return to title sequence finished.")

    def _verify_default_menu(self):
        from .ocr_handler import OCRHandler

        self._require_foreground()
        screen = ScreenReader()
        image = screen.capture_screen()
        if has_default_menu_highlights(image):
            ocr = OCRHandler()
            title = screen.crop_from_rect(image, (0.03, 0.14, 0.171, 0.181))
            first_row = screen.crop_from_rect(image, (0.049, 0.302, 0.162, 0.346))
            title_text = " ".join(" ".join(ocr.extract_text(title)).casefold().split())
            row_text = " ".join(" ".join(ocr.extract_text(first_row)).casefold().split())
            if title_text == "items & equipment" and row_text == "crafting list":
                self._require_foreground()
                if has_default_menu_highlights(screen.capture_screen()):
                    return
        raise ReturnToTitleError(
            "The far-left Items & Equipment tab and the Crafting List row could not both be "
            "verified as highlighted."
        )

    def _verify_return_without_saving(self):
        from .ocr_handler import OCRHandler

        screen = ScreenReader()
        ocr = OCRHandler()
        for _ in range(2):
            self._require_foreground()
            image = screen.capture_screen()
            if not has_return_without_saving_highlight(image):
                raise ReturnToTitleError(
                    "Return without Saving could not be verified as the only highlighted option. "
                    "Stopped before the final confirmations."
                )
            prompt = screen.crop_from_rect(image, (0.39, 0.375, 0.61, 0.421))
            option = screen.crop_from_rect(image, (0.405, 0.607, 0.600, 0.640))
            prompt_text = " ".join(" ".join(ocr.extract_text(prompt)).casefold().split())
            option_text = " ".join(" ".join(ocr.extract_text(option)).casefold().split())
            if prompt_text != "return to the title screen?" or option_text != "return without saving":
                raise ReturnToTitleError(
                    "The Return to Title dialog and Return without Saving text could not both be "
                    "verified. Stopped before the final confirmations."
                )
        self._require_foreground()
        if not has_return_without_saving_highlight(screen.capture_screen()):
            raise ReturnToTitleError(
                "The Return without Saving selection changed during verification. "
                "Stopped before the final confirmations."
            )

    def select_no_and_confirm(self):
        self.logger.info("Actions: Select No (Up -> Space)")
        self._press(KEYBINDS["UP"])
        time.sleep(DELAYS["AFTER_CLICK"])
        self._press(KEYBINDS["CONFIRM"])

    def cancel_selection(self):
        self.logger.info("Actions: Cancel")
        self._press(KEYBINDS["CANCEL"])
