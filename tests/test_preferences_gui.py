"""What the window remembers between two runs, seen through the window itself."""
import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from app.preferences import (
    PREFERENCES_FILE,
    load_preferences,
    preferences_path,
)
from app.views.heat import DEFAULT_PALETTE, find_palette
from app.views.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _write(document: dict) -> Path:
    """Put ``document`` where the window will look for it."""
    target = preferences_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document), encoding="utf-8")
    return target


def _window_document(**window) -> dict:
    return {"version": 1, "window": window}


# -- geometry ----------------------------------------------------------------


def test_a_first_run_keeps_the_default_window(qapp):
    """Nothing remembered: the window is the size it always was, and unsaved."""
    window = MainWindow()

    assert window.geometry().getRect() == (0, 0, 1100, 720)
    assert window.heatmap_palette is DEFAULT_PALETTE
    assert not preferences_path().exists()  # a start-up writes nothing


def test_the_window_comes_back_where_it_was_closed(qapp):
    window = MainWindow()
    window.setGeometry(40, 60, 900, 600)
    window.close()

    assert load_preferences().window.rect() == (40, 60, 900, 600)

    again = MainWindow()
    assert again.geometry().getRect() == (40, 60, 900, 600)
    again.close()


def test_a_place_with_no_screen_is_not_restored(qapp):
    """A monitor that is gone must not take the window with it."""
    _write(_window_document(x=9000, y=7000, width=900, height=600))
    window = MainWindow()

    area = QGuiApplication.primaryScreen().availableGeometry()
    rect = window.geometry().getRect()
    assert area.contains(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
    assert rect[2:] == (min(900, area.width()), min(600, area.height()))
    window.close()


def test_a_maximised_window_comes_back_maximised(qapp):
    _write(_window_document(x=40, y=60, width=900, height=600, maximized=True))
    window = MainWindow()

    assert not window.isMaximized()  # a hidden window has nothing to maximise
    window.show()
    qapp.processEvents()
    assert window.isMaximized()

    window.close()
    # The frame to come back down to is kept, not the maximised rectangle.
    saved = load_preferences().window
    assert saved.maximized is True
    assert saved.rect() == (40, 60, 900, 600)


def test_a_window_that_is_not_maximised_clears_the_flag(qapp):
    _write(_window_document(x=40, y=60, width=900, height=600, maximized=True))
    window = MainWindow()
    window.show()
    qapp.processEvents()
    window.showNormal()
    window.close()

    assert load_preferences().window.maximized is False


def test_a_document_that_only_remembers_maximised_still_maximises(qapp):
    """A file that says "maximised" but carries no rectangle is still honoured."""
    _write({"version": 1, "window": {"maximized": True}})
    window = MainWindow()
    window.show()
    qapp.processEvents()

    assert window.isMaximized()
    window.close()


# -- the heat map palette ----------------------------------------------------


def test_the_heatmap_palette_survives_a_restart(qapp, monkeypatch):
    opened = []

    class _StubDialog:
        answer = QDialog.DialogCode.Accepted

        def __init__(self, parent=None, palette=None):
            opened.append(palette)

        def exec(self):
            return self.answer

        def selected_palette(self):
            return find_palette("viridis")

        def deleteLater(self):
            pass

    monkeypatch.setattr("app.views.main_window.HeatmapColorsDialog", _StubDialog)

    window = MainWindow()
    assert window.show_heatmap_settings() is True
    window.close()
    assert load_preferences().heatmap_palette == "viridis"

    again = MainWindow()
    viridis = find_palette("viridis")
    assert again.heatmap_palette is viridis
    assert again.exceedance_view.heatmap_palette is viridis
    assert again.hstp_view.heatmap_palette is viridis
    # ... and the dialog opens on what the window is drawing with.
    again.show_heatmap_settings()
    assert opened[-1] is viridis
    again.close()


def test_a_palette_this_build_does_not_know_falls_back_to_the_default(qapp):
    _write({"version": 1, "heatmap_palette": "no-such-palette"})
    window = MainWindow()

    assert window.heatmap_palette is DEFAULT_PALETTE
    window.close()


# -- the folder each file dialog opens in ------------------------------------


def test_the_views_are_seeded_with_the_remembered_folders(qapp, tmp_path):
    export = tmp_path / "exports"
    export.mkdir()
    _write(
        {
            "version": 1,
            "folders": {
                "metocean": str(tmp_path),
                "sequence": "",
                "export": str(export),
            },
        }
    )
    window = MainWindow()

    assert window.import_view._folder == tmp_path
    assert window.activity_view._folder is None  # an empty entry remembers nothing
    assert window.downtime_view._default_export_path() == export / "downtime_total.csv"
    window.close()


def test_a_folder_that_has_gone_away_is_not_handed_to_a_view(qapp, tmp_path):
    _write({"version": 1, "folders": {"metocean": str(tmp_path / "unplugged")}})
    window = MainWindow()

    assert window.import_view._folder is None
    window.close()


def test_a_dialog_that_ends_in_a_file_moves_the_remembered_folder(qapp, tmp_path):
    window = MainWindow()
    data = tmp_path / "hindcast"
    data.mkdir()

    window.import_view.folderUsed.emit(data)
    assert load_preferences().folder("metocean") == data

    window.close()
    again = MainWindow()
    assert again.import_view._folder == data
    again.close()


def test_the_project_dialog_opens_in_the_remembered_folder(qapp, tmp_path, monkeypatch):
    projects = tmp_path / "projects"
    projects.mkdir()
    _write({"version": 1, "folders": {"project": str(projects)}})
    window = MainWindow()
    asked = []

    def _ask(parent, caption, start, filters):
        asked.append((caption, start))
        return "", ""  # cancelled

    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(_ask)
    )
    assert window.open_project() is False
    assert asked == [("Open project", str(projects))]
    window.close()


def test_the_save_dialog_suggests_a_name_inside_the_remembered_folder(
    qapp, tmp_path, monkeypatch
):
    projects = tmp_path / "projects"
    projects.mkdir()
    _write({"version": 1, "folders": {"project": str(projects)}})
    window = MainWindow()
    asked = []

    def _ask(parent, caption, start, filters):
        asked.append(start)
        return "", ""  # cancelled

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(_ask))
    assert window.save_project_as() is False
    assert asked == [str(projects / "project.mopr")]
    window.close()


def test_writing_a_project_remembers_its_folder(qapp, tmp_path):
    window = MainWindow()
    folder = tmp_path / "somewhere"
    folder.mkdir()

    assert window.write_project(folder / "session.mopr") is True
    assert load_preferences().folder("project") == folder
    assert window._start_path("project", "project.mopr") == str(
        folder / "project.mopr"
    )
    window.close()


def test_a_read_only_profile_does_not_stop_the_window_from_closing(
    qapp, tmp_path, monkeypatch
):
    """A profile that cannot be written is a lost memory, not a failed exit."""
    blocker = tmp_path / "blocker"
    blocker.write_text("", encoding="utf-8")  # a file where the folder should be
    monkeypatch.setenv("MARINE_CONFIG_DIR", str(blocker))

    window = MainWindow()
    assert window._save_preferences() is False
    window.close()  # no exception
    assert not (blocker / PREFERENCES_FILE).exists()

