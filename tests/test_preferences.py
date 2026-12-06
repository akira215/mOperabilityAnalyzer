"""The per-user state document: where it lives, what it holds, how it fails."""
import json
import sys
from pathlib import Path

import pytest

from app.preferences import (
    FOLDER_KEYS,
    PREFERENCES_FILE,
    PREFERENCES_VERSION,
    Preferences,
    WindowState,
    config_dir,
    load_preferences,
    preferences_path,
    save_preferences,
    usable_directory,
)


def _for_platform(monkeypatch, platform: str, home: Path) -> None:
    """Make the module believe it runs on ``platform`` with ``home`` as the profile."""
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.delenv("MARINE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)


# -- where the document lives -----------------------------------------------


def test_windows_uses_the_roaming_profile_of_the_user(monkeypatch, tmp_path):
    _for_platform(monkeypatch, "win32", tmp_path / "home")
    roaming = tmp_path / "roaming"
    monkeypatch.setenv("APPDATA", str(roaming))

    assert config_dir() == roaming / "marine-operability"
    assert preferences_path() == roaming / "marine-operability" / PREFERENCES_FILE


def test_windows_falls_back_to_the_home_folder_without_appdata(monkeypatch, tmp_path):
    home = tmp_path / "home"
    _for_platform(monkeypatch, "win32", home)

    assert config_dir() == home / "AppData" / "Roaming" / "marine-operability"


def test_macos_uses_the_users_own_library(monkeypatch, tmp_path):
    home = tmp_path / "home"
    _for_platform(monkeypatch, "darwin", home)

    assert config_dir() == (
        home / "Library" / "Application Support" / "marine-operability"
    )


def test_linux_honours_xdg_config_home(monkeypatch, tmp_path):
    _for_platform(monkeypatch, "linux", tmp_path / "home")
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))

    assert config_dir() == xdg / "marine-operability"


def test_linux_falls_back_to_dot_config(monkeypatch, tmp_path):
    home = tmp_path / "home"
    _for_platform(monkeypatch, "linux", home)

    assert config_dir() == home / ".config" / "marine-operability"


def test_the_environment_names_the_folder_outright(monkeypatch, tmp_path):
    """``MARINE_CONFIG_DIR`` wins on every platform (this is what the tests use)."""
    chosen = tmp_path / "profiles" / "someone"
    monkeypatch.setenv("MARINE_CONFIG_DIR", str(chosen))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))

    assert config_dir() == chosen
    assert preferences_path() == chosen / PREFERENCES_FILE


@pytest.mark.parametrize(
    "platform, forbidden",
    [
        ("win32", ("Program Files", "Windows\\System32")),
        ("darwin", ("/Applications", "/System")),
        ("linux", ("/usr", "/etc", "/opt", "/var")),
    ],
)
def test_the_document_sits_in_a_folder_the_user_can_write(
    monkeypatch, tmp_path, platform, forbidden
):
    """No administrator, no system folder: only the user's own profile.

    The one machine-wide place a window might be tempted to use is the folder the
    application is installed in - which needs elevation on all three platforms.
    """
    from app.resources import resource_dir

    home = tmp_path / "home"
    _for_platform(monkeypatch, platform, home)
    document = preferences_path()

    assert home in document.parents
    assert resource_dir() not in document.parents
    for part in forbidden:
        assert part not in str(document)


# -- what the document holds -------------------------------------------------


def _sample() -> Preferences:
    preferences = Preferences()
    preferences.window = WindowState(
        x=120, y=80, width=1000, height=700, maximized=True
    )
    preferences.heatmap_palette = "viridis"
    preferences.set_folder("metocean", r"D:\hindcast")
    preferences.set_folder("export", "/home/someone/out")
    return preferences


def test_saving_and_loading_round_trips(tmp_path):
    target = tmp_path / "preferences.json"
    assert save_preferences(_sample(), target) is True

    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["version"] == PREFERENCES_VERSION
    assert document["heatmap_palette"] == "viridis"
    assert document["folders"] == {
        "export": "/home/someone/out",
        "metocean": r"D:\hindcast",
    }

    loaded = load_preferences(target)
    assert loaded.window == _sample().window
    assert loaded.window.maximized is True
    assert loaded.heatmap_palette == "viridis"
    assert loaded.folders == _sample().folders
    assert loaded.version == PREFERENCES_VERSION


def test_a_window_state_reports_a_usable_rectangle():
    assert WindowState().rect() is None  # nothing remembered
    assert WindowState(width=900, height=600).rect() == (0, 0, 900, 600)
    # A monitor to the left of the primary one is a position, not a missing one.
    assert WindowState(x=-1200, y=40, width=800, height=500).rect() == (
        -1200,
        40,
        800,
        500,
    )


def test_a_first_run_starts_from_the_defaults(tmp_path):
    loaded = load_preferences(tmp_path / "nothing-here" / "preferences.json")

    assert loaded.window.rect() is None
    assert loaded.heatmap_palette == ""
    assert loaded.folders == {}
    assert loaded.version == 0


def test_a_corrupt_document_is_not_a_failure(tmp_path):
    target = tmp_path / "preferences.json"
    target.write_text("this is not json", encoding="utf-8")

    assert load_preferences(target).window.rect() is None


def test_a_document_of_the_wrong_shape_keeps_what_fits(tmp_path):
    target = tmp_path / "preferences.json"
    target.write_text(
        json.dumps(
            {
                "version": "one",
                "window": {
                    "x": "left",
                    "width": "wide",
                    "height": 600.0,
                    "maximized": 1,
                },
                "heatmap_palette": 17,
                "folders": ["metocean"],
                "something_else": True,
            }
        ),
        encoding="utf-8",
    )

    loaded = load_preferences(target)
    assert loaded.window.width == 0  # "wide" is not a width
    assert loaded.window.height == 600  # a whole float is
    assert loaded.window.maximized is True
    assert loaded.window.x is None
    assert loaded.heatmap_palette == ""
    assert loaded.folders == {}


def test_a_document_that_is_a_list_is_ignored(tmp_path):
    target = tmp_path / "preferences.json"
    target.write_text("[1, 2, 3]", encoding="utf-8")

    assert load_preferences(target).folders == {}


def test_a_newer_document_is_read_as_far_as_it_goes(tmp_path):
    target = tmp_path / "preferences.json"
    target.write_text(
        json.dumps(
            {
                "version": PREFERENCES_VERSION + 1,
                "window": {"x": 10, "y": 20, "width": 800, "height": 600},
                "heatmap_palette": "viridis",
                "tab_colour": "unheard of",
            }
        ),
        encoding="utf-8",
    )

    loaded = load_preferences(target)
    assert loaded.window.rect() == (10, 20, 800, 600)
    assert loaded.heatmap_palette == "viridis"


def test_only_known_folders_are_written():
    preferences = Preferences()
    preferences.folders["nonsense"] = "/tmp/x"
    preferences.set_folder("metocean", "/tmp/data")

    assert preferences.to_dict()["folders"] == {"metocean": "/tmp/data"}
    assert set(FOLDER_KEYS) == {"metocean", "project", "sequence", "export"}


def test_a_folder_is_remembered_per_kind():
    preferences = Preferences()

    assert preferences.folder("metocean") is None
    assert preferences.set_folder("metocean", Path("/data/hindcast")) is True
    assert preferences.set_folder("metocean", Path("/data/hindcast")) is False
    assert preferences.set_folder("project", Path("/data/hindcast")) is True
    assert preferences.folder("metocean") == Path("/data/hindcast")
    assert preferences.folder("export") is None

    # Forgetting a folder is a change too - once.
    assert preferences.set_folder("metocean", "") is True
    assert preferences.set_folder("metocean", "") is False
    assert preferences.folder("metocean") is None


# -- writing the document ----------------------------------------------------


def test_saving_creates_the_folder_and_leaves_no_scratch_file(tmp_path):
    target = tmp_path / "profile" / "nested" / "preferences.json"

    assert save_preferences(Preferences(), target) is True
    assert target.is_file()
    assert list(target.parent.iterdir()) == [target]  # no *.tmp left behind
    assert (
        json.loads(target.read_text(encoding="utf-8"))["version"]
        == PREFERENCES_VERSION
    )


def test_a_profile_that_cannot_be_written_is_reported_not_raised(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("", encoding="utf-8")

    assert save_preferences(Preferences(), blocker / "preferences.json") is False


# -- handing a folder to a file dialog --------------------------------------


def test_a_missing_folder_is_not_offered_to_a_dialog(tmp_path):
    assert usable_directory(None) == ""
    assert usable_directory("") == ""
    assert usable_directory(tmp_path / "gone") == ""  # unplugged drive, renamed tree
    assert usable_directory(tmp_path / "file.txt") == ""

    folder = tmp_path / "data"
    folder.mkdir()
    assert usable_directory(folder) == str(folder)
    assert usable_directory(str(folder)) == str(folder)

