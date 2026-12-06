"""Main application window: Import / Exceedance / Hs-Tp / Activities / Downtime tabs.

The window is also the one place a *project* is put together and taken apart
(roadmap §5): :meth:`MainWindow.project` gathers the record, the plan and the run
the tabs hold into a :class:`~app.models.project.Project`,
:meth:`MainWindow.set_project` puts one back on screen, and the File menu reads and
writes the ``.mopr`` file that carries it. The views keep their own state, so the
window is the only object that has to know all three of them at once.

The metocean file's own verbs are in the **Metocean data** menu beside *File*
(*Import Data*, *Headers & data rows*, *Save Metocean data*): the tab holds the
record and the edits, the menu holds what is done with the file, and the two
actions that need a record follow ``ImportView.seriesLoaded``. Each of the three
brings tab 1 forward once it has done its work (``ImportView.recordShown``),
because that is the only page the record is shown on - a cancelled dialog leaves
the current page alone, exactly like *Open Sequence* below. The plan's verbs are
in the **Activities** menu in the same way (*Open Sequence*, *Save Sequence*),
*Save Sequence* follows ``ActivityView.sequenceChanged``, and *Open Sequence* follows
``ActivityView.sequenceOpened`` to bring tab 4 forward as soon as the plan is loaded.

The run's verbs are in the **Simulation** menu beside *Activities*: *Simulation
Settings* edits the years, the timestep, the linked mode and the runs a day the
next run uses (:class:`~app.views.downtime_view.DowntimeView`'s own settings), and
*Run Simulation* sweeps the year with them - the same sweep the Downtime tab's old
*Run* button made. Both bring tab 5 forward, because that is where the run shows,
and *Run Simulation* follows ``seriesLoaded`` and ``sequenceChanged`` together: it
needs both a record and a plan.

The two menus beyond the work close the bar. **Settings** is how the application
shows what it shows (the window-wide heat map palette), and **Help** is about the
application itself: *About* (the name, the version this copy runs and what it is
for), *Licence* (the ``LICENSE`` file it ships with, read from disk), and the two
links out - *GitHub repository* and *Check for updates*, which opens the latest
release page. Nothing in **Help** touches the record, the plan or the run, so all
four items are available from the first second.

Every one of the sixteen items carries a picture and none of the six titles does
(:mod:`app.views.icons` draws them): the bar can then be read by shape, the way the
Activities toolbar is, and a greyed-out entry is still a shape rather than a smudge
because the disabled pixmaps are painted at their own contrast. The colours come from
the palette, so :meth:`MainWindow.changeEvent` repaints them when the theme changes.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRect, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QStatusBar,
    QTabWidget,
)

from ..models.project import FILE_FILTER, FILE_SUFFIX, Project, ProjectFormatError
from ..preferences import (
    DEFAULT_WINDOW_SIZE,
    WindowState,
    load_preferences,
    save_preferences,
    usable_directory,
)
from ..resources import (
    APP_NAME,
    LATEST_RELEASE_URL,
    REPOSITORY_URL,
    app_icon,
)
from .about_dialog import AboutDialog
from .activity_view import ActivityView
from .downtime_view import DowntimeView
from .exceedance_view import ExceedanceView
from .heat import DEFAULT_PALETTE, HeatPalette, find_palette
from .heatmap_colors_dialog import HeatmapColorsDialog
from .hstp_view import HsTpView
from .icons import menu_color, menu_disabled_color, menu_icon
from .import_view import ImportView
from .licence_dialog import LicenceDialog


def _open_url(url: str) -> bool:
    """Show ``url`` in the user's browser; ``False`` when it went nowhere.

    ``QDesktopServices.openUrl`` is a static method, which Shiboken will not let a
    test replace - this one-line wrapper is what the window calls instead, so a
    test can say where a *Help* item would have sent the user without opening a
    browser, exactly as the other collaborators of the window are stood in for.
    """
    return QDesktopServices.openUrl(QUrl(url))


def _visible_area(rect: tuple[int, int, int, int]) -> QRect | None:
    """The screen area that can still show ``rect``, or ``None`` when it is gone.

    A window is remembered by its rectangle, and the screens it was on may have
    changed by the next run (a monitor unplugged, a laptop opened away from the
    desk). The *centre* is what is looked up: a window whose centre still falls
    on an available screen is perfectly usable at the size it had.
    """
    x, y, width, height = rect
    centre = QPoint(x + width // 2, y + height // 2)
    for screen in QGuiApplication.screens():
        area = screen.availableGeometry()
        if area.contains(centre):
            return area
    return None


class MainWindow(QMainWindow):
    #: Frame the window has while it is *not* maximised - the rectangle a restart
    #: restores, noted by ``_restore_window_state`` (``None`` until then).
    _normal_frame: QRect | None = None

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Marine Operability Analysis")
        # Set explicitly as well as on the application: the window keeps its icon
        # even when MainWindow is embedded in a host that sets none.
        self.setWindowIcon(app_icon())
        # What the window remembers between two runs: its size and place, the
        # folder each family of file dialogs ended in, and the heat map palette
        # (``app.preferences``, one small per-user file - no administrator needed).
        self.preferences = load_preferences()
        #: True while the remembered *maximised* flag still has to be applied.
        self._restore_maximized = False
        self.resize(*DEFAULT_WINDOW_SIZE)

        self.import_view = ImportView()
        self.exceedance_view = ExceedanceView()
        self.hstp_view = HsTpView()
        self.activity_view = ActivityView()
        self.downtime_view = DowntimeView()

        # One heat map palette for the whole window: the two percentage tables and
        # the two downtime tables share the ramp, so *Settings > Heatmap...* only
        # has to recolour every one of them.
        # The palette chosen in the previous run is already on the tables when
        # they appear; nothing was "changed", so no status message says so.
        restored_palette = find_palette(self.preferences.heatmap_palette)
        self.heatmap_palette = restored_palette or DEFAULT_PALETTE
        self.exceedance_view.set_heatmap_palette(self.heatmap_palette)
        self.hstp_view.set_heatmap_palette(self.heatmap_palette)
        self.downtime_view.set_heatmap_palette(self.heatmap_palette)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.import_view, "1. Metocean data")
        self.tabs.addTab(self.exceedance_view, "2. Exceedance analysis")
        self.tabs.addTab(self.hstp_view, "3. Hs / Tp")
        self.tabs.addTab(self.activity_view, "4. Activities")
        self.tabs.addTab(self.downtime_view, "5. Downtime analysis")
        self.setCentralWidget(self.tabs)

        self.import_view.seriesLoaded.connect(self._on_series_loaded)
        # The file actions in the menu bar need a record, so they follow the same
        # signal every tab follows (see _sync_metocean_actions).
        self.import_view.seriesLoaded.connect(self._sync_metocean_actions)
        # A metocean file that was read or written from the menu belongs on tab 1:
        # the three items announce it, so the page showing the record comes forward
        # (see _show_metocean_tab).
        self.import_view.recordShown.connect(self._show_metocean_tab)
        # ... and *Save Sequence* needs a task, so it follows the plan the same way.
        self.activity_view.sequenceChanged.connect(self._sync_activity_actions)
        # ... and *Run Simulation* needs both a record and a plan, so it follows the
        # record and the plan (see _sync_simulation_actions).
        self.import_view.seriesLoaded.connect(self._sync_simulation_actions)
        self.activity_view.sequenceChanged.connect(self._sync_simulation_actions)
        # A plan read from the menu is a plan to look at: the tab that shows it comes
        # to the front once the file is on it.
        self.activity_view.sequenceOpened.connect(self._show_activity_tab)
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
        # The colours the bar's glyphs were last painted in, so a palette event that
        # changes nothing does not redraw sixteen icons (see _apply_menu_icons).
        self._menu_icon_colors: tuple[QColor, QColor] | None = None
        self._build_menus()
        self._refresh_title()

        # Each family of file dialogs opens where the last one of its kind ended
        # (see _remember_folder), and reports every folder it reaches, so a chosen
        # folder survives the session without any tab writing a file itself.
        self.import_view.folderUsed.connect(
            lambda folder: self._remember_folder("metocean", folder)
        )
        self.activity_view.folderUsed.connect(
            lambda folder: self._remember_folder("sequence", folder)
        )
        for view in (self.exceedance_view, self.hstp_view, self.downtime_view):
            view.folderUsed.connect(
                lambda folder: self._remember_folder("export", folder)
            )

        self._seed_view_folders()
        self._restore_window_state()

    # -- what the window remembers between two runs -------------------------

    def _seed_view_folders(self) -> None:
        """Hand each tab the folder its dialogs should open in.

        The tabs keep their own idea of "where the last file came from" (a source
        record, an export), so the remembered folder is only the fallback they
        start with - and a folder that has since been deleted or unmounted is not
        offered at all, which leaves Qt's own choice in place.
        """
        self.import_view.set_folder(
            usable_directory(self.preferences.folder("metocean"))
        )
        self.activity_view.set_folder(
            usable_directory(self.preferences.folder("sequence"))
        )
        export_dir = usable_directory(self.preferences.folder("export"))
        for view in (self.exceedance_view, self.hstp_view, self.downtime_view):
            view.set_export_dir(export_dir)

    def _start_directory(self, kind: str) -> str:
        """Folder a *open* dialog of ``kind`` starts in (``""``: Qt's own)."""
        return usable_directory(self.preferences.folder(kind))

    def _start_path(self, kind: str, name: str) -> str:
        """``name`` in the remembered folder of ``kind``, or ``name`` alone."""
        folder = self._start_directory(kind)
        return str(Path(folder) / name) if folder else name

    def _remember_folder(self, kind: str, folder) -> None:
        """Store the folder a dialog ended in, writing only on a real change."""
        if self.preferences.set_folder(kind, folder):
            self._save_preferences()

    def _window_state(self) -> WindowState:
        """The rectangle a restart should come back to.

        A maximised window is remembered with the frame it had *before* it was
        maximised, so bringing it back down next time lands where the user left it
        rather than on the whole screen. That frame is the one the window was
        restored to (``_normal_frame``) - ``normalGeometry()`` is the fallback for a
        window this session never restored, and a platform plugin that does not
        track it simply answers with the maximised rectangle.
        """
        area = self.geometry()
        if self.isMaximized() or self.isFullScreen():
            area = self._normal_frame or self.normalGeometry()
        return WindowState(
            x=area.x(),
            y=area.y(),
            width=area.width(),
            height=area.height(),
            maximized=self.isMaximized(),
        )

    def _save_preferences(self) -> bool:
        """Write what the window remembers; ``False`` if the profile is read-only."""
        self.preferences.window = self._window_state()
        return save_preferences(self.preferences)

    def _restore_window_state(self) -> None:
        """Put the window back where it was when the application last closed.

        A remembered rectangle that no screen can show any more (a monitor
        unplugged since, a laptop opened away from the desk) is not restored
        verbatim: the window keeps its size, fitted to the primary screen, and is
        centred on it - better a window in a new place than one the user cannot
        reach.
        """
        rect = self.preferences.window.rect()
        self._restore_maximized = self.preferences.window.maximized
        if rect is None:
            return
        self._normal_frame = QRect(*rect)
        if _visible_area(rect) is not None:
            self.setGeometry(*rect)
        else:
            self._center_on_primary_screen(rect)

    def _center_on_primary_screen(self, rect: tuple[int, int, int, int]) -> None:
        """Centre a window of the remembered size, fitted to the primary screen."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:  # pragma: no cover - a platform without screens
            return
        area = screen.availableGeometry()
        width = min(rect[2], area.width())
        height = min(rect[3], area.height())
        self.resize(width, height)
        centre = area.center()
        self.move(centre.x() - width // 2, centre.y() - height // 2)
        self._normal_frame = self.geometry()

    def showEvent(self, event) -> None:
        """Apply the remembered *maximised* flag the first time the window shows.

        Deferred to the first show because a hidden window has no state to
        maximise; the flag is consumed so that closing a maximised window and
        opening it again from the same session behaves like any other window.
        """
        super().showEvent(event)
        if self._restore_maximized:
            self._restore_maximized = False
            self.showMaximized()

    def closeEvent(self, event) -> None:
        """Remember size, place and palette before the window goes away."""
        self._save_preferences()
        super().closeEvent(event)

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

    def _sync_metocean_actions(self, series) -> None:
        """The two file actions need a record: no data on screen, nothing to do.

        ``seriesLoaded`` already announces every load - an import, a re-bound
        column, a filled or resampled record, a project's record - and ``None``
        when a load failed or the window was emptied, so the menu cannot claim
        otherwise. *Import Data* stays available: it is how a record is chosen.
        """
        has_data = series is not None
        self.headers_action.setEnabled(has_data)
        self.save_data_action.setEnabled(has_data)

    def _show_metocean_tab(self) -> None:
        """A **Metocean data** verb that did its work brings tab 1 forward.

        *Import Data* and *Headers & data rows* put a record on the tab, and *Save
        Metocean data* wrote the table that is on it, so the page the record lives on
        is the one to look at - the import may well have been started from tab 5.
        ``ImportView.recordShown`` is emitted only when one of the three actually
        loaded or wrote something, so a cancelled dialog or a refused file leaves the
        current page alone, exactly like *Open Sequence*. Resolved by widget, so
        inserting a tab cannot move it there.
        """
        self.tabs.setCurrentWidget(self.import_view)

    def _sync_activity_actions(self, sequence) -> None:
        """*Save Sequence* needs a task: an empty tab has nothing to write.

        ``sequenceChanged`` already announces every structural change - a task
        added, duplicated, removed, moved or linked, a plan opened, a project
        restored or emptied - so the menu cannot claim a plan that is not there.
        *Open Sequence* stays available: it is how a plan is chosen.
        """
        self.save_sequence_action.setEnabled(bool(len(sequence)))

    def _show_activity_tab(self) -> None:
        """*Open Sequence* brings the Activities tab forward once the plan is loaded.

        The menu verb loads a whole plan - Gantt, table and detail panel - and tab 4
        is the only place it is shown, so staying on whichever page the user happened
        to be on would hide the file they just asked for. Resolved by widget, so
        inserting a tab cannot move it there; a cancelled dialog or a refused file
        emits nothing and leaves the current page alone.
        """
        self.tabs.setCurrentWidget(self.activity_view)

    def _sync_simulation_actions(self, *_payload) -> None:
        """*Run Simulation* needs a record and a plan: either one alone is nothing.

        ``seriesLoaded`` and ``sequenceChanged`` already announce every load, every
        structural change and every emptied window, so the menu cannot claim a run
        the tab would refuse. *Simulation Settings* stays available: it is how the
        next run is chosen, and it needs neither file.
        """
        self.run_simulation_action.setEnabled(
            self.import_view.series is not None
            and len(self.activity_view.sequence) > 0
        )

    def show_simulation_settings(self) -> bool:
        """*Simulation > Simulation Settings*: tab 5 first, then the dialog over it.

        The tab is asked for the dialog, because the settings it edits are the tab's
        own; the menu only brings the page the settings belong to to the front.
        """
        self.tabs.setCurrentWidget(self.downtime_view)
        return self.downtime_view.edit_simulation_settings()

    def run_simulation(self) -> bool:
        """*Simulation > Run Simulation*: tab 5 first, then the sweep itself.

        The same sweep the tab's old *Run* button made, and it shows on the same
        page, so the page comes forward before the progress dialog opens over it.
        """
        self.tabs.setCurrentWidget(self.downtime_view)
        return self.downtime_view.run_simulation()

    def show_heatmap_settings(self) -> bool:
        """*Settings > Heatmap...*: pick the palette every heat map is drawn with.

        The dialog only reports what the user chose; *OK* is the moment the choice
        is applied, so a cancelled or closed dialog leaves the tabs exactly as they
        were and the palette on screen never changes without being asked for.
        Returns ``True`` when a palette was applied.
        """
        dialog = HeatmapColorsDialog(self, self.heatmap_palette)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if accepted:
            self.set_heatmap_palette(dialog.selected_palette())
        dialog.deleteLater()
        return accepted

    def set_heatmap_palette(self, palette: HeatPalette) -> None:
        """Draw every heat map of the application with ``palette``.

        The window owns the choice because the heat maps live in independent
        views: the palette is pushed to each, table and legend alike, so no tab
        can keep a ramp the others no longer use. The numbers are not touched -
        only the hue of a tinted background changes.
        """
        chosen = palette or DEFAULT_PALETTE
        self.heatmap_palette = chosen
        self.exceedance_view.set_heatmap_palette(chosen)
        self.hstp_view.set_heatmap_palette(chosen)
        self.downtime_view.set_heatmap_palette(chosen)
        action = getattr(self, "heatmap_action", None)
        if action is not None:  # the menu is built after the views
            action.setToolTip(f"Currently {chosen.name}.")
        self.statusBar().showMessage(f"Heatmap palette: {chosen.name}.")
        # *OK* in the dialog is a decision worth keeping: the next run opens with
        # the same ramp. Written only when it really changed, so re-applying the
        # palette on screen does not touch the profile.
        if self.preferences.heatmap_palette != chosen.key:
            self.preferences.heatmap_palette = chosen.key
            self._save_preferences()

    def _on_tab_changed(self, index: int) -> None:
        # Looked up by widget, so inserting a tab cannot silently break the refresh.
        if index == self.tabs.indexOf(self.downtime_view):
            self.downtime_view.set_inputs(
                self.import_view.series, self.activity_view.sequence
            )

    # -- the Help menu: what this is, what it may be used for, where it lives --

    def show_about(self) -> None:
        """*Help > About*: the name, the version and what the application does.

        Nothing is asked of the user and nothing is applied: the box is read and
        closed, so the dialog is built, shown and dropped - the palette dialog's
        pattern without the *OK* that would carry a choice back.
        """
        dialog = AboutDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def show_licence(self) -> None:
        """*Help > Licence*: the licence file the application ships, in full."""
        dialog = LicenceDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def open_repository(self) -> bool:
        """*Help > GitHub repository*: the project page in the browser."""
        return self._open_link(REPOSITORY_URL, "the project page")

    def check_for_updates(self) -> bool:
        """*Help > Check for updates*: the latest release page in the browser.

        The page is the answer: it lists every release with its notes and its
        archives, and *Help > About* says which version this copy runs. Comparing
        two pages that always exist beats asking a server that may not answer,
        and a browser tab is where the download has to happen anyway.
        """
        return self._open_link(LATEST_RELEASE_URL, "the latest release page")

    def _open_link(self, url: str, what: str) -> bool:
        """Send the browser to ``url``, say so, and report whether it went.

        A machine with no browser (or none registered) is not an error worth a
        message box: the status bar names the address instead, so the user can
        still reach the page by hand.
        """
        if _open_url(url):
            self.statusBar().showMessage(f"Opened {what}: {url}")
            return True
        self.statusBar().showMessage(
            f"Could not open {what} - visit {url} in a browser."
        )
        return False

    # -- the project file (roadmap §5) --------------------------------------

    def _build_menus(self) -> None:
        """The File menu (one document), the Metocean data menu (one CSV), the
        Activities menu (one plan), the Simulation menu (one run), the Settings
        menu (one window-wide palette) and the Help menu (the application itself)."""
        file_menu = self.menuBar().addMenu("&File")
        self.new_action = file_menu.addAction("&New project", self.new_project)
        self.new_action.setShortcut(QKeySequence.StandardKey.New)
        self.new_action.setStatusTip("Start over: no record, no plan, no run.")
        self.open_action = file_menu.addAction("&Open project...", self.open_project)
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.setStatusTip(f"Read a {FILE_SUFFIX} project file.")
        self.save_action = file_menu.addAction("&Save project", self.save_project)
        self.save_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_action.setStatusTip(f"Write the session to its {FILE_SUFFIX} file.")
        self.save_as_action = file_menu.addAction(
            "Save project &as...", self.save_project_as
        )
        self.save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.setStatusTip(
            f"Write the session to a new {FILE_SUFFIX} file."
        )

        # The metocean file's own verbs live in the menu bar: the tab says what was
        # read (and edits it), the menu says what is done with the file. Both of the
        # last two need a record, so they start greyed out and follow
        # _sync_metocean_actions from then on.
        metocean_menu = self.menuBar().addMenu("&Metocean data")
        self.import_action = metocean_menu.addAction(
            "&Import Data", self.import_view.import_data
        )
        self.import_action.setStatusTip(
            "Choose a metocean CSV, place its column-name line, then load it."
        )
        self.headers_action = metocean_menu.addAction(
            "Headers && data rows", self.import_view.choose_layout
        )
        self.headers_action.setStatusTip(
            "Show the first lines of the file and choose which one holds the "
            "column names and where the data starts."
        )
        self.save_data_action = metocean_menu.addAction(
            "Save Metocean data", self.import_view.save_table
        )
        self.save_data_action.setStatusTip(
            "Write the table on screen to a new CSV file."
        )
        self.headers_action.setEnabled(False)  # nothing on screen to place a header on
        self.save_data_action.setEnabled(False)  # nothing on screen to save

        # The plan's own verbs live here too: the tab holds the tasks, the menu says
        # what is done with the file. *Save Sequence* starts greyed out and follows
        # activity_view.sequenceChanged from then on.
        activities_menu = self.menuBar().addMenu("&Activities")
        self.open_sequence_action = activities_menu.addAction(
            "&Open Sequence", self.activity_view.open_sequence
        )
        self.open_sequence_action.setStatusTip(
            "Load a task sequence saved earlier as a JSON plan file and show it here."
        )
        self.save_sequence_action = activities_menu.addAction(
            "Save Sequence", self.activity_view.save_sequence
        )
        self.save_sequence_action.setStatusTip(
            "Write the sequence to a JSON plan file."
        )
        self.save_sequence_action.setEnabled(False)  # no task to write yet

        # The run's own verbs: the tab shows the downtime, the menu says what is
        # simulated and runs it. *Run Simulation* starts greyed out and follows the
        # record and the plan from then on (see _sync_simulation_actions).
        simulation_menu = self.menuBar().addMenu("&Simulation")
        self.simulation_settings_action = simulation_menu.addAction(
            "&Simulation Settings...", self.show_simulation_settings
        )
        self.simulation_settings_action.setStatusTip(
            "Choose the simulated years, the timestep, the linked mode and the "
            "runs a day of the next simulation."
        )
        self.run_simulation_action = simulation_menu.addAction(
            "&Run Simulation", self.run_simulation
        )
        self.run_simulation_action.setStatusTip(
            "Simulate the whole year from every day at the chosen hours and show "
            "the downtime of the selected start."
        )
        self.run_simulation_action.setEnabled(False)  # no record, no plan yet

        # How the application shows what it shows: the heat map palette is the
        # first setting, and it is window-wide, so its menu precedes the last one.
        settings_menu = self.menuBar().addMenu("&Settings")
        self.heatmap_action = settings_menu.addAction(
            "&Heatmap...", self.show_heatmap_settings
        )
        self.heatmap_action.setStatusTip(
            "Choose the type of heat map scale and the palette every heat map of "
            "the application is drawn with."
        )
        self.heatmap_action.setToolTip(f"Currently {self.heatmap_palette.name}.")

        # The application about itself, and out: nothing here needs a record, a
        # plan or a run, so all four items are live from the first second.
        help_menu = self.menuBar().addMenu("&Help")
        self.about_action = help_menu.addAction("&About", self.show_about)
        self.about_action.setStatusTip(
            f"What {APP_NAME} does, and which version this copy runs."
        )
        self.licence_action = help_menu.addAction("&Licence", self.show_licence)
        self.licence_action.setStatusTip(
            "Read the licence the application is distributed under."
        )
        self.repository_action = help_menu.addAction(
            "GitHub &repository", self.open_repository
        )
        self.repository_action.setStatusTip(
            f"Open the project page ({REPOSITORY_URL}) in the browser."
        )
        self.update_action = help_menu.addAction(
            "Check for &updates", self.check_for_updates
        )
        self.update_action.setStatusTip(
            f"Open the latest release page ({LATEST_RELEASE_URL}) in the browser."
        )

        # One picture per leaf item and none on the six titles: the bar then says the
        # same thing twice, in a word and in a shape, and never shifts a label sideways
        # to make room for an icon column (see _apply_menu_icons).
        self._apply_menu_icons()

    # -- the glyphs on the bar ----------------------------------------------

    def _apply_menu_icons(self) -> None:
        """Give every leaf item of the bar its glyph, painted in the palette's colours.

        Called once when the bar is built - the colours can only be read from a palette,
        and the window is the first object that has one - and again whenever the palette
        changes, because a pixmap cannot recolour itself: PySide6 hands a
        ``QIconEngine`` no palette to paint with, so a rebuilt ``QIcon`` is the only way
        an item's picture follows the theme its text already follows.

        A palette event that leaves both colours where they were costs one comparison
        rather than sixteen icons, which matters: Qt sends the event generously, and
        sixteen icons are three hundred small pixmaps.
        """
        if not hasattr(self, "update_action"):
            return  # a palette arrives before the menu bar is built
        colors = (menu_color(), menu_disabled_color())
        if colors == self._menu_icon_colors:
            return
        self._menu_icon_colors = colors
        for action, glyph in (
            (self.new_action, "new-project"),
            (self.open_action, "open-project"),
            (self.save_action, "save-project"),
            (self.save_as_action, "save-project-as"),
            (self.import_action, "import"),
            (self.headers_action, "layout"),
            (self.save_data_action, "save-metocean"),
            (self.open_sequence_action, "open-sequence"),
            (self.save_sequence_action, "save-sequence"),
            (self.simulation_settings_action, "settings"),
            (self.run_simulation_action, "run"),
            (self.heatmap_action, "heatmap"),
            (self.about_action, "about"),
            (self.licence_action, "licence"),
            (self.repository_action, "repository"),
            (self.update_action, "updates"),
        ):
            action.setIcon(menu_icon(glyph))

    def changeEvent(self, event) -> None:
        """Repaint the bar's glyphs when the palette under them changes.

        ``QPalette`` reaches a widget as an event, and the bar's pictures are colour on a
        pixmap, so the only moment they can be brought up to date is here. Both palette
        events are asked for: the application-wide one is what a theme switch sends, and
        a palette set on the window alone arrives as the other.
        """
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
        ):
            self._apply_menu_icons()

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
        self._remember_folder("project", self.project_path.parent)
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
        self._remember_folder("project", written.parent)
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
        start = (
            str(self.project_path)
            if self.project_path is not None
            else self._start_directory("project")
        )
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
            str(self.project_path)
            if self.project_path is not None
            else self._start_path("project", "project" + FILE_SUFFIX)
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

