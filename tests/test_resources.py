"""The application icon: the files in ``res/icons`` and how they are installed."""
import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
import struct
import sys
import types

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.resources import (  # noqa: E402
    APP_ID,
    APP_NAME,
    APP_USER_MODEL_ID,
    ICON_SIZES,
    INSTALL_MARKER_KEY,
    LATEST_RELEASE_URL,
    LICENCE_FILE,
    LINUX_DESKTOP_ENTRY,
    MACOS_ICON,
    MASTER_ARTWORK,
    REPOSITORY_URL,
    WINDOWS_ICON,
    app_icon,
    icon_sizes,
    install_app_icon,
    licence_path,
    resource_dir,
    resource_path,
)

#: The Retina/standard types the macOS icon must declare.
ICNS_TYPES = {
    "icp4",
    "icp5",
    "icp6",
    "ic07",
    "ic08",
    "ic09",
    "ic10",
    "ic11",
    "ic12",
    "ic13",
    "ic14",
}

#: Files ``iconutil`` expects in an ``.iconset`` folder.
ICONSET_NAMES = {
    "icon_16x16.png",
    "icon_16x16@2x.png",
    "icon_32x32.png",
    "icon_32x32@2x.png",
    "icon_128x128.png",
    "icon_128x128@2x.png",
    "icon_256x256.png",
    "icon_256x256@2x.png",
    "icon_512x512.png",
    "icon_512x512@2x.png",
}


#: Sizes the Windows icon stores (``.ico``; 256 px is the maximum).
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _read_png_entries(data: bytes, entries: list[tuple[int, int]]) -> None:
    """Assert that every ``(offset, length)`` slice holds a PNG file."""
    for offset, length in entries:
        payload = data[offset : offset + length]
        assert payload.startswith(b"\x89PNG\r\n\x1a\n")


def _ico_entries(path) -> list[tuple[int, int, int, int]]:
    """``(width, height, bits, data offset)`` of each ``.ico`` directory entry."""
    data = path.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1), "not an icon directory"
    entries = []
    offsets = []
    for index in range(count):
        start = 6 + 16 * index
        width, height, _colours, _res, _planes, bits, length, offset = struct.unpack(
            "<BBBBHHII", data[start : start + 16]
        )
        assert data[offset : offset + length], "entry points outside the file"
        offsets.append((offset, length))
        entries.append((width or 256, height or 256, bits, offset))
    _read_png_entries(data, offsets)
    return entries


def _icns_chunks(path) -> dict[str, bytes]:
    """``OSType -> payload`` of every chunk in an ``.icns`` file."""
    data = path.read_bytes()
    assert data[:4] == b"icns"
    (total,) = struct.unpack(">I", data[4:8])
    assert total == len(data), "declared size and file size disagree"
    chunks: dict[str, bytes] = {}
    cursor = 8
    while cursor < len(data):
        ostype = data[cursor : cursor + 4].decode("ascii")
        (length,) = struct.unpack(">I", data[cursor + 4 : cursor + 8])
        assert length >= 8 and cursor + length <= len(data)
        chunks[ostype] = data[cursor + 8 : cursor + length]
        cursor += length
    return chunks


def _desktop_entry(path) -> dict[str, str]:
    """Key/value pairs of a ``.desktop`` file (comments and the group ignored)."""
    entry: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("["):
            continue
        key, _, value = line.partition("=")
        assert key not in entry, f"duplicate key {key}"
        entry[key] = value
    return entry


# -- the resource folder ----------------------------------------------------
def test_resource_dir_is_the_checkout_res_folder():
    folder = resource_dir()
    assert folder.is_absolute()
    assert (folder / MASTER_ARTWORK).is_file()
    assert (folder / "icons").is_dir()
    assert resource_path("icons", "png", "app-16.png").parent == folder / "icons/png"


def test_every_png_size_is_shipped_square_and_transparent():
    assert tuple(size.width() for size in icon_sizes()) == ICON_SIZES
    for size in ICON_SIZES:
        path = resource_path("icons", "png", f"app-{size}.png")
        image = QImage(str(path))
        assert not image.isNull(), path
        assert (image.width(), image.height()) == (size, size)
        assert image.hasAlphaChannel(), "a rounded icon needs transparency"
        # The master artwork has rounded corners: the extremes stay transparent.
        for x, y in ((0, 0), (size - 1, 0), (0, size - 1), (size - 1, size - 1)):
            assert image.pixelColor(x, y).alpha() == 0, f"corner ({x},{y}) of {size}"


def test_app_icon_offers_every_size_and_renders_the_artwork(qapp):
    icon = app_icon()
    assert not icon.isNull()
    assert {size.width() for size in icon.availableSizes()} == set(ICON_SIZES)
    pixmap = icon.pixmap(48, 48)
    assert not pixmap.isNull()
    center = pixmap.toImage().pixelColor(24, 24)
    assert center.alpha() == 255, "the middle of the icon must be painted"
    assert center.blue() > center.red(), "the artwork's navy background"


def test_app_icon_falls_back_to_the_master_artwork(monkeypatch, tmp_path, qapp):
    master_only = tmp_path / "res"
    master_only.mkdir()
    shutil.copyfile(resource_path(MASTER_ARTWORK), master_only / MASTER_ARTWORK)
    monkeypatch.setenv("MARINE_RES_DIR", str(master_only))
    assert resource_dir() == master_only.resolve()
    assert icon_sizes() == [], "the per-size PNGs are not there"
    icon = app_icon()
    assert not icon.isNull(), "the master artwork must still be used"
    assert {size.width() for size in icon.availableSizes()} == {512}


# -- the licence and the two links ------------------------------------------
def test_licence_path_finds_the_checkout_licence():
    path = licence_path()
    assert path is not None and path.is_file()
    assert path.name == LICENCE_FILE
    # The root of the repository, not res/: the licence belongs to the code.
    assert path == resource_dir().parent / LICENCE_FILE
    text = path.read_text(encoding="utf-8")
    assert text.strip().startswith("GNU GENERAL PUBLIC LICENSE")
    assert "Version 3" in text


def test_the_licence_override_names_the_file_outright(monkeypatch, tmp_path):
    chosen = tmp_path / "COPYING"
    chosen.write_text("GNU GENERAL PUBLIC LICENSE\nVersion 3\n", encoding="utf-8")
    monkeypatch.setenv("MARINE_LICENSE_FILE", str(chosen))
    assert licence_path() == chosen.resolve()


def test_a_missing_licence_is_reported_as_none(monkeypatch, tmp_path):
    # The dialog shows a message rather than an empty box when nothing is found.
    monkeypatch.setattr(
        "app.resources._licence_candidates", lambda: [tmp_path / LICENCE_FILE]
    )
    assert licence_path() is None


def test_the_two_help_links_point_at_the_project_and_its_releases():
    assert REPOSITORY_URL.startswith("https://github.com/")
    assert LATEST_RELEASE_URL == f"{REPOSITORY_URL}/releases/latest"


# -- the packaging files ----------------------------------------------------
def test_windows_icon_holds_one_png_entry_per_size():
    entries = _ico_entries(resource_path(WINDOWS_ICON))
    assert tuple(width for width, _h, _b, _o in entries) == ICO_SIZES
    assert all(width == height for width, height, _b, _o in entries)
    assert {bits for _w, _h, bits, _o in entries} == {32}


def test_macos_icon_declares_the_standard_and_retina_types():
    chunks = _icns_chunks(resource_path(MACOS_ICON))
    assert set(chunks) == ICNS_TYPES
    for ostype, payload in chunks.items():
        assert payload.startswith(b"\x89PNG\r\n\x1a\n"), ostype
        image = QImage.fromData(payload, "PNG")
        assert not image.isNull(), ostype
        assert image.width() == image.height(), ostype


def test_macos_iconset_is_complete_and_framed_on_apples_grid():
    folder = resource_path("icons", "macos", "app.iconset")
    assert {path.name for path in folder.glob("*.png")} == ICONSET_NAMES
    canvas = QImage(str(folder / "icon_512x512@2x.png"))
    assert (canvas.width(), canvas.height()) == (1024, 1024)
    assert canvas.pixelColor(0, 512).alpha() == 0, "macOS icons keep a margin"
    # The artwork starts ~100 px in, i.e. the 824/1024 grid of the Apple HIG.
    painted = next(
        x for x in range(canvas.width()) if canvas.pixelColor(x, 512).alpha() > 0
    )
    assert 80 <= painted <= 120, painted


def test_linux_desktop_entry_is_installable():
    entry = _desktop_entry(resource_path(LINUX_DESKTOP_ENTRY))
    assert entry["Type"] == "Application"
    assert entry["Name"] == APP_NAME
    assert entry["Terminal"] == "false"
    assert entry["Exec"].split()[0] == APP_ID, "the launcher must share the name"
    assert entry["Icon"] == APP_ID, "the hicolor theme is looked up by this name"
    assert entry["StartupWMClass"] == APP_ID, "must match what Qt reports"
    assert entry["Categories"].split(";")[0], "a main category is required"


# -- installation -----------------------------------------------------------
def test_install_app_icon_sets_the_application_identity(qapp):
    icon = install_app_icon(qapp)
    assert not icon.isNull()
    assert qapp.applicationName() == APP_NAME
    assert qapp.applicationDisplayName() == APP_NAME
    assert not qapp.windowIcon().isNull()
    assert qapp.desktopFileName() == APP_ID


def test_main_window_carries_the_icon(qapp):
    from app.views.main_window import MainWindow

    window = MainWindow()
    try:
        assert not window.windowIcon().isNull()
        assert window.windowIcon().availableSizes()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


# -- the Windows AppUserModelID: paired only for an installed build -----------
def test_app_user_model_id_and_marker_are_well_formed():
    assert APP_USER_MODEL_ID
    assert " " not in APP_USER_MODEL_ID, "an AppUserModelID carries no spaces"
    assert INSTALL_MARKER_KEY.startswith("Software\\")


def test_installed_with_shortcut_reads_the_installer_marker(monkeypatch):
    from app import resources

    class _Key:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    fake = types.SimpleNamespace(
        HKEY_CURRENT_USER=object(),
        OpenKey=lambda _root, _path: _Key(),
        QueryValueEx=lambda _key, _name: (APP_USER_MODEL_ID, 1),
    )
    monkeypatch.setitem(sys.modules, "winreg", fake)
    assert resources._installed_with_shortcut() is True


def test_installed_with_shortcut_is_false_without_the_marker(monkeypatch):
    from app import resources

    def _missing(_root, _path):
        raise FileNotFoundError

    fake = types.SimpleNamespace(HKEY_CURRENT_USER=object(), OpenKey=_missing)
    monkeypatch.setitem(sys.modules, "winreg", fake)
    assert resources._installed_with_shortcut() is False


def test_app_user_model_id_covers_source_installed_and_portable(monkeypatch):
    # Source runs must set the id (python.exe would otherwise own the task-bar
    # icon), installed builds pair it with their shortcut, and a portable build
    # relies on the executable's own embedded icon.
    from app import resources

    calls: list[str] = []
    # ``import ctypes`` inside the function reads sys.modules, and the module's
    # own ``sys`` reference is swapped so the platform check passes off Windows.
    monkeypatch.setitem(
        sys.modules,
        "ctypes",
        types.SimpleNamespace(
            windll=types.SimpleNamespace(
                shell32=types.SimpleNamespace(
                    SetCurrentProcessExplicitAppUserModelID=calls.append
                )
            )
        ),
    )

    def run(platform: str, frozen: bool, installed: bool) -> list[str]:
        calls.clear()
        monkeypatch.setattr(
            resources, "sys", types.SimpleNamespace(platform=platform, frozen=frozen)
        )
        monkeypatch.setattr(resources, "_installed_with_shortcut", lambda: installed)
        resources._set_windows_app_user_model_id()
        return list(calls)

    # A source run (python.exe host) sets the id, so the task bar shows ours.
    assert run("win32", False, False) == [APP_USER_MODEL_ID]
    # An installed build pairs the id with the installer's shortcut.
    assert run("win32", True, True) == [APP_USER_MODEL_ID]
    # A portable build keeps the executable's own icon (no explicit id).
    assert run("win32", True, False) == []
    # Nothing happens off Windows.
    assert run("linux", False, False) == []


def test_windows_installer_pairs_the_app_user_model_id():
    iss = resource_dir().parent / "packaging" / "windows" / "marine_operability.iss"
    assert iss.is_file(), iss
    text = iss.read_text(encoding="utf-8")
    # Both launching shortcuts carry the id; the runtime reads the same marker.
    assert text.count('AppUserModelID: "{#AppUserModelId}"') == 2
    assert f'#define AppUserModelId "{APP_USER_MODEL_ID}"' in text
    assert "[Registry]" in text
    assert 'ValueName: "AppUserModelID"' in text

