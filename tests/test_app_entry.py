"""The launcher: ``python gui/main.py`` must always end up with a visible window.

Qt's ``offscreen`` / ``minimal`` platform plugins draw into a hidden screen without
any font (hence the "QFontDatabase: Cannot find font directory" and "This plugin does
not support propagateSizeHints()" warnings). They are what the test suite and the icon
generator select, so a shell that ran them keeps ``QT_QPA_PLATFORM=offscreen`` and the
desktop application has to ignore it.
"""
import os

import pytest

pytest.importorskip("PySide6")

from app import main as app_main  # noqa: E402


@pytest.fixture
def desktop(monkeypatch):
    """Pretend the session has a screen (always true on Windows and macOS)."""
    monkeypatch.setattr(app_main, "has_display", lambda: True)


@pytest.mark.parametrize(
    "value",
    [
        "offscreen",
        "OFFSCREEN",
        " offscreen ",
        "minimal",
        "minimalegl",
        "linuxfb",
        "vnc",
        "minimal:size=800x600",
        "offscreen;minimal",
    ],
)
def test_a_headless_platform_is_dropped_on_a_desktop(desktop, monkeypatch, value):
    """A leftover offscreen / minimal setting would hide the window: it goes."""
    monkeypatch.setenv("QT_QPA_PLATFORM", value)
    app_main.ensure_windowed_platform()
    assert "QT_QPA_PLATFORM" not in os.environ


@pytest.mark.parametrize(
    "value", ["windows", "cocoa", "xcb", "wayland", "offscreen;xcb"]
)
def test_a_real_platform_is_left_alone(desktop, monkeypatch, value):
    """A real plugin is a legitimate choice (and a mixed list can still work)."""
    monkeypatch.setenv("QT_QPA_PLATFORM", value)
    app_main.ensure_windowed_platform()
    assert os.environ["QT_QPA_PLATFORM"] == value


def test_nothing_happens_without_the_variable(desktop, monkeypatch):
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    app_main.ensure_windowed_platform()
    assert "QT_QPA_PLATFORM" not in os.environ


def test_a_machine_without_a_screen_stays_headless(monkeypatch):
    """On a bare CI container offscreen is the only plugin that can work."""
    monkeypatch.setattr(app_main, "has_display", lambda: False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app_main.ensure_windowed_platform()
    assert os.environ["QT_QPA_PLATFORM"] == "offscreen"


def test_has_display_follows_the_platform(monkeypatch):
    monkeypatch.setattr(app_main.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert app_main.has_display() is False
    monkeypatch.setenv("DISPLAY", ":0")
    assert app_main.has_display() is True
    monkeypatch.delenv("DISPLAY")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert app_main.has_display() is True
    # Windows and macOS always have one.
    monkeypatch.setattr(app_main.sys, "platform", "win32")
    assert app_main.has_display() is True
    monkeypatch.setattr(app_main.sys, "platform", "darwin")
    assert app_main.has_display() is True


def test_main_clears_the_platform_before_creating_the_application(
    desktop, monkeypatch
):
    """The plugin is chosen by QApplication, so the guard has to run first."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    seen: dict = {}

    class FakeApplication:
        def __init__(self, argv):
            seen["platform"] = os.environ.get("QT_QPA_PLATFORM")

        def exec(self):
            return 0

    class FakeWindow:
        def show(self):
            seen["shown"] = True

    monkeypatch.setattr(app_main, "QApplication", FakeApplication)
    monkeypatch.setattr(app_main, "MainWindow", FakeWindow)
    monkeypatch.setattr(app_main, "install_app_icon", lambda app: None)

    assert app_main.main() == 0
    assert seen == {"platform": None, "shown": True}
