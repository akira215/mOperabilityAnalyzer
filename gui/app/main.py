"""Application entry point."""
from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QApplication

from .resources import install_app_icon
from .views.main_window import MainWindow

#: Qt platform plugins that paint into a hidden screen instead of a window. They are
#: what ``tests/`` and ``tools/build_icons.py`` select, and the reason Qt complains
#: about a missing ``lib/fonts`` directory ("Qt no longer ships fonts") and about
#: ``propagateSizeHints()`` not being supported: they carry no system fonts at all.
HEADLESS_PLATFORMS = frozenset({"offscreen", "minimal", "minimalegl", "linuxfb", "vnc"})


def has_display() -> bool:
    """Whether this session can show a window.

    Windows and macOS always can; on Linux the X11 / Wayland variables tell whether
    the process is attached to a screen at all (a bare CI container is not).
    """
    if sys.platform in ("win32", "cygwin", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _names_only_headless_plugins(value: str) -> bool:
    """Whether every plugin named in ``QT_QPA_PLATFORM`` draws nothing.

    The variable accepts a ``;``-separated fallback list, each entry optionally
    carrying ``:option`` values, so ``"minimal:size=800x600;offscreen"`` is headless
    while ``"offscreen;xcb"`` is not.
    """
    names = [part.partition(":")[0].strip().lower() for part in value.split(";")]
    names = [name for name in names if name]
    return bool(names) and all(name in HEADLESS_PLATFORMS for name in names)


def ensure_windowed_platform() -> None:
    """Ignore a headless ``QT_QPA_PLATFORM`` left over in the environment.

    The variable is meant for automated runs (``tests/`` and ``tools/build_icons.py``
    set it to ``offscreen``). A value left in a shell - typically after running the
    test suite in that terminal - makes ``python gui/main.py`` open an invisible
    window drawn without fonts, plus Qt's "Cannot find font directory" and "This
    plugin does not support propagateSizeHints()" warnings. When a desktop is
    available the launcher therefore drops it and lets Qt pick the real plugin
    (``windows``, ``cocoa``, ``wayland``, ``xcb``, ...).
    """
    value = os.environ.get("QT_QPA_PLATFORM")
    if not value or not has_display() or not _names_only_headless_plugins(value):
        return
    del os.environ["QT_QPA_PLATFORM"]


def main() -> int:
    # Before the application object: the platform plugin is chosen once, when
    # QApplication is built.
    ensure_windowed_platform()
    app = QApplication(sys.argv)
    # Name, window / task bar / Dock icon and platform identity, before the
    # windows exist (Qt applies the application icon to newly created windows).
    install_app_icon(app)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

