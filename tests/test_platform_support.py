import pytest

from src.skill_reroller import platform_support
from src.skill_reroller.input_manager import InputManager


def test_require_automation_raises_clear_error_when_unavailable(monkeypatch):
    monkeypatch.setattr(platform_support, "AUTOMATION_AVAILABLE", False)
    with pytest.raises(RuntimeError, match="requires Windows"):
        platform_support.require_automation()


def test_require_automation_passes_when_available(monkeypatch):
    monkeypatch.setattr(platform_support, "AUTOMATION_AVAILABLE", True)
    platform_support.require_automation()


def test_input_manager_refuses_construction_without_automation(monkeypatch):
    monkeypatch.setattr(platform_support, "AUTOMATION_AVAILABLE", False)
    with pytest.raises(RuntimeError, match="requires Windows"):
        InputManager()


def test_stop_key_pressed_is_false_without_keyboard_support(monkeypatch):
    monkeypatch.setattr(platform_support, "keyboard", None)
    assert platform_support.stop_key_pressed("q") is False


def test_stop_key_pressed_delegates_to_keyboard(monkeypatch):
    class FakeKeyboard:
        def is_pressed(self, key):
            return key == "q"

    monkeypatch.setattr(platform_support, "keyboard", FakeKeyboard())
    assert platform_support.stop_key_pressed("q") is True
    assert platform_support.stop_key_pressed("x") is False
