"""Per-user state the window keeps between sessions: size, folders, palette.

Everything the application remembers after it is closed lives in one small JSON
document inside the user's own configuration folder - never beside the executable
and never in a machine-wide place, so the application needs no administrator
rights to run:

```
%APPDATA%\\marine-operability\\preferences.json        Windows (roaming profile)
~/Library/Application Support/marine-operability/...   macOS
$XDG_CONFIG_HOME/marine-operability/...                Linux (else ~/.config)
```

:data:`CONFIG_DIR_ENV` (``MARINE_CONFIG_DIR``) names the folder outright, which is
how the tests keep a developer's own preferences out of a run.

The document is deliberately forgiving: :func:`load_preferences` answers with the
defaults for a missing, unreadable, corrupt or newer file, and
:func:`save_preferences` *reports* failure instead of raising, because a locked-down
profile must never stop the user from working. Nothing here imports Qt, so the file
layout is testable without an application object - the same reason
:mod:`app.resources` is Qt-free.
"""
from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .resources import APP_ID

#: Layout version of ``preferences.json`` - bumped when a key changes meaning.
PREFERENCES_VERSION = 1

#: File name inside the per-user configuration folder.
PREFERENCES_FILE = "preferences.json"

#: Environment variable naming the configuration folder outright.
CONFIG_DIR_ENV = "MARINE_CONFIG_DIR"

#: The kinds of file a folder is remembered for, one per family of dialogs.
FOLDER_KEYS = ("metocean", "project", "sequence", "export")

#: Size of the window when nothing usable is remembered (pixels).
DEFAULT_WINDOW_SIZE = (1100, 720)


def _whole(value) -> int | None:
    """``value`` as an int when it is a real, finite number, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return int(value)


def _text(value) -> str:
    """``value`` as stripped text when it is a string, else ``""``."""
    return value.strip() if isinstance(value, str) else ""


@dataclass
class WindowState:
    """Place, size and maximised flag of the main window."""

    #: Left edge / top edge in screen coordinates (``None`` when unknown).
    x: int | None = None
    y: int | None = None
    width: int = 0
    height: int = 0
    maximized: bool = False

    def rect(self) -> tuple[int, int, int, int] | None:
        """``(x, y, width, height)``, or ``None`` when there is no usable size."""
        if self.width <= 0 or self.height <= 0:
            return None
        return (self.x or 0, self.y or 0, self.width, self.height)

    def to_dict(self) -> dict:
        """The ``window`` block of the document."""
        data: dict[str, object] = {
            "width": int(self.width),
            "height": int(self.height),
            "maximized": bool(self.maximized),
        }
        if self.x is not None:
            data["x"] = int(self.x)
        if self.y is not None:
            data["y"] = int(self.y)
        return data

    @classmethod
    def from_dict(cls, data) -> "WindowState":
        """Read a ``window`` block, dropping anything that does not fit."""
        if not isinstance(data, dict):
            return cls()
        return cls(
            x=_whole(data.get("x")),
            y=_whole(data.get("y")),
            width=_whole(data.get("width")) or 0,
            height=_whole(data.get("height")) or 0,
            maximized=bool(data.get("maximized", False)),
        )

@dataclass
class Preferences:
    """Everything the window remembers between two runs."""

    #: Size and place of the main window.
    window: WindowState = field(default_factory=WindowState)

    #: Key of the heat map palette (empty when the default should be used).
    heatmap_palette: str = ""

    #: Folder of the last file dialog, per :data:`FOLDER_KEYS`.
    folders: dict[str, str] = field(default_factory=dict)

    #: Version of the document this was read from (``0`` when there was none).
    version: int = 0

    def folder(self, kind: str) -> Path | None:
        """Remembered folder for ``kind``, or ``None`` when it was never set."""
        value = self.folders.get(kind, "")
        return Path(value) if value else None

    def set_folder(self, kind: str, folder) -> bool:
        """Remember ``folder`` for ``kind``.

        Returns ``True`` when the document actually changed, so a caller that
        only wants to write on a real change can ask first.
        """
        text = str(folder) if folder else ""
        if not text:
            return self.folders.pop(kind, None) is not None
        if self.folders.get(kind) == text:
            return False
        self.folders[kind] = text
        return True

    def to_dict(self) -> dict:
        """The document as it is written to disk."""
        return {
            "version": PREFERENCES_VERSION,
            "window": self.window.to_dict(),
            "heatmap_palette": _text(self.heatmap_palette),
            "folders": {
                kind: text
                for kind, text in sorted(self.folders.items())
                if kind in FOLDER_KEYS and _text(text)
            },
        }

    @classmethod
    def from_dict(cls, data) -> "Preferences":
        """Read a whole document, keeping every part that can be understood."""
        if not isinstance(data, dict):
            return cls()
        raw_folders = data.get("folders")
        folders = (
            {
                key: text
                for key, value in raw_folders.items()
                if key in FOLDER_KEYS and (text := _text(value))
            }
            if isinstance(raw_folders, dict)
            else {}
        )
        return cls(
            window=WindowState.from_dict(data.get("window")),
            heatmap_palette=_text(data.get("heatmap_palette")),
            folders=folders,
            version=_whole(data.get("version")) or 0,
        )


def config_dir() -> Path:
    """Folder holding the per-user preferences (created on the first save).

    One folder per user, in the place the platform itself reserves for it: the
    roaming application data of the current account on Windows, the user's
    library on macOS, ``$XDG_CONFIG_HOME`` (``~/.config``) elsewhere. Writing
    there needs no elevation on any of the three, which is the point: an
    installation under ``Program Files`` or ``/usr`` is read-only for the user
    running it.
    """
    override = os.environ.get(CONFIG_DIR_ENV)
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "win32":
        roaming = os.environ.get("APPDATA")
        base = Path(roaming) if roaming else home / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else home / ".config"
    return base / APP_ID


def preferences_path() -> Path:
    """File the remembered state is read from and written to."""
    return config_dir() / PREFERENCES_FILE


def usable_directory(folder) -> str:
    """``folder`` as text when it is still a directory, else ``""``.

    A dialog handed a folder that has since gone away (an unplugged drive, a
    renamed project tree) opens somewhere useless, so the caller asks this first
    and lets Qt fall back to its own idea of a sensible place.
    """
    if not folder:
        return ""
    try:
        return str(folder) if Path(folder).is_dir() else ""
    except OSError:  # pragma: no cover - unreadable mount
        return ""


def load_preferences(path: Path | None = None) -> Preferences:
    """The remembered state, or the defaults when there is nothing usable.

    Never raises: a first run has no file, a hand-edited one may not be JSON, and
    one written by a newer version may hold keys this build does not know. All
    three mean "start from the defaults" rather than a failure at start-up.
    """
    target = Path(path) if path is not None else preferences_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return Preferences()
    return Preferences.from_dict(data)


def save_preferences(preferences: Preferences, path: Path | None = None) -> bool:
    """Write ``preferences``; ``False`` when the profile could not be written.

    The document is written beside the target and then moved over it, so an
    interrupted save cannot leave half a file behind. A read-only or full profile
    is reported, not raised: the window keeps working with the state it holds in
    memory, exactly as it did before this module existed.
    """
    target = Path(path) if path is not None else preferences_path()
    text = json.dumps(preferences.to_dict(), indent=2) + "\n"
    scratch = target.with_name(target.name + ".tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        scratch.write_text(text, encoding="utf-8")
        scratch.replace(target)
    except OSError:
        try:
            scratch.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - nothing left to clean up
            pass
        return False
    return True
