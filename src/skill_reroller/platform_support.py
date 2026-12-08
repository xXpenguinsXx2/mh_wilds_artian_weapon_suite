"""Availability guards for platform-specific automation dependencies.

``pydirectinput`` is Windows-only and fails at import elsewhere, and
``keyboard`` requires root privileges on Linux. Importing them defensively
lets the GUI and the data/analysis tooling run on any platform, while
automation features raise a clear error instead of crashing at startup.
"""
import logging

from .ui_strings import ui_text

logger = logging.getLogger(__name__)

try:
    import pydirectinput
    pydirectinput.FAILSAFE = True
except Exception as ex:  # Windows-only module.
    pydirectinput = None
    logger.warning("Game automation is unavailable on this platform: %s", ex)

try:
    import keyboard
except Exception as ex:  # Requires root on Linux.
    keyboard = None
    logger.warning("Stop-key detection is unavailable on this platform: %s", ex)

AUTOMATION_AVAILABLE = pydirectinput is not None


def require_automation() -> None:
    """Raise a clear error when game automation cannot run on this platform."""
    if not AUTOMATION_AVAILABLE:
        raise RuntimeError(ui_text('error_245'))


def stop_key_pressed(key: str) -> bool:
    """Return True while the stop hotkey is held; False when detection is unsupported."""
    if keyboard is None:
        return False
    return keyboard.is_pressed(key)
