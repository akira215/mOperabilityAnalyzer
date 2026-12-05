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


def _core_available() -> bool:
    """Whether the C++ core was built (the selftest reports a missing one as a failure)."""
    from app.bridge.markov_core import MarkovCoreError, locate_library

    try:
        locate_library()
        return True
    except MarkovCoreError:
        return False


needs_core = pytest.mark.skipif(
    not _core_available(), reason="Markov core library not built"
)


class _Unreachable:
    """Stands in for ``QApplication`` when a console answer must not build one."""

    def __init__(self, message: str) -> None:
        self.message = message

    def __call__(self, *args, **kwargs):  # pragma: no cover - only on failure
        raise AssertionError(self.message)


def test_version_is_printed_without_building_a_window(monkeypatch, capsys):
    """A packaged build has no interpreter to ask: ``--version`` has to answer."""
    from app import __version__

    monkeypatch.setattr(app_main.sys, "argv", ["MarineOperability", "--version"])
    monkeypatch.setattr(
        app_main, "QApplication", _Unreachable("--version must not need Qt")
    )
    assert app_main.main() == 0
    assert capsys.readouterr().out.strip() == __version__


def test_the_console_is_only_borrowed_by_a_frozen_build(monkeypatch):
    """Running from source must never touch the streams of ``python gui/main.py``."""
    monkeypatch.delattr(app_main.sys, "frozen", raising=False)
    streams = (app_main.sys.stdout, app_main.sys.stderr)
    app_main._attach_console()
    assert (app_main.sys.stdout, app_main.sys.stderr) == streams


@needs_core
def test_the_selftest_reports_the_artwork_and_the_core(capsys):
    """``--selftest`` is what verifies a release artifact on another machine."""
    assert app_main.selftest() == 0
    printed = capsys.readouterr().out
    assert "Marine Operability Analysis" in printed
    assert "resources" in printed and "core" in printed and "model" in printed
    assert "FAILED" not in printed


def test_the_selftest_fails_without_the_core_library(monkeypatch, capsys):
    """A bundle that lost its core is not shippable, so the exit code says so."""
    from app.bridge import markov_core

    def _missing(*args, **kwargs):
        raise markov_core.MarkovCoreError("Markov core library not found")

    monkeypatch.setattr(markov_core, "MarkovCore", _missing)
    assert app_main.selftest() == 1
    assert "FAILED" in capsys.readouterr().out


def test_the_selftest_fails_without_the_resources(monkeypatch, capsys, tmp_path):
    """No artwork and no icons means the ``res`` folder never made it in."""
    from app import resources
    from app.bridge import markov_core

    monkeypatch.setattr(resources, "resource_dir", lambda: tmp_path)
    monkeypatch.setattr(
        markov_core, "MarkovCore", _Unreachable("the core is not reached without res")
    )
    assert app_main.selftest() == 1
    assert "artwork" in capsys.readouterr().out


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
