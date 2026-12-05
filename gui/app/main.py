"""Application entry point."""
from __future__ import annotations

import os
import sys

#: The window is optional: ``--version`` and ``--selftest`` are how a packaged
#: artifact is checked, and they have to answer on a bare container that carries
#: none of the shared libraries Qt needs (``libGL.so.1``, ``libxkbcommon``, ...).
#: The import failure therefore only disables the window, not the console answers.
try:  # pragma: no cover - which branch is taken depends on the runtime machine
    from PySide6.QtWidgets import QApplication

    from .resources import install_app_icon
    from .views.main_window import MainWindow
except ImportError as _exc:  # noqa: F841 - reported when a window is asked for
    _QT_FAILURE: str | None = str(_exc)
    QApplication = None  # type: ignore[assignment]
    install_app_icon = None  # type: ignore[assignment]
    MainWindow = None  # type: ignore[assignment]
else:
    _QT_FAILURE = None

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


def _attach_console() -> None:
    """Give a *packaged* Windows build a console to print to.

    A windowed executable (``console=False``) is linked without a console, so
    Windows hands it no standard handles and ``sys.stdout`` is ``None`` - every
    ``print()`` of ``--version`` / ``--selftest`` would go nowhere when the
    executable is started from a terminal. Attaching to the console of the
    process that started it (``ATTACH_PARENT_PROCESS``) makes the answers appear
    in that window. Started from Explorer there is no parent console, and the
    call simply fails - the console options are what a script uses anyway.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
            return
        for name in ("stdout", "stderr"):
            if getattr(sys, name) is None:
                setattr(
                    sys, name, open("CONOUT$", "w", buffering=1, errors="replace")
                )
    except Exception:  # pragma: no cover - a console is a nicety, not a requirement
        pass


def selftest() -> int:
    """Answer the questions a *packaged* build has to answer without a screen.

    ``--selftest`` runs this instead of the window: it reports the version, the
    folder the artwork was found in and the C++ core the application would use,
    so a release artifact can be checked on a machine the build never saw (the
    release workflow runs it on every platform). Nothing here needs Qt, a
    display or a data file, and the exit code is non-zero when the build is not
    usable - a missing ``res`` folder or a missing ``markov`` library.
    """
    from . import __version__
    from .bridge.markov_core import MarkovCore, MarkovCoreError
    from .resources import APP_NAME, ICON_SIZES, resource_dir

    print(f"{APP_NAME} {__version__}")
    print(f"  python     {sys.version.split()[0]}")
    print(f"  frozen     {'yes' if getattr(sys, 'frozen', False) else 'no'}")

    folder = resource_dir()
    icons = [folder / "icons" / "png" / f"app-{size}.png" for size in ICON_SIZES]
    present = sum(1 for path in icons if path.is_file())
    artwork = (folder / "marine_operability.png").is_file()
    print(f"  resources  {folder}")
    print(f"  artwork    {'yes' if artwork else 'no'}, {present}/{len(ICON_SIZES)} icon(s)")
    if not artwork and not present:
        print("  FAILED     the res folder was not bundled with the application")
        return 1

    try:
        core = MarkovCore()
    except MarkovCoreError as exc:
        print(f"  core       FAILED: {exc}")
        return 1
    print(f"  core       {core.library_path}")
    print(f"  model      {core.version}")
    return 0


def main() -> int:
    # Console answers first: a packaged build has no interpreter to inspect,
    # so `--version` / `--selftest` are how the release is verified.
    if "--version" in sys.argv[1:] or "--selftest" in sys.argv[1:]:
        _attach_console()
    if "--version" in sys.argv[1:]:
        from . import __version__

        print(__version__)
        return 0
    if "--selftest" in sys.argv[1:]:
        return selftest()
    if QApplication is None:
        print(f"the window cannot be opened: {_QT_FAILURE}", file=sys.stderr)
        return 1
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

