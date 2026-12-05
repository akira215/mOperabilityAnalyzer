"""Main application window: Import / Exceedance / Hs-Tp / Activities / Downtime tabs.

The window is also the one place a *project* is put together and taken apart
(roadmap §5): :meth:`MainWindow.project` gathers the record, the plan and the run
the tabs hold into a :class:`~app.models.project.Project`,
:meth:`MainWindow.set_project` puts one back on screen, and the File menu reads and
writes the ``.mopr`` file that carries it. The views keep their own state, so the
window is the only object that has to know all three of them at once.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QTabWidget,
)

from ..models.project import FILE_FILTER, FILE_SUFFIX, Project, ProjectFormatError
from ..resources import APP_NAME, app_icon
from .activity_view import ActivityView
from .downtime_view import DowntimeView
from .exceedance_view import ExceedanceView
from .hstp_view import HsTpView
from .import_view import ImportView


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Marine Operability Analysis")
        # Set explicitly as well as on the application: the window keeps its icon
        # even when MainWindow is embedded in a host that sets none.
        self.setWindowIcon(app_icon())
        self.resize(1100, 720)

        self.import_view = ImportView()
        self.exceedance_view = ExceedanceView()
        self.hstp_view = HsTpView()
        self.activity_view = ActivityView()
        self.downtime_view = DowntimeView()

        self.tabs = QTabWidget()
        self.tabs.addTab(self.import_view, "1. Metocean data")
        self.tabs.addTab(self.exceedance_view, "2. Exceedance analysis")
        self.tabs.addTab(self.hstp_view, "3. Hs / Tp")
        self.tabs.addTab(self.activity_view, "4. Activities")
        self.tabs.addTab(self.downtime_view, "5. Downtime (sequence)")
        self.setCentralWidget(self.tabs)

        self.import_view.seriesLoaded.connect(self._on_series_loaded)
        # Both analysis tabs follow the preview: they analyse the edited series.
        self.import_view.seriesLoaded.connect(self.exceedance_view.set_series)
        self.import_view.seriesLoaded.connect(self.hstp_view.set_series)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Ready. Import a metocean file to begin.")
        # The analysis tabs report their CSV exports in the window's status bar.
        self.exceedance_view.statusMessage.connect(self.statusBar().showMessage)
        self.hstp_view.statusMessage.connect(self.statusBar().showMessage)
        self.downtime_view.statusMessage.connect(self.statusBar().showMessage)

        # The session's own file (roadmap §5): the File menu writes and reads it.
        self.project_path: Path | None = None
        self._build_menus()
        self._refresh_title()

    def _on_series_loaded(self, series) -> None:
        if series is None:
            self.statusBar().showMessage(
                "Metocean data could not be loaded with the current column mapping."
            )
            return
        if series.has_errors:
            suffix = " (with errors)"
        elif series.has_warnings:
            suffix = " (with warnings)"
        else:
            suffix = ""
        self.statusBar().showMessage(f"Loaded {len(series)} samples{suffix}.")

    def _on_tab_changed(self, index: int) -> None:
        # Looked up by widget, so inserting a tab cannot silently break the refresh.
        if index == self.tabs.indexOf(self.downtime_view):
            self.downtime_view.set_inputs(
                self.import_view.series, self.activity_view.sequence
            )

    # -- the project file (roadmap §5) --------------------------------------

    def _build_menus(self) -> None:
        """The File menu: one document for the record, the plan and the run."""
        file_menu = self.menuBar().addMenu("&File")
        new_action = file_menu.addAction("&New project", self.new_project)
        new_action.setShortcut(QKeySequence.StandardKey.New)
        new_action.setStatusTip("Start over: no record, no plan, no run.")
        open_action = file_menu.addAction("&Open project...", self.open_project)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.setStatusTip(f"Read a {FILE_SUFFIX} project file.")
        save_action = file_menu.addAction("&Save project", self.save_project)
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.setStatusTip(f"Write the session to its {FILE_SUFFIX} file.")
        save_as_action = file_menu.addAction("Save project &as...", self.save_project_as)
        save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        save_as_action.setStatusTip(f"Write the session to a new {FILE_SUFFIX} file.")

    def project(self) -> Project:
        """The whole session as one document: the record, the plan and the run.

        Each tab is asked for its own state, so nothing is copied twice: the record
        with the notes its import left, the plan as the Activities tab shaped it
        (``None`` while it holds no task), and the downtime run as the Downtime tab
        shows it (``None`` until something was run).
        """
        sequence = self.activity_view.sequence
        return Project(
            series=self.import_view.series,
            sequence=sequence if len(sequence) else None,
            downtime=self.downtime_view.run_state(),
            data_notes=self.import_view.data_notes(),
        )

    def set_project(self, project: Project) -> None:
        """Put a project on screen: the record, then the plan, then its run.

        In that order, because the Downtime tab reads its inputs from the other two
        and only then accepts the run the file carries. Nothing is simulated here:
        the record and the plan are restored as they were saved, and the table is
        the one the run that wrote the file produced (roadmap §5, decision (c)).
        """
        self.import_view.set_series(project.series, project.data_notes)
        self.activity_view.set_sequence(project.sequence)
        self.downtime_view.set_inputs(
            self.import_view.series, self.activity_view.sequence
        )
        self.downtime_view.set_run(project.downtime)
        self.tabs.setCurrentIndex(0)

    def load_project(self, path: str | Path) -> bool:
        """Read ``path`` and show it; a file that cannot be read changes nothing."""
        try:
            project = Project.load(path)
        except ProjectFormatError as exc:
            QMessageBox.critical(self, "Cannot open project", str(exc))
            return False
        self.set_project(project)
        self.project_path = Path(path)
        self._refresh_title()
        self.statusBar().showMessage(f"Opened {self.project_path.name}.")
        return True

    def write_project(self, path: str | Path) -> bool:
        """Write the session to ``path``; a failed write leaves the path as it was."""
        try:
            written = self.project().save(path)
        except ProjectFormatError as exc:
            QMessageBox.critical(self, "Cannot save project", str(exc))
            return False
        self.project_path = written
        self._refresh_title()
        self.statusBar().showMessage(f"Saved the project to {written.name}.")
        return True

    # -- what the File menu does --------------------------------------------

    def new_project(self) -> bool:
        """Start over: no record, no plan and no run, asking before it discards."""
        if not self._confirm_discard("Starting a new project"):
            return False
        self.project_path = None
        self.import_view.set_series(None)
        self.activity_view.set_sequence(None)
        self.downtime_view.set_inputs(None, self.activity_view.sequence)
        self.downtime_view.set_run(None)
        self.tabs.setCurrentIndex(0)
        self._refresh_title()
        self.statusBar().showMessage("New project: import a metocean file to begin.")
        return True

    def open_project(self) -> bool:
        """Ask for a project file and open it; cancelling reads nothing."""
        if not self._confirm_discard("Opening another project"):
            return False
        start = "" if self.project_path is None else str(self.project_path)
        path, _ = QFileDialog.getOpenFileName(self, "Open project", start, FILE_FILTER)
        if not path:
            return False
        return self.load_project(path)

    def save_project(self) -> bool:
        """Write to the project's own file, asking where the first time."""
        if self.project_path is None:
            return self.save_project_as()
        return self.write_project(self.project_path)

    def save_project_as(self) -> bool:
        """Ask where to write the project, then write it (adding ``.mopr``)."""
        start = (
            "project" + FILE_SUFFIX
            if self.project_path is None
            else str(self.project_path)
        )
        path, _ = QFileDialog.getSaveFileName(self, "Save project", start, FILE_FILTER)
        if not path:
            return False
        if not path.lower().endswith(FILE_SUFFIX):
            path += FILE_SUFFIX
        return self.write_project(path)

    # -- the window around it -----------------------------------------------

    def _has_work(self) -> bool:
        """True while there is something a new project would throw away."""
        return bool(
            self.import_view.series is not None
            or len(self.activity_view.sequence)
            or self.downtime_view.has_run
        )

    def _confirm_discard(self, action: str) -> bool:
        """Offer to save before the session on screen is thrown away.

        No dirty flag is kept: an empty window cannot lose anything, and one that
        holds a record, a task or a table asks. ``True`` means "carry on" - the
        project was saved, or the user accepted the loss.
        """
        if not self._has_work():
            return True
        answer = QMessageBox.question(
            self,
            action,
            f"{action} discards everything on screen. Save the session to a "
            f"{FILE_SUFFIX} project file first?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save_project()
        return answer == QMessageBox.StandardButton.Discard

    def _refresh_title(self) -> None:
        """Name the project file in the title, so two sessions are told apart."""
        name = self.project_path.name if self.project_path is not None else "Untitled"
        self.setWindowTitle(f"{APP_NAME} - {name}")

