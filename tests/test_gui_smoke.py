import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCharts import QValueAxis
from PySide6.QtCore import QDate, QEvent, QItemSelectionModel, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QFontMetrics, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
)

from app import __version__
from app.analysis import daily
from app.analysis.exceedance import monthly_exceedance
from app.analysis.linked import (
    DEFAULT_POINTS_PER_MONTH,
    DOWNTIME_HEADERS,
    MAX_POINTS_PER_MONTH,
    MIN_POINTS_PER_MONTH,
    MONTHLY_HEADERS,
    SimulationSettings,
    year_days,
)
from app.bridge.markov_core import MarkovCoreError, locate_library
from app.models.activity import Activity, HsTpTable, Link, LinkKind
from app.models.sequence import TaskSequence
from app.models.metocean import (
    NOT_AVAILABLE,
    CsvLayout,
    MetoceanSeries,
    find_gaps,
    read_head_lines,
)
from app.resources import (
    APP_NAME,
    LATEST_RELEASE_URL,
    REPOSITORY_URL,
    licence_path,
)
from app.views import daily_chart, downtime_chart
from app.views.about_dialog import (
    AUTHOR,
    PURPOSE_PARAGRAPHS,
    AboutDialog,
    purpose_summary,
)
from app.views.activity_dialog import ActivityDialog
from app.views.csv_layout_dialog import CsvLayoutDialog
from app.views.downtime_view import (
    DOWNTIME_HEADER_LABELS,
    MONTHLY_HEADER_LABELS,
    MONTHLY_HEAT_COLUMNS,
    MONTHLY_HEAT_UNITS,
)
from app.views.exceedance_chart import (
    MONTH_COLORS,
    MONTH_LINE_WIDTH,
    SWATCH_SIZE,
    X_LABEL_GAP,
    X_TICK_FACTORS,
    Y_AXIS_TICK_COUNT,
    Y_LOG_MINOR_TICK_COUNT,
    YEAR_COLOR,
    YEAR_LINE_WIDTH,
    choose_log_floor,
    choose_x_tick_factor,
)
from app.views.exceedance_table_model import (
    FIRST_MONTH_COLUMN,
    LAST_MONTH_COLUMN,
    LOWER_COLUMN,
    RANGE_HEADER_ROLE,
    UPPER_COLUMN,
    YEAR_COLUMN,
    ExceedanceTableModel,
)
from app.views.exceedance_view import BoundHeader, YearDividerDelegate
from app.views.heat import (
    DEFAULT_PALETTE,
    DIVERGING,
    HEAT_COLOR,
    HEAT_MAXIMUM_ALPHA,
    SEQUENTIAL,
    find_palette,
    heat_alpha,
    palette_colour,
)
from app.views.heatmap_colors_dialog import (
    SWATCH_HEIGHT,
    SWATCH_WIDTH,
    HeatmapColorsDialog,
)
from app.views.hstp_grid import HsTpGrid
from app.views.hstp_table_model import (
    FIRST_TP_COLUMN,
    TP_BOUNDS_ROLE,
    TP_CAPTION_ROLE,
)
from app.views.hstp_view import HsTpHeader, TotalRuleDelegate
from app.views.licence_dialog import LicenceDialog
from app.views.main_window import MainWindow
from app.views.month_day_calendar import PERIOD_YEAR, MonthDayField
from app.views.remove_above_dialog import RemoveAboveDialog
from app.views.sequence_model import GRID_COLUMN
from app.views.task_detail import HsTpDialog


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_main_window_builds(qapp):
    window = MainWindow()
    assert window.tabs.count() == 5
    for position in range(window.tabs.count()):
        assert window.tabs.tabText(position).startswith(f"{position + 1}.")
    # The two analysis tabs sit directly after the import tab, in that order.
    assert window.tabs.tabText(1) == "2. Exceedance analysis"
    assert window.tabs.indexOf(window.exceedance_view) == 1
    assert window.tabs.tabText(2) == "3. Hs / Tp"
    assert window.tabs.indexOf(window.hstp_view) == 2
    assert window.tabs.indexOf(window.activity_view) == 3
    assert window.tabs.indexOf(window.downtime_view) == 4
    assert window.tabs.tabText(4) == "5. Downtime analysis"
    window.close()


def test_metocean_menu_mirrors_the_file_actions(qapp, tmp_path):
    """The file's verbs are in the menu bar, and they follow the loaded record."""
    csv = tmp_path / "chosen.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "Hs": [1.0, 1.1],
        }
    ).to_csv(csv, index=False)

    window = MainWindow()
    view = window.import_view
    # The new menu sits right after File, with its three items in that order, and
    # the Help menu closes the bar.
    assert [action.text() for action in window.menuBar().actions()] == [
        "&File",
        "&Metocean data",
        "&Activities",
        "&Simulation",
        "&Settings",
        "&Help",
    ]
    metocean_menu = window.menuBar().actions()[1].menu()
    assert [action.text() for action in metocean_menu.actions()] == [
        "&Import Data",
        "Headers && data rows",
        "Save Metocean data",
    ]
    # The tab no longer carries any of the four buttons, and the file box only
    # names the record on screen.
    labels = [button.text() for button in view.findChildren(QPushButton)]
    for label in ("Browse...", "Rows...", "Load && validate", "Save table as..."):
        assert label not in labels
    assert view.path_edit.isReadOnly() is True

    # Importing is always offered; the other two need a record to act on.
    assert window.import_action.isEnabled() is True
    assert window.headers_action.isEnabled() is False
    assert window.save_data_action.isEnabled() is False

    view.path_edit.setText(str(csv))
    view._load()
    assert window.headers_action.isEnabled() is True
    assert window.save_data_action.isEnabled() is True

    # Emptying the window greys them again, so the menu never claims data that
    # is not there.
    view.set_series(None)
    assert window.headers_action.isEnabled() is False
    assert window.save_data_action.isEnabled() is False
    window.close()


def test_a_metocean_menu_item_brings_the_import_tab_forward(
    qapp, tmp_path, monkeypatch
):
    """A metocean file read or written from the menu is shown on tab 1.

    *Import Data*, *Headers & data rows* and *Save Metocean data* all act on the
    record tab 1 shows, so the page comes forward once the item has done its work -
    and a cancelled dialog, which does nothing, leaves the page where it was.
    """
    path = _write_preamble_export(tmp_path)
    window = MainWindow()
    view = window.import_view

    # A cancelled layout window loads nothing, so the page the user was on stays.
    window.tabs.setCurrentWidget(window.hstp_view)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args: (str(path), ""))
    )
    monkeypatch.setattr(
        CsvLayoutDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected
    )
    window.import_action.trigger()  # *Metocean data > Import Data*
    assert view.series is None
    assert window.tabs.currentWidget() is window.hstp_view

    # A layout that is chosen loads the record and brings tab 1 to the front.
    monkeypatch.setattr(CsvLayoutDialog, "exec", _choose_preamble_layout)
    window.import_action.trigger()
    assert len(view.series) == 3
    assert window.tabs.currentWidget() is view
    assert window.tabs.currentIndex() == 0

    # A cancelled file dialog loads nothing - even with a record already on the
    # tab - so it leaves the page alone as well.
    window.tabs.setCurrentWidget(window.downtime_view)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args: ("", ""))
    )
    window.import_action.trigger()
    assert window.tabs.currentWidget() is window.downtime_view

    # *Headers & data rows* follows the same rule: cancelling keeps the page,
    # re-placing the header reloads the record and shows it on tab 1.
    monkeypatch.setattr(
        CsvLayoutDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected
    )
    window.headers_action.trigger()
    assert window.tabs.currentWidget() is window.downtime_view
    monkeypatch.setattr(CsvLayoutDialog, "exec", _choose_preamble_layout)
    window.headers_action.trigger()
    assert len(view.series) == 3
    assert window.tabs.currentWidget() is view

    # ... and so does *Save Metocean data*: what it writes is the table of tab 1.
    window.tabs.setCurrentWidget(window.activity_view)
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *args: ("", ""))
    )
    window.save_data_action.trigger()
    assert window.tabs.currentWidget() is window.activity_view
    written = tmp_path / "saved.csv"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *args: (str(written), ""))
    )
    window.save_data_action.trigger()
    assert written.is_file()
    assert window.tabs.currentWidget() is view
    window.close()



def test_activities_menu_opens_and_saves_the_sequence(qapp, tmp_path, monkeypatch):
    """The plan's verbs are in the menu bar, and *Save Sequence* follows the tasks."""
    window = MainWindow()
    view = window.activity_view
    # The third menu sits beside the two file menus, with the plan's two verbs.
    activities_menu = window.menuBar().actions()[2].menu()
    assert [action.text() for action in activities_menu.actions()] == [
        "&Open Sequence",
        "Save Sequence",
    ]
    # The tab no longer carries either of them.
    labels = [button.text() for button in view.findChildren(QPushButton)]
    assert "Open plan..." not in labels
    assert "Save plan..." not in labels

    # An empty tab has nothing to write; opening a plan is always offered.
    assert window.open_sequence_action.isEnabled() is True
    assert window.save_sequence_action.isEnabled() is False

    # A task the user creates wakes *Save Sequence* up ...
    def fake_exec(dialog):
        dialog.name_edit.setText("Survey")
        dialog.activity = dialog.result_activity()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ActivityDialog, "exec", fake_exec)
    view.add_button.click()
    assert [task.name for task in view.sequence] == ["Survey"]
    assert window.save_sequence_action.isEnabled() is True

    # ... and writing it through the menu writes the plan the tab holds.
    plan = tmp_path / "plan.json"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *args: (str(plan), ""))
    )
    window.save_sequence_action.trigger()
    assert plan.is_file()
    assert "Saved 1 task(s) to plan.json." in view.state.text()

    # Emptying the tab greys it again, and the menu is the way back in: the
    # action loads the file with the very handler the tab's button used.
    view.set_sequence(None)
    assert window.save_sequence_action.isEnabled() is False
    # A cancelled dialog reads nothing, so it also leaves the page on screen alone.
    window.tabs.setCurrentWidget(window.hstp_view)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args: ("", ""))
    )
    window.open_sequence_action.trigger()
    assert window.tabs.currentWidget() is window.hstp_view
    # Opening a plan from the menu brings the Activities tab forward, as soon as the
    # file is on it - the plan is shown there, not on the page the user was on.
    assert len(view.sequence) == 0
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args: (str(plan), ""))
    )
    window.open_sequence_action.trigger()
    assert [task.name for task in view.sequence] == ["Survey"]
    assert "Opened plan.json." in view.state.text()
    assert window.save_sequence_action.isEnabled() is True
    assert window.tabs.currentWidget() is view
    assert window.tabs.currentIndex() == 3
    window.close()


def test_import_preview_populates(qapp):
    window = MainWindow()
    n = 3
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=n, freq="h"),
        hs=np.array([1.0, 1.1, 1.2]),
        tp=np.array([6.0, 6.5, 7.0]),
        wind_speed=np.array([5.0, 6.0, 7.0]),
    )
    window.import_view._populate_preview(series)
    model = window.import_view.preview_model
    assert model.rowCount() == n
    assert model.columnCount() == 4  # no current column
    assert model.headerData(1, Qt.Orientation.Horizontal) == "Hs (m)"
    assert model.data(model.index(2, 1)) == "1.20"
    window.close()


def test_import_column_mapping_suggests_columns(qapp, tmp_path):
    csv = tmp_path / "mapping.csv"
    pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=2, freq="h"),
            "SWH": [1.0, 1.2],
            "Tp": [6.0, 7.0],
            "wind": [5.0, 6.0],
        }
    ).to_csv(csv, index=False)

    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    assert view._prepare_mapping() is True

    assert view.column_combos["timestamp"].currentText() == "time"
    assert view.column_combos["hs"].currentText() == "SWH"
    assert view.column_combos["tp"].currentText() == "Tp"
    assert view.column_combos["wind_speed"].currentText() == "wind"
    assert (
        view.column_combos["current_speed"].currentText()
        == view.NOT_AVAILABLE_LABEL
    )

    mapping = view._selected_column_map()
    assert mapping["timestamp"] == "time"
    assert mapping["hs"] == "SWH"
    assert mapping["current_speed"] == NOT_AVAILABLE
    window.close()


def test_import_missing_variable_is_marked_not_available(qapp, tmp_path):
    csv = tmp_path / "no_wind.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "hs": [1.0, 1.2],
            "tp": [6.0, 7.0],
        }
    ).to_csv(csv, index=False)

    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.series is not None
    assert view.series.wind_speed is None
    assert view.series.has_errors is False
    assert view.series.has_warnings is True
    assert view.preview_model.columnCount() == 3  # timestamp, hs, tp
    assert view.preview_model.rowCount() == 2
    window.close()


def _write_two_wave_columns(tmp_path):
    """CSV where the wave height column can be rebound to a second candidate."""
    csv = tmp_path / "rebind.csv"
    pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=3, freq="h"),
            "SWH": [1.0, 1.2, 1.4],
            "Hm0": [9.0, 9.5, 9.9],
            "Tp": [6.0, 6.5, 7.0],
            "wind": [5.0, 5.5, 6.0],
        }
    ).to_csv(csv, index=False)
    return csv


def test_import_rebinding_column_updates_preview(qapp, tmp_path):
    """Changing a combo after loading must re-map and refresh the preview."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()

    assert view.series.hs[0] == pytest.approx(1.0)
    assert view.preview_model.columnCount() == 4

    view.column_combos["hs"].setCurrentText("Hm0")  # no "Load" click needed

    assert view.series.hs[0] == pytest.approx(9.0)
    assert view.preview_model.data(view.preview_model.index(0, 1)) == "9.00"
    assert "with warnings" in view.status_label.text()
    window.close()


def test_import_not_available_updates_preview(qapp, tmp_path):
    """Marking wind as 'Not available' must drop its column and record a warning."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()
    assert view.preview_model.columnCount() == 4

    view.column_combos["wind_speed"].setCurrentText(view.NOT_AVAILABLE_LABEL)

    assert view.series.wind_speed is None
    assert view.preview_model.columnCount() == 3
    assert view.preview_model.field_names == ["hs", "tp"]
    assert view.series.has_warnings is True
    window.close()


def test_import_preview_shows_every_row(qapp, tmp_path):
    """The preview must not be capped: every sample of the file is available."""
    csv = tmp_path / "long.csv"
    n = 5000
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=n, freq="h"),
            "hs": np.linspace(0.5, 3.5, n),
            "tp": np.linspace(4.0, 12.0, n),
        }
    ).to_csv(csv, index=False)

    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.preview_model.rowCount() == n
    last = view.preview_model.rowCount() - 1
    assert view.preview_model.data(view.preview_model.index(last, 1)) == "3.50"
    window.close()


def test_import_preview_headers_name_the_source_column(qapp, tmp_path):
    """Each preview header states which CSV column the values come from."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()

    headers = [
        view.preview_model.headerData(column, Qt.Orientation.Horizontal)
        for column in range(view.preview_model.columnCount())
    ]
    assert headers == [
        "Timestamp [time]",
        "Hs (m) [SWH]",
        "Tp (s) [Tp]",
        "Wind (m/s) [wind]",
    ]

    # The bracket follows the binding, not the original suggestion.
    view.column_combos["hs"].setCurrentText("Hm0")
    assert (
        view.preview_model.headerData(1, Qt.Orientation.Horizontal) == "Hs (m) [Hm0]"
    )
    window.close()


def _section_total(view) -> int:
    """Sum of the preview column widths."""
    header = view.preview.horizontalHeader()
    return sum(
        header.sectionSize(column) for column in range(view.preview_model.columnCount())
    )


class _RecordingMenu:
    """Stands in for the context menu so a test never blocks on ``exec()``."""

    def __init__(self, opened: list) -> None:
        self._opened = opened

    def exec(self, position) -> None:
        self._opened.append(position)
        return None


def test_import_preview_columns_fill_the_visible_width(qapp, tmp_path):
    """The columns fill the visible width; a drag only moves those on its right."""
    window = MainWindow()
    # Shown so the pane resizes actually reach the view (as in the running app).
    window.show()
    qapp.processEvents()
    view = window.import_view
    view.preview.resize(900, 400)
    qapp.processEvents()
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()
    qapp.processEvents()

    header = view.preview.horizontalHeader()
    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
    assert header.stretchLastSection() is False

    viewport_width = view.preview.viewport().width()
    assert viewport_width > 0
    assert _section_total(view) == viewport_width  # no dead space, no scrollbar

    column_count = view.preview_model.columnCount()
    assert column_count == 4
    minimum = view._MIN_COLUMN_WIDTH

    def widths() -> list[int]:
        return [header.sectionSize(column) for column in range(column_count)]

    # Dragging a boundary moves the columns on its right only: the dragged column
    # keeps the width it was given, the columns on the left do not move at all and
    # the total stays the visible width.
    table_width = view.preview.width()
    before = widths()
    header.resizeSection(1, 320)

    after = widths()
    assert after[1] == 320  # the dragged column keeps its new width
    assert after[0] == before[0]  # the column on the left is untouched
    assert after[2] < before[2] and after[3] < before[3]  # the right ones give way
    assert after[2] + after[3] == before[2] + before[3] - (320 - before[1])
    assert _section_total(view) == viewport_width
    assert view.preview.width() == table_width  # the table itself did not change

    # The last column has no neighbour on its right, so it borrows from the others.
    last = header.sectionSize(column_count - 1)
    header.resizeSection(column_count - 1, last + 60)
    assert header.sectionSize(column_count - 1) == last + 60
    assert _section_total(view) == viewport_width

    # An over-wide drag stops once the right columns reach their minimum width.
    header.resizeSection(0, viewport_width)
    squeezed = widths()
    assert squeezed[0] < viewport_width
    assert all(width >= minimum for width in squeezed)
    assert _section_total(view) == viewport_width

    # A user-adjusted width survives a re-bind of another column.
    kept = widths()
    view.column_combos["hs"].setCurrentText("Hm0")
    assert widths() == kept
    assert _section_total(view) == viewport_width

    # Widening the pane stretches every column and still fills it exactly.
    view.preview.resize(viewport_width + 500, 400)
    qapp.processEvents()
    assert view.preview.viewport().width() > viewport_width
    assert _section_total(view) == view.preview.viewport().width()
    assert widths()[0] > squeezed[0]
    window.close()


def test_import_delete_from_row_number_column(qapp, tmp_path):
    """Right-clicking a row number offers the same delete menu as a cell."""
    window = MainWindow()
    window.show()
    qapp.processEvents()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()
    qapp.processEvents()

    header = view.preview.verticalHeader()
    assert header.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu

    # Record where the menu opens instead of showing (and blocking on) it.
    opened = []
    view._preview_menu = lambda: _RecordingMenu(opened)

    def right_click(position: QPoint) -> None:
        """Send what the window system sends for a right-button click."""
        event = QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, position, header.mapToGlobal(position)
        )
        qapp.sendEvent(header, event)

    assert header.sectionSize(2) > 0
    middle = header.sectionViewportPosition(2) + header.sectionSize(2) // 2
    right_click(QPoint(header.width() // 2, middle))

    assert view._selected_preview_rows() == [2]  # the clicked row number
    assert len(opened) == 1

    # A row that is already selected keeps the whole selection, so several rows can
    # be deleted from the row numbers just like from the cells.
    flags = (
        QItemSelectionModel.SelectionFlag.Select
        | QItemSelectionModel.SelectionFlag.Rows
    )
    view.preview.selectRow(0)
    view.preview.selectionModel().select(view.preview_model.index(2, 0), flags)
    assert view._selected_preview_rows() == [0, 2]

    right_click(QPoint(header.width() // 2, middle))
    assert view._selected_preview_rows() == [0, 2]

    # Right-clicking the empty space below the last row keeps the selection and
    # still opens the menu.
    bottom = header.sectionViewportPosition(2) + header.sectionSize(2)
    assert bottom < header.height()
    right_click(QPoint(header.width() // 2, header.height() - 2))
    assert view._selected_preview_rows() == [0, 2]
    assert len(opened) == 3

    view._delete_selected_rows()
    assert view.preview_model.rowCount() == 1
    assert "2 row(s) deleted" in view.status_label.text()
    window.close()


def test_import_column_statistics_follow_the_selected_column(qapp, tmp_path):
    """Clicking a cell or a heading summarises that column beside the preview."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()
    qapp.processEvents()

    # Nothing is selected yet, so the panel keeps out of the way.
    assert view.stats_group.isVisibleTo(view) is False
    assert view.stats_name_label.text() == ""

    # A heading click picks its column: name + unit, then the four numbers.
    view.preview.horizontalHeader().sectionClicked.emit(1)
    assert view.stats_group.isVisibleTo(view) is True
    assert view.stats_name_label.text() == "Hs (m)"
    assert view.stats_value_labels["maximum"].text() == "1.40"
    assert view.stats_value_labels["minimum"].text() == "1.00"
    assert view.stats_value_labels["mean"].text() == "1.20"
    assert view.stats_value_labels["std"].text() == f"{np.std([1.0, 1.2, 1.4]):.2f}"

    # A click on a cell in another column moves the panel with it.
    view.preview.clicked.emit(view.preview_model.index(0, 2))
    assert view.stats_name_label.text() == "Tp (s)"
    assert view.stats_value_labels["maximum"].text() == "7.00"
    assert view.stats_value_labels["minimum"].text() == "6.00"
    assert view.stats_value_labels["mean"].text() == "6.50"
    assert view.stats_value_labels["std"].text() == f"{np.std([6.0, 6.5, 7.0]):.2f}"

    # The time axis has a name but no numbers: a date is not a measured quantity.
    view.preview.horizontalHeader().sectionClicked.emit(0)
    assert view.stats_name_label.text() == "Timestamp"
    assert [
        view.stats_value_labels[key].text() for key, _caption in view._STAT_ROWS
    ] == ["-", "-", "-", "-"]

    # The numbers follow the record on screen: binding another source column
    # refreshes them without a new selection.
    view.preview.horizontalHeader().sectionClicked.emit(1)
    view.column_combos["hs"].setCurrentText("Hm0")
    assert view.stats_name_label.text() == "Hs (m)"  # same quantity, new source
    assert view.stats_value_labels["maximum"].text() == "9.90"
    assert view.stats_value_labels["mean"].text() == "9.47"
    # The source column is a tooltip, the name stays the quantity and its unit.
    assert view.stats_name_label.toolTip() == "Hs (m) [Hm0]"

    # Nothing on screen: the panel is gone with the record.
    view.set_series(None)
    assert view.stats_group.isVisibleTo(view) is False
    assert view.stats_name_label.text() == ""
    window.close()


def test_import_delete_selected_rows(qapp, tmp_path):
    """Right-click deletion drops the sample from the series, not from the file."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()
    original = list(view.series.timestamps)
    assert view.preview_model.rowCount() == 3

    view.preview.selectRow(1)
    menu = view._preview_menu()
    delete = menu.actions()[0]
    assert delete.isEnabled() is True
    assert "1" in delete.text()
    delete.trigger()

    assert view.preview_model.rowCount() == 2
    assert len(view.series) == 2
    assert list(view.series.timestamps) == [original[0], original[2]]
    assert "1 row(s) deleted" in view.status_label.text()
    # The CSV on disk is untouched.
    assert len(pd.read_csv(_write_two_wave_columns(tmp_path))) == 3

    # Deleting survives re-binding another column (same rows stay excluded).
    view.column_combos["hs"].setCurrentText("Hm0")
    assert view.preview_model.rowCount() == 2
    np.testing.assert_allclose(view.series.hs, [9.0, 9.9])
    window.close()


def test_import_restore_deleted_rows(qapp, tmp_path):
    """The context menu can undo every deletion."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()

    view.preview.selectRow(0)
    view._delete_selected_rows()
    assert view.preview_model.rowCount() == 2

    restore = view._preview_menu().actions()[1]
    assert restore.isEnabled() is True
    restore.trigger()

    assert view._excluded_rows == set()
    assert view.preview_model.rowCount() == 3
    assert view.status_label.text().count("deleted") == 0
    window.close()


def test_import_delete_keeps_at_least_one_row(qapp, tmp_path):
    """Selecting everything is refused instead of emptying the series."""
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(_write_two_wave_columns(tmp_path)))
    view._load()

    view.preview.selectAll()
    view._delete_selected_rows()

    assert view.preview_model.rowCount() == 3
    assert "nothing was deleted" in view.status_label.text()
    window.close()


def test_import_save_edited_table(qapp, tmp_path, monkeypatch):
    """Saving writes the edited table: renamed columns, deleted rows left out."""
    csv = tmp_path / "native.csv"
    pd.DataFrame(
        {
            "DATE": pd.date_range("2020-01-01", periods=4, freq="h"),
            "VWH$": [1.0, 1.2, 1.4, 1.6],
            "VTPK": [6.0, 6.5, 7.0, 7.5],
            "WSPD": [5.0, 5.5, 6.0, 6.5],
            "VCAR": [0.1, 0.2, 0.3, 0.4],
        }
    ).to_csv(csv, index=False)

    window = MainWindow()
    view = window.import_view
    assert window.save_data_action.isEnabled() is False
    assert view._save_table() is None  # nothing loaded: nothing is written
    assert "Load a metocean file" in view.status_label.text()

    view.path_edit.setText(str(csv))
    view._load()
    assert window.save_data_action.isEnabled() is True

    # The dialog opens beside the imported file, under "<file>_rd.csv".
    suggested = view._default_save_path()
    assert suggested == tmp_path / "native_rd.csv"

    # Delete a sample, then save to the proposed place with the menu item.
    view.preview.selectRow(1)
    view._delete_selected_rows()
    assert view.preview_model.rowCount() == 3

    asked: dict[str, str] = {}

    def fake_save_dialog(parent, caption, path, filters):
        asked.update(caption=caption, suggested=path, filters=filters)
        return str(suggested), "CSV files (*.csv)"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_save_dialog))
    window.save_data_action.trigger()  # *Metocean data > Save Metocean data*

    assert suggested.is_file()
    assert asked["suggested"] == str(suggested)
    assert "*.csv" in asked["filters"]
    assert "Saved 3 row(s) to native_rd.csv" in view.status_label.text()

    written = pd.read_csv(suggested)
    assert list(written.columns) == [
        "timestamp",
        "Hs",
        "Tp",
        "Windspeed",
        "Current",
    ]
    np.testing.assert_allclose(written["Hs"], [1.0, 1.4, 1.6])
    np.testing.assert_allclose(written["Current"], [0.1, 0.3, 0.4])
    first = pd.Timestamp(written["timestamp"].iloc[0])
    assert first == pd.Timestamp("2020-01-01 00:00")

    # The imported file is untouched, and the written one imports again. The deleted
    # sample really is gone, so the reloaded file reports the resulting time gap
    # instead of silently shifting the remaining timestamps.
    assert len(pd.read_csv(csv)) == 4
    view.path_edit.setText(str(suggested))
    view._load()
    assert view.preview_model.rowCount() == 3
    assert view.column_combos["hs"].currentText() == "Hs"
    assert any("gap" in issue.message.lower() for issue in view.series.issues)
    window.close()


def test_import_save_is_cancellable_and_reports_errors(qapp, tmp_path, monkeypatch):
    """Cancelling writes nothing; an unwritable target is reported, not raised."""
    csv = _write_two_wave_columns(tmp_path)
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *args: ("", ""))
    )
    assert view._save_table() is None
    assert [path.name for path in tmp_path.iterdir()] == ["rebind.csv"]

    unreachable = tmp_path / "missing-dir" / "out.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *args: (str(unreachable), "")),
    )
    errors: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda *args: errors.append(args[2]))
    )
    assert view._save_table() is None
    assert errors and "Unable to write" in errors[0]
    assert unreachable.is_file() is False
    window.close()


def _write_two_months(tmp_path):
    """Two hourly samples in January and two in July, for the analysis tab."""
    csv = tmp_path / "seasons.csv"
    pd.DataFrame(
        {
            "timestamp": pd.to_datetime(
                [
                    "2020-01-01 00:00",
                    "2020-01-01 01:00",
                    "2020-07-01 00:00",
                    "2020-07-01 01:00",
                ]
            ),
            "hs": [1.0, 3.0, 2.0, 4.0],
            "tp": [6.0, 7.0, 6.0, 7.0],
            "wind": [5.0, 15.0, 10.0, 20.0],
            "current": [0.1, 0.3, 0.2, 0.4],
        }
    ).to_csv(csv, index=False)
    return csv


def _load_two_months(window, tmp_path):
    """Import the two-month file and return the analysis view."""
    window.import_view.path_edit.setText(str(_write_two_months(tmp_path)))
    window.import_view._load()
    return window.exceedance_view


def _swatch_color(box) -> str:
    """Colour of the square a legend check box shows in front of its curve name."""
    icon = box.icon()
    assert icon.isNull() is False, box.text()
    image = icon.pixmap(SWATCH_SIZE, SWATCH_SIZE).toImage()
    return image.pixelColor(SWATCH_SIZE // 2, SWATCH_SIZE // 2).name()


def test_exceedance_tab_starts_empty(qapp):
    window = MainWindow()
    view = window.exceedance_view
    assert view.series is None
    assert view.field_combo.count() == 0
    assert view.table_model.rowCount() == 0
    assert "Load a metocean file" in view.summary_label.text()
    # The month picker is gone: the table now spans every month by itself.
    assert not hasattr(view, "month_combo")
    # Nothing to choose from and nothing to step before a file is loaded.
    assert view.field_combo.isEnabled() is False
    assert view.step_spin.isEnabled() is False
    window.close()


def test_exceedance_tab_offers_only_the_variables_of_the_file(qapp, tmp_path):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)

    assert [view.field_combo.itemText(i) for i in range(view.field_combo.count())] == [
        "Hs (m)",
        "Windspeed (m/s)",
        "Current (m/s)",
    ]
    assert [view.field_combo.itemData(i) for i in range(view.field_combo.count())] == [
        "hs",
        "wind_speed",
        "current_speed",
    ]
    assert view.field_combo.currentData() == "hs"  # Hs first, as in the preview

    # A file without current offers two variables only.
    csv = tmp_path / "no_current.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "Hs": [1.0, 2.0],
            "Windspeed": [5.0, 6.0],
        }
    ).to_csv(csv, index=False)
    window.import_view.path_edit.setText(str(csv))
    window.import_view._load()

    assert [view.field_combo.itemText(i) for i in range(view.field_combo.count())] == [
        "Hs (m)",
        "Windspeed (m/s)",
    ]
    assert view.field_combo.currentData() == "hs"  # the choice is kept
    window.close()


def _cell(view, row, column):
    """Displayed text of an exceedance cell, as the table shows it."""
    model = view.table_model
    return model.data(model.index(row, column))


def _header(view, column):
    """Header text of an exceedance column."""
    return view.table_model.headerData(column, Qt.Orientation.Horizontal)


def _caption(view):
    """Caption the header draws once over the two bound columns."""
    return view.table_model.headerData(
        LOWER_COLUMN, Qt.Orientation.Horizontal, RANGE_HEADER_ROLE
    )


def _month_headers(view):
    """Header text of the twelve month columns."""
    return [
        _header(view, column)
        for column in range(FIRST_MONTH_COLUMN, LAST_MONTH_COLUMN + 1)
    ]



def test_exceedance_step_starts_at_the_default_of_the_variable(qapp, tmp_path):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)

    assert view.field_combo.isEnabled() is True
    assert view.step_spin.isEnabled() is True
    assert view.step_spin.value() == pytest.approx(0.25)  # Hs
    assert view.step_label.text() == "Range step (m):"

    # Each variable brings its own default, and its own unit in the label.
    view.field_combo.setCurrentIndex(view.field_combo.findData("wind_speed"))
    assert view.step_spin.value() == pytest.approx(0.5)
    assert view.step_label.text() == "Range step (m/s):"
    view.field_combo.setCurrentIndex(view.field_combo.findData("current_speed"))
    assert view.step_spin.value() == pytest.approx(0.5)

    # A typed step is used as-is: 1 m over a 4 m maximum gives 5 ranges.
    view.field_combo.setCurrentIndex(view.field_combo.findData("hs"))
    view.step_spin.setValue(1.0)
    assert view.analysis.step == pytest.approx(1.0)
    assert view.table_model.rowCount() == 5  # 0-1 ... 4-5
    assert _cell(view, 0, LOWER_COLUMN) == "0"
    assert _cell(view, 0, UPPER_COLUMN) == "1"

    # Re-analysing the same variable (a re-binding, a deleted row) keeps the step.
    window.import_view.preview.selectRow(0)  # the 1.0 m January sample
    window.import_view._delete_selected_rows()
    assert view.step_spin.value() == pytest.approx(1.0)
    assert view.table_model.rowCount() == 5  # still 0-1 ... 4-5
    # 3-4 now holds all of January.
    assert _cell(view, 3, FIRST_MONTH_COLUMN) == "100.00"
    window.close()




def test_exceedance_table_has_a_column_per_month_plus_the_year(qapp, tmp_path):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)

    analysis = view.analysis
    assert analysis is not None
    assert analysis.field_name == "hs"
    assert analysis.step == 0.25
    assert analysis.sample_count == 4  # January and July
    assert analysis.maximum == 4.0
    assert view.table_model.columnCount() == 15  # 2 bounds + 12 months + year
    assert view.table_model.rowCount() == analysis.band_count == 17

    # The two bound columns share one caption instead of a "range" header.
    assert _header(view, LOWER_COLUMN) == ""
    assert _header(view, UPPER_COLUMN) == ""
    assert _caption(view) == "Hs (m)"
    assert _month_headers(view) == [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    assert _header(view, YEAR_COLUMN) == "Year"

    january = FIRST_MONTH_COLUMN
    february = FIRST_MONTH_COLUMN + 1
    july = FIRST_MONTH_COLUMN + 6
    assert (_cell(view, 0, LOWER_COLUMN), _cell(view, 0, UPPER_COLUMN)) == (
        "0",
        "0.25",
    )
    assert (_cell(view, 1, LOWER_COLUMN), _cell(view, 1, UPPER_COLUMN)) == (
        "0.25",
        "0.5",
    )
    assert (_cell(view, 16, LOWER_COLUMN), _cell(view, 16, UPPER_COLUMN)) == (
        "4",
        "4.25",
    )  # the last range holds the maximum
    # January holds 1.0 and 3.0 m, July 2.0 and 4.0 m: 50 % in each of their ranges.
    assert _cell(view, 4, january) == "50.00"  # 1-1.25, January
    assert _cell(view, 12, january) == "50.00"  # 3-3.25, January
    assert _cell(view, 8, july) == "50.00"  # 2-2.25, July
    assert _cell(view, 16, july) == "50.00"  # 4-4.25, July
    # A month without samples says so instead of claiming 0 %.
    assert _cell(view, 4, february) == "-"
    # The year column mixes both months: a quarter in each of the four ranges.
    assert _cell(view, 4, YEAR_COLUMN) == "25.00"
    assert _cell(view, 0, YEAR_COLUMN) == "0.00"

    assert view.table_model.value_at(4, january) == 50.0
    assert view.table_model.value_at(4, february) is None  # February has no sample
    assert view.table_model.value_at(4, LOWER_COLUMN) == 1.0
    assert view.table_model.value_at(4, UPPER_COLUMN) == 1.25
    assert "4 sample(s)" in view.summary_label.text()
    assert "ranges of 0.25 m" in view.summary_label.text()
    window.close()


def test_exceedance_cells_are_centred_and_the_year_is_bold(qapp, tmp_path):
    """Every number sits in the middle of its cell; the year column is bold."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    model = view.table_model
    centred = int(Qt.AlignmentFlag.AlignCenter)

    for column in (LOWER_COLUMN, UPPER_COLUMN, FIRST_MONTH_COLUMN, YEAR_COLUMN):
        index = model.index(4, column)
        assert model.data(index, Qt.ItemDataRole.TextAlignmentRole) == centred
    assert model.data(
        model.index(4, YEAR_COLUMN), Qt.ItemDataRole.FontRole
    ).bold() is True
    # The months keep the normal weight: only the year column stands out.
    month_font = model.data(
        model.index(4, FIRST_MONTH_COLUMN), Qt.ItemDataRole.FontRole
    )
    assert month_font is None
    window.close()



def test_exceedance_year_column_is_set_apart(qapp, tmp_path):
    """A strong rule closes the months, and the caption spans the two bounds."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)

    assert isinstance(view.header, BoundHeader)
    assert view.header.model() is view.table_model
    assert isinstance(
        view.table.itemDelegateForColumn(YEAR_COLUMN), YearDividerDelegate
    )
    # The other columns keep the plain delegate, so the rule stops at the months.
    assert not isinstance(
        view.table.itemDelegateForColumn(FIRST_MONTH_COLUMN), YearDividerDelegate
    )
    # The two bound columns are wide enough for the caption drawn over both.
    bounds = view.header.sectionSize(LOWER_COLUMN) + view.header.sectionSize(
        UPPER_COLUMN
    )
    caption = QFontMetrics(view.header.font()).horizontalAdvance(_caption(view))
    assert bounds >= caption
    # The months share the rest of the width instead of the bounds collapsing.
    assert view.header.sectionResizeMode(FIRST_MONTH_COLUMN) == (
        QHeaderView.ResizeMode.Stretch
    )
    window.close()



def test_exceedance_follows_row_deletion(qapp, tmp_path):
    """The tab analyses the edited series, so a deleted sample disappears."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    assert view.analysis.sample_count == 4

    window.import_view.preview.selectRow(3)  # the 4.0 m July sample
    window.import_view._delete_selected_rows()

    assert view.analysis.sample_count == 3
    assert view.analysis.maximum == 3.0
    assert view.table_model.rowCount() == 13  # 0-0.25 ... 3-3.25
    # July keeps its 2.0 m sample only: all of July now sits in 2-2.25.
    assert _cell(view, 8, FIRST_MONTH_COLUMN + 6) == "100.00"
    # The 3.0 m January sample closes the table: a third of the year.
    assert _cell(view, 12, YEAR_COLUMN) == "33.33"
    window.close()



def test_exceedance_tab_clears_when_the_series_goes_away(qapp, tmp_path):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    assert view.field_combo.count() == 3

    view.set_series(None)
    assert view.series is None
    assert view.analysis is None
    assert view.field_combo.count() == 0
    assert view.table_model.rowCount() == 0
    assert "Load a metocean file" in view.summary_label.text()
    assert view.field_combo.isEnabled() is False
    assert view.step_spin.isEnabled() is False
    window.close()


def _pick(field, month, day):
    """Pick a day the way the popup does: on the field's own calendar."""
    popup = field.open_popup()
    popup.calendar.clicked.emit(QDate(PERIOD_YEAR, month, day))
    return popup


def test_exceedance_period_starts_as_the_whole_year(qapp, tmp_path):
    """*Begin* and *End* open on 1 January / 31 December, both grey without data."""
    window = MainWindow()
    view = window.exceedance_view
    assert view.period.begin_label.text() == "Begin:"
    assert view.period.end_label.text() == "End:"
    assert view.period.begin_edit.text() == "1 Jan"
    assert view.period.end_edit.text() == "31 Dec"
    assert view.period.month_day() == ((1, 1), (12, 31))
    assert view.period.isEnabled() is False

    _load_two_months(window, tmp_path)
    assert view.period.isEnabled() is True
    assert view.period.begin_edit.isEnabled() is True
    assert view.period.end_edit.isEnabled() is True
    # The whole year is the default, so the table is the whole record - and the
    # export proposes a name that says which days it holds.
    assert view.analysis.is_full_year is True
    assert view.analysis.sample_count == 4
    assert "of every year" not in view.summary_label.text()
    assert view._default_export_path().name == "hs_exceedance_1Jan-31Dec.csv"
    window.close()


def test_exceedance_period_narrows_the_table_to_those_days(qapp, tmp_path, monkeypatch):
    """A period keeps the samples of *every* year whose date falls inside it."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    july = FIRST_MONTH_COLUMN + 6
    assert view.analysis.sample_count == 4

    popup = _pick(view.period.end_edit, 1, 15)
    assert popup.isVisible() is False  # a picked day closes the calendar
    assert view.period.month_day() == ((1, 1), (1, 15))
    assert view.period.end_edit.text() == "15 Jan"
    # July lies outside the period now: its samples are gone, not shown as 0 %.
    assert view.analysis.sample_count == 2
    assert view.analysis.maximum == 3.0
    assert view.analysis.is_full_year is False
    assert _cell(view, 8, july) == "-"
    assert "from 1 January to 15 January of every year" in view.summary_label.text()
    # The proposed file name carries the days as well.
    assert view._default_export_path().name == "hs_exceedance_1Jan-15Jan.csv"

    # The export says which days it holds: the file carries no date of its own.
    target = tmp_path / "january.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *args: (str(target), "CSV files (*.csv)")),
    )
    messages = []
    view.statusMessage.connect(messages.append)
    assert view._export_table() == target
    assert messages == [
        f"Exported 13 range(s) (1 January to 15 January) to {target.name}."
    ]

    _pick(view.period.end_edit, 12, 31)  # and back to the whole record
    assert view.analysis.sample_count == 4
    assert _cell(view, 8, july) == "50.00"
    window.close()


def test_exceedance_begin_never_runs_past_the_end(qapp, tmp_path):
    """A begin placed after the end becomes that end: exactly one day."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    _pick(view.period.end_edit, 1, 15)

    popup = _pick(view.period.begin_edit, 8, 1)
    # The calendar follows the clamp, so the two ends agree on screen too.
    assert popup.calendar.selectedDate() == QDate(PERIOD_YEAR, 1, 15)
    assert view.period.month_day() == ((1, 15), (1, 15))
    assert view.period.begin_edit.text() == "15 Jan"
    # No sample falls on that day, which is said instead of being drawn empty.
    assert view.analysis.sample_count == 0
    assert view.table_model.rowCount() == 0
    assert "no valid samples on 15 January of every year" in (
        view.summary_label.text()
    )

    # The same when the end is pulled in front of the begin.
    _pick(view.period.end_edit, 7, 31)
    assert view.period.begin_edit.month_day() == (1, 15)  # the clamp stays put
    assert view.analysis.sample_count == 2  # the two July samples
    _pick(view.period.end_edit, 1, 10)
    assert view.period.month_day() == ((1, 10), (1, 10))
    window.close()


def test_the_period_calendar_shows_no_year(qapp):
    """The calendar offers months and days only - no year is printed or reachable."""
    field = MonthDayField()
    popup = field.open_popup()
    calendar = popup.calendar
    # Qt prints the year in the navigation bar only, and that bar is gone.
    assert calendar.isNavigationBarVisible() is False
    assert popup.month_label.text() == "January"
    assert calendar.selectedDate() == QDate(PERIOD_YEAR, 1, 1)

    # December -> January wraps instead of running into the next year.
    popup.set_month_day((12, 24))
    assert popup.month_label.text() == "December"
    popup.next_button.click()
    assert (calendar.shown_month(), popup.month_label.text()) == (1, "January")
    popup.previous_button.click()
    assert (calendar.shown_month(), popup.month_label.text()) == (12, "December")

    # A page the keyboard pushed into another year comes back to the reference one.
    calendar.setCurrentPage(PERIOD_YEAR + 1, 6)
    assert calendar.yearShown() == PERIOD_YEAR
    assert calendar.shown_month() == 6
    popup.close()
    field.close()
    field.deleteLater()
    qapp.processEvents()


def test_the_period_survives_another_record(qapp, tmp_path):
    """A deleted row re-reads the same days of the year, not the whole year."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    _pick(view.period.end_edit, 1, 15)

    window.import_view.preview.selectRow(3)  # the 4.0 m July sample
    window.import_view._delete_selected_rows()

    assert view.period.month_day() == ((1, 1), (1, 15))
    assert view.analysis.is_full_year is False
    assert view.analysis.sample_count == 2  # the two January samples
    window.close()


def test_the_exceedance_graph_names_a_narrow_period(qapp, tmp_path):
    """A graph of a few days cannot look like the graph of the whole record."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    assert dialog.chart.title().startswith("Hs: share of the samples")
    assert "1 January to" not in dialog.windowTitle()

    _pick(view.period.end_edit, 1, 15)
    assert dialog.windowTitle() == (
        "Exceedance graph - Hs (m) - 1 January to 15 January"
    )
    assert "1 January to 15 January, in every year" in dialog.chart.title()
    dialog.close()
    window.close()


def test_exceedance_model_handles_a_dirty_sentinel_value(qapp):
    """A 10 000 m/s "missing" code means 20 000 ranges: the model stays lazy."""
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
        hs=np.array([1.0, 2.0, 3.0]),
        tp=None,
        wind_speed=None,
        current_speed=np.array([0.1, 0.2, 10000.0]),
    )
    table = monthly_exceedance(series, "current_speed")
    assert table.step == 0.5  # the current default
    model = ExceedanceTableModel(table)
    assert model.rowCount() == 20001  # 0 .. 10 000.5 by 0.5, computed on demand
    assert model.columnCount() == 15
    assert model.data(model.index(0, LOWER_COLUMN)) == "0"
    assert model.data(model.index(0, UPPER_COLUMN)) == "0.5"
    assert model.data(model.index(0, FIRST_MONTH_COLUMN)) == "66.67"  # 2 of 3
    assert model.data(model.index(20000, FIRST_MONTH_COLUMN)) == "33.33"  # sentinel
    assert model.headerData(
        0, Qt.Orientation.Horizontal, RANGE_HEADER_ROLE
    ) == "Current (m/s)"

    model.set_table(None)
    assert model.rowCount() == 0
    assert model.columnCount() == 0
    assert model.value_at(0, 0) is None


def test_exceedance_export_and_graph_buttons_need_a_table(qapp, tmp_path):
    """Both buttons act on the table, so they stay grey until there is one."""
    window = MainWindow()
    view = window.exceedance_view
    assert view.export_button.text() == "Export table as..."
    assert view.chart_button.text() == "Show graph"
    assert view.export_button.isEnabled() is False
    assert view.chart_button.isEnabled() is False
    # Called anyway (a keyboard shortcut, say), they do nothing: no file dialog, no
    # empty graph window.
    assert view._export_table() is None
    assert view._show_chart() is None

    _load_two_months(window, tmp_path)
    assert view.export_button.isEnabled() is True
    assert view.chart_button.isEnabled() is True

    view.set_series(None)  # nothing left to act on
    assert view.export_button.isEnabled() is False
    assert view.chart_button.isEnabled() is False
    window.close()


def test_exceedance_export_writes_the_table_as_csv(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    messages = []
    view.statusMessage.connect(messages.append)

    target = tmp_path / "hs_exceedance.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(target), "CSV files (*.csv)"),
    )
    assert view._export_table() == target
    assert target.is_file()

    frame = pd.read_csv(target)
    assert len(frame) == view.table_model.rowCount()  # one row per range
    assert list(frame.columns) == [
        "Hs (m) lower",
        "Hs (m) upper",
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
        "Year",
    ]
    # The numbers written are the ones on screen: 1.0 m and 3.0 m in January,
    # 2.0 m and 4.0 m in July, on the 0.25 m grid.
    assert frame["Hs (m) lower"].tolist()[:3] == [0.0, 0.25, 0.5]
    assert frame["January"].tolist()[:6] == [0.0, 0.0, 0.0, 0.0, 50.0, 0.0]
    assert frame["July"].tolist()[8:10] == [50.0, 0.0]  # 2-2.25 then 2.25-2.5
    assert frame["March"].isna().all()  # a month without samples stays empty
    assert frame["Year"].tolist()[:6] == [0.0, 0.0, 0.0, 0.0, 25.0, 0.0]

    # The window's status bar says what was written, and the next dialog opens in
    # the folder just used.
    assert messages == [
        f"Exported {frame.shape[0]} range(s) to {target.name}."
    ]
    assert view._export_dir == target.parent
    window.close()


def test_exceedance_export_is_cancellable(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    before = sorted(path.name for path in tmp_path.iterdir())
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args, **kwargs: ("", "")
    )
    assert view._export_table() is None
    assert sorted(path.name for path in tmp_path.iterdir()) == before
    window.close()


def test_exceedance_graph_has_one_curve_per_month_and_a_stronger_year_curve(
    qapp, tmp_path
):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    try:
        assert dialog is not None
        # Qt's own legend cannot hold controls: the check boxes under the graph
        # replace it and name every curve, the year included.
        assert dialog.chart.legend().isVisible() is False
        assert list(dialog.checkboxes) == ["January", "July", "Year"]
        assert all(box.isChecked() for box in dialog.checkboxes.values())
        assert all(series.isVisible() for series in dialog.chart.series())
        # Each box shows a swatch of its curve's colour; the year box is the bold one.
        assert dialog.checkboxes["January"].text() == "January"
        assert _swatch_color(dialog.checkboxes["January"]) == MONTH_COLORS[0]
        assert _swatch_color(dialog.checkboxes["July"]) == MONTH_COLORS[6]
        assert _swatch_color(dialog.year_check) == YEAR_COLOR
        assert dialog.year_check.font().bold() is True
        assert dialog.checkboxes["July"].font().bold() is False
        # January and July hold samples; the other months have no curve at all.
        assert [series.name() for series in dialog.month_series] == ["January", "July"]
        assert [series.name() for series in dialog.chart.series()] == [
            "January",
            "July",
            "Year",
        ]
        # One colour per month, and the year stands out: near-black and thicker.
        colors = [series.pen().color().name() for series in dialog.month_series]
        assert len(set(colors)) == 2
        assert dialog.year_series.pen().color().name() == YEAR_COLOR
        assert [series.pen().widthF() for series in dialog.month_series] == [
            MONTH_LINE_WIDTH,
            MONTH_LINE_WIDTH,
        ]
        assert dialog.year_series.pen().widthF() == YEAR_LINE_WIDTH
        assert YEAR_LINE_WIDTH > MONTH_LINE_WIDTH

        # x axis: the value of the range bounds; y axis: the share exceeded.
        assert dialog.axis_x.titleText() == "Hs (m)"
        assert dialog.axis_x.min() == 0.0
        # The axis ends on the top bound of the table, and the ticks are placed by the
        # range step itself, anchored on 0 - no rounded-out span means no grid line
        # that no row reaches.
        right = float(view.analysis.edges[-1])
        assert dialog.axis_x.max() == pytest.approx(right)
        assert dialog.axis_x.tickType() == QValueAxis.TickType.TicksDynamic
        assert dialog.axis_x.tickAnchor() == 0.0
        factor = dialog.axis_x.tickInterval() / view.analysis.step
        assert factor == pytest.approx(round(factor))
        assert round(factor) in X_TICK_FACTORS
        # The labels really fit: this many of them, each with its gap, inside the room.
        labels = int(right // dialog.axis_x.tickInterval()) + 1
        room = dialog._x_axis_room()
        width = dialog._x_label_width(view.analysis.step, right) + X_LABEL_GAP
        assert labels * width <= room + 1
        assert dialog.axis_y.titleText() == "Exceedance (%)"
        assert (dialog.axis_y.min(), dialog.axis_y.max()) == (0.0, 100.0)
        # A grid line every 10 % instead of every 20 %.
        assert dialog.axis_y.tickCount() == Y_AXIS_TICK_COUNT == 11

        # One point per range, plus the top edge, where nothing is exceeded.
        points = [(point.x(), point.y()) for point in dialog.year_series.points()]
        assert len(points) == view.analysis.band_count + 1
        np.testing.assert_allclose(
            [percent for _value, percent in points[:-1]],
            view.analysis.year_exceedance(),
        )
        assert points[0][1] == pytest.approx(100.0)  # every sample is above 0 m
        assert points[-1] == (pytest.approx(view.analysis.edges[-1]), 0.0)

        # The month curves are the table rows read from the top down.
        np.testing.assert_allclose(
            [point.y() for point in dialog.month_series[0].points()[:-1]],
            view.analysis.month_exceedance()[0],
        )

        # Pressing the button again re-uses the one window.
        assert view._show_chart() is dialog
    finally:
        dialog.close()
        window.close()


def test_the_graph_follows_the_table_and_closes_with_the_data(qapp, tmp_path):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    assert dialog.year_series.count() == view.analysis.band_count + 1

    # A coarser step re-draws the open window instead of leaving it on the old grid.
    view.step_spin.setValue(1.0)
    assert view.analysis.band_count == 5
    assert dialog.table is view.analysis
    assert dialog.year_series.count() == 6  # five ranges + the closing point
    assert dialog.axis_x.max() == pytest.approx(5.0)

    # The variable brings its own label and unit, on the graph too.
    view.field_combo.setCurrentIndex(view.field_combo.findData("wind_speed"))
    assert dialog.axis_x.titleText() == "Windspeed (m/s)"
    assert dialog.chart.title().startswith("Windspeed")

    # Without data the graph is closed rather than left showing stale curves.
    assert dialog.isVisible() is True
    view.set_series(None)
    assert dialog.isVisible() is False
    window.close()


def test_the_x_tick_labels_thin_out_in_whole_ranges():
    """Labels fall back to every 2nd, 5th, 10th ... bound, never to a fraction."""
    # 0 ... 5.25 by 0.25 is 22 labels; 40 px each plus the gap needs 1408 px.
    assert choose_x_tick_factor(0.25, 5.25, 1408.0, 40.0) == 1
    # In a normal window only every 2nd bound fits (11 labels)...
    assert choose_x_tick_factor(0.25, 5.25, 820.0, 40.0) == 2
    # ...and in a third of one, every 10th (3 labels).
    assert choose_x_tick_factor(0.25, 5.25, 300.0, 40.0) == 10
    # A 10 000 m/s sentinel at a 0.5 m/s step is tens of thousands of bounds: the
    # labels go up the ladder by decades instead of dropping below the step.
    assert choose_x_tick_factor(0.5, 10000.5, 820.0, 40.0) == 2000
    # A step that makes no sense is left alone (the axis range stands in for it).
    assert choose_x_tick_factor(0.0, 5.0, 820.0, 40.0) == 1


def test_the_x_grid_follows_the_range_step(qapp, tmp_path):
    """The ticks sit on the bounds of the table, and the step stays visible."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    try:
        step = view.analysis.step
        interval = dialog.axis_x.tickInterval()
        assert interval >= step - 1e-9
        assert interval / step == pytest.approx(round(interval / step))
        # Without room for a label on every bound, the bounds in between keep a minor
        # grid line: the grid is still the step the user chose.
        if interval == pytest.approx(step):
            assert dialog.axis_x.minorTickCount() == 0
        else:
            assert dialog.axis_x.minorTickCount() == round(interval / step) - 1

        # Another step re-grids the open window at once.
        view.step_spin.setValue(1.0)
        factor = dialog.axis_x.tickInterval() / view.analysis.step
        assert factor == pytest.approx(round(factor))
        assert dialog.axis_x.tickInterval() == pytest.approx(
            view.analysis.step * round(factor)
        )

        # A wider window never needs fewer labels than a narrower one.
        before = dialog.axis_x.tickInterval()
        dialog.resize(1600, 700)
        qapp.processEvents()
        assert dialog.axis_x.tickInterval() <= before + 1e-9
    finally:
        dialog.close()
        window.close()


def test_the_graph_keeps_a_huge_table_readable(qapp):
    """20 001 bounds: the labels thin out and the minor grid lines are switched off."""
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
        hs=np.array([1.0, 2.0, 3.0]),
        tp=None,
        wind_speed=None,
        current_speed=np.array([0.1, 0.2, 10000.0]),
    )
    window = MainWindow()
    view = window.exceedance_view
    view.set_series(series)
    view.field_combo.setCurrentIndex(view.field_combo.findData("current_speed"))
    assert view.analysis.band_count == 20001
    dialog = view._show_chart()
    try:
        interval = dialog.axis_x.tickInterval()
        assert interval >= view.analysis.step
        assert interval / view.analysis.step == pytest.approx(
            round(interval / view.analysis.step)
        )
        # One grid line per bound would be solid grey here.
        assert dialog.axis_x.minorTickCount() == 0
        # ...and the labels stay countable.
        labels = int(dialog.axis_x.max() // interval) + 1
        assert labels <= 20
    finally:
        dialog.close()
        window.close()


def test_the_graph_offers_a_linear_and_a_logarithmic_y_axis(qapp, tmp_path):
    """The scale choice sits under the graph and starts on the linear axis."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    try:
        assert dialog.linear_button.text() == "Linear"
        assert dialog.log_button.text() == "Logarithmic"
        # Linear by default: 0-100 % with a grid line every 10 %.
        assert dialog.linear_button.isChecked() is True
        assert dialog.log_button.isChecked() is False
        assert dialog.axis_y.isVisible() is True
        assert dialog.axis_y_log.isVisible() is False
        assert (dialog.axis_y.min(), dialog.axis_y.max()) == (0.0, 100.0)
        assert dialog.axis_y.tickCount() == Y_AXIS_TICK_COUNT
        # The log axis is prepared but not used, and the curves close on 0 %.
        assert dialog.axis_y_log.base() == 10.0
        assert dialog.axis_y_log.titleText() == "Exceedance (%)"
        assert dialog.year_series.attachedAxes() == [dialog.axis_x, dialog.axis_y]
        assert dialog.year_series.count() == view.analysis.band_count + 1
    finally:
        dialog.close()
        window.close()


def test_the_log_scale_spans_the_decade_below_the_rarest_share(qapp, tmp_path):
    """A log axis cannot plot 0 %, so it starts under the smallest share reached."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    try:
        dialog.log_button.setChecked(True)  # the user's choice under the graph
        assert dialog._log_scale is True
        assert dialog.axis_y.isVisible() is False
        assert dialog.axis_y_log.isVisible() is True
        # The rarest range of the two-month file is still 25 % exceeded.
        assert dialog.axis_y_log.min() == pytest.approx(10.0)
        assert dialog.axis_y_log.max() == pytest.approx(100.0)
        assert dialog.axis_y_log.minorTickCount() == Y_LOG_MINOR_TICK_COUNT

        # Every curve hangs off the log axis now...
        for series in dialog.chart.series():
            assert dialog.axis_y_log in series.attachedAxes()
            assert dialog.axis_y not in series.attachedAxes()
        # ...and its closing 0 % point is gone instead of being plotted at 0.
        assert dialog.year_series.count() == view.analysis.band_count
        assert all(point.y() >= 10.0 for point in dialog.year_series.points())

        # Back to the linear scale: the curves close on the top range again.
        dialog.linear_button.setChecked(True)
        assert dialog.axis_y.isVisible() is True
        assert dialog.axis_y_log.isVisible() is False
        assert dialog.year_series.count() == view.analysis.band_count + 1
        assert dialog.year_series.points()[-1].y() == 0.0
        assert dialog.year_series.attachedAxes() == [dialog.axis_x, dialog.axis_y]
    finally:
        dialog.close()
        window.close()


def test_the_y_scale_choice_survives_a_redraw(qapp, tmp_path):
    """Unlike the curve boxes, the scale is a setting: it stays on a redraw."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    try:
        dialog.checkboxes["January"].setChecked(False)
        dialog.log_button.setChecked(True)

        # Another step re-draws the window: the scale and the hidden curve stay.
        view.step_spin.setValue(1.0)
        assert dialog.table is view.analysis
        assert dialog.log_button.isChecked() is True
        assert dialog.axis_y_log.isVisible() is True
        assert dialog.checkboxes["January"].isChecked() is False
        assert dialog.month_series[0].isVisible() is False
        # A new table is measured again, and nothing sits on 0 % any more.
        assert dialog.axis_y_log.min() == pytest.approx(10.0)
        assert all(
            point.y() > 0
            for series in dialog.chart.series()
            for point in series.points()
        )

        # Re-opening the graph (the window is re-used) keeps the chosen scale.
        dialog.close()
        assert view._show_chart() is dialog
        assert dialog.log_button.isChecked() is True
        assert dialog.axis_y_log.isVisible() is True
    finally:
        window.close()


def test_the_log_floor_is_the_decade_below_the_rarest_share():
    """The logarithmic y axis starts at a whole decade and never on 0 %."""
    assert choose_log_floor([100.0, 50.0, 25.0, 0.0]) == pytest.approx(10.0)
    assert choose_log_floor([100.0, 0.4, 0.0]) == pytest.approx(0.1)
    assert choose_log_floor([100.0, 3.2]) == pytest.approx(1.0)
    # A lone extreme sample is not cut off: 1 sample in 100 000 is 0.001 %, which
    # puts the floor on 0.0001 % - the rare ranges are the point of a log scale.
    assert choose_log_floor([100.0, 0.00098]) == pytest.approx(0.0001)
    # A table that drops straight to 0 %, or one of NaNs only (no samples), still
    # spans one decade, and the floor never rises into the top decade.
    assert choose_log_floor([100.0, 0.0]) == pytest.approx(10.0)
    assert choose_log_floor([float("nan")] * 3) == pytest.approx(10.0)
    assert choose_log_floor([]) == pytest.approx(10.0)
    assert choose_log_floor([100.0, 100.0]) == pytest.approx(10.0)


def test_exceedance_export_proposes_the_folder_of_the_imported_file(
    qapp, tmp_path, monkeypatch
):
    """The dialog opens on the folder of the analysed CSV, not the last export."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    source = tmp_path / "seasons.csv"
    assert view.series.source_path == source
    proposed = tmp_path / "hs_exceedance_1Jan-31Dec.csv"
    assert view._default_export_path() == proposed

    asked = []

    def _fake_dialog(*args, **kwargs):
        asked.append(Path(args[2]))
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", _fake_dialog)
    assert view._export_table() is None  # cancelled, yet the proposal is recorded
    assert asked == [proposed]

    # Exporting elsewhere moves the fallback, but the imported file's folder wins.
    exports = tmp_path / "exports"
    exports.mkdir()
    target = exports / "hs_exceedance.csv"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), "")
    )
    assert view._export_table() == target
    assert view._export_dir == exports
    assert view._default_export_path() == proposed

    # A series with no file at all (built in memory) falls back to that folder.
    view.set_series(
        MetoceanSeries(
            timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
            hs=np.array([1.0, 2.0]),
            tp=np.array([6.0, 7.0]),
            wind_speed=np.array([5.0, 6.0]),
        )
    )
    assert view._default_export_path() == exports / proposed.name
    window.close()


def test_the_legend_boxes_switch_the_curves_on_and_off(qapp, tmp_path):
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    dialog = view._show_chart()
    try:
        january = dialog.month_series[0]
        assert dialog.checkboxes["January"].isChecked() is True
        dialog.checkboxes["January"].setChecked(False)
        assert january.isVisible() is False
        # Only the curve of that box goes: the others, the year included, stay.
        assert dialog.checkboxes["July"].isChecked() is True
        assert dialog.month_series[1].isVisible() is True
        assert dialog.year_series.isVisible() is True

        # A redrawn graph (another step) keeps the choice...
        view.step_spin.setValue(1.0)
        assert dialog.checkboxes["January"].isChecked() is False
        assert dialog.month_series[0].isVisible() is False
        assert dialog.checkboxes["July"].isChecked() is True

        # ...and the year curve can be switched off as well.
        dialog.year_check.setChecked(False)
        assert dialog.year_series.isVisible() is False
        dialog.checkboxes["January"].setChecked(True)
        assert dialog.month_series[0].isVisible() is True
        assert dialog.year_series.isVisible() is False

        # Opening the graph again starts with every curve shown.
        dialog.close()
        assert view._show_chart() is dialog
        assert all(box.isChecked() for box in dialog.checkboxes.values())
        assert all(series.isVisible() for series in dialog.chart.series())
    finally:
        window.close()


def _write_preamble_export(tmp_path):
    """A hindcast export shaped like the real ``series-temporelles`` files."""
    path = tmp_path / "point.csv"
    path.write_text(
        "Loc. P9, Lon.=55.4189degE, Lat.=-20.8742degN\n"
        "Time,Hs,Tp,U10,U10 dir.\n"
        "yyyy/mm/dd HH:mm,[m],[s],[m/s],[from N]\n"
        "2020/01/01 00:00,1.00,6.00,5.00,120.0,\n"
        "2020/01/01 03:00,1.20,6.50,6.00,130.0,\n"
        "2020/01/01 06:00,1.40,7.00,7.00,140.0,\n",
        encoding="utf-8",
    )
    return path


def _choose_preamble_layout(dialog) -> QDialog.DialogCode:
    """Stand-in for the layout dialog's ``exec``: names on line 2, data on line 4."""
    dialog.header_combo.setCurrentIndex(1)
    dialog.data_combo.setCurrentIndex(dialog.data_combo.findData(3))
    return QDialog.DialogCode.Accepted


def _hstp_cell(view, row, column):
    """Displayed text of an Hs-Tp cell, as the table shows it."""
    model = view.table_model
    return model.data(model.index(row, column))


def test_hstp_tab_starts_empty(qapp):
    window = MainWindow()
    view = window.hstp_view
    assert view.series is None
    assert view.analysis is None
    assert view.table_model.rowCount() == 0
    assert view.table_model.columnCount() == 0
    assert "Load a metocean file holding both Hs and Tp" in view.summary_label.text()
    # Nothing to step and nothing to export before a file is loaded.
    assert view.hs_step_spin.isEnabled() is False
    assert view.tp_step_spin.isEnabled() is False
    assert view.export_button.isEnabled() is False
    window.close()


def test_hstp_steps_start_at_the_defaults(qapp, tmp_path):
    window = MainWindow()
    _load_two_months(window, tmp_path)
    view = window.hstp_view

    assert view.hs_step_spin.isEnabled() is True
    assert view.tp_step_spin.isEnabled() is True
    # The Hs default is the one of the exceedance tab; Tp has its own.
    assert view.hs_step_spin.value() == pytest.approx(0.25)
    assert window.exceedance_view.step_spin.value() == pytest.approx(0.25)
    assert view.tp_step_spin.value() == pytest.approx(1.0)
    assert view.hs_step_label.text() == "Hs range step (m):"
    assert view.tp_step_label.text() == "Tp range step (s):"
    window.close()


def test_hstp_table_has_a_column_per_tp_range_plus_the_total(qapp, tmp_path):
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    model = view.table_model
    analysis = view.analysis

    assert analysis.sample_count == 4  # January and July
    assert analysis.hs_maximum == 4.0
    assert analysis.tp_maximum == 7.0
    # 2 bound columns + 8 Tp bands (0-1 ... 7-8) + the total.
    assert model.columnCount() == 2 + 8 + 1
    assert model.rowCount() == analysis.hs_count == 17  # 0-0.25 ... 4-4.25
    total = model.total_column
    assert total == model.columnCount() - 1

    # A Hs band is two bound columns under one caption centred over both.
    assert model.headerData(LOWER_COLUMN, Qt.Orientation.Horizontal) == ""
    assert model.headerData(UPPER_COLUMN, Qt.Orientation.Horizontal) == ""
    assert (
        model.headerData(LOWER_COLUMN, Qt.Orientation.Horizontal, RANGE_HEADER_ROLE)
        == "Hs (m)"
    )
    # A Tp band is two header rows (its bounds) under a caption over the block.
    assert (
        model.headerData(FIRST_TP_COLUMN, Qt.Orientation.Horizontal, TP_CAPTION_ROLE)
        == "Tp (s)"
    )
    assert model.headerData(
        FIRST_TP_COLUMN + 6, Qt.Orientation.Horizontal, TP_BOUNDS_ROLE
    ) == ("6", "7")
    assert model.headerData(total, Qt.Orientation.Horizontal) == "Total"

    # The four samples are (1.0 m, 6 s) and (3.0 m, 7 s) in January, (2.0 m, 6 s)
    # and (4.0 m, 7 s) in July: a quarter of the record in each of their cells.
    assert _hstp_cell(view, 4, FIRST_TP_COLUMN + 6) == "25.00"
    assert _hstp_cell(view, 8, FIRST_TP_COLUMN + 6) == "25.00"
    assert _hstp_cell(view, 12, FIRST_TP_COLUMN + 7) == "25.00"
    assert _hstp_cell(view, 16, FIRST_TP_COLUMN + 7) == "25.00"
    # A combination the record never had is 0 %, not a missing value.
    assert _hstp_cell(view, 0, FIRST_TP_COLUMN) == "0.00"
    assert (_hstp_cell(view, 4, LOWER_COLUMN), _hstp_cell(view, 4, UPPER_COLUMN)) == (
        "1",
        "1.25",
    )
    # The total column holds the whole Hs band, whatever the period: a quarter
    # for each band with a sample, and the four of them add up to 100 %.
    assert _hstp_cell(view, 4, total) == "25.00"
    assert _hstp_cell(view, 0, total) == "0.00"
    assert sum(
        model.value_at(row, total) for row in range(model.rowCount())
    ) == pytest.approx(100.0)
    assert "4 sample(s) with both values" in view.summary_label.text()
    window.close()


def test_hstp_cells_are_centred_and_the_total_is_bold(qapp, tmp_path):
    """Every number sits in the middle of its cell; the total column stands out."""
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    model = view.table_model
    total = model.total_column
    centred = int(Qt.AlignmentFlag.AlignCenter)

    for column in (LOWER_COLUMN, UPPER_COLUMN, FIRST_TP_COLUMN, total):
        assert model.data(
            model.index(4, column), Qt.ItemDataRole.TextAlignmentRole
        ) == centred
    assert model.data(model.index(4, total), Qt.ItemDataRole.FontRole).bold() is True
    # The grid keeps the normal weight: only the total column stands out.
    grid_font = model.data(model.index(4, FIRST_TP_COLUMN), Qt.ItemDataRole.FontRole)
    assert grid_font is None
    window.close()


def test_hstp_total_column_and_header_are_set_apart(qapp, tmp_path):
    """A strong rule closes the grid, and the header is three rows tall."""
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)

    assert isinstance(view.header, HsTpHeader)
    assert view.header.model() is view.table_model
    # The rule is drawn by the delegate of the whole view, which asks the model
    # which column is the total - it moves with the number of Tp bands.
    assert isinstance(view.table.itemDelegate(), TotalRuleDelegate)
    assert view.table_model.total_column == view.table_model.columnCount() - 1
    # Two rows for the Tp bounds plus the caption row.
    assert view.header.sizeHint().height() == (
        view.header._row_height() * HsTpHeader.ROWS
    )
    # The two bound columns are wide enough for the caption drawn over both.
    bounds = view.header.sectionSize(LOWER_COLUMN) + view.header.sectionSize(
        UPPER_COLUMN
    )
    caption = QFontMetrics(view.header.font()).horizontalAdvance("Hs (m)")
    assert bounds >= caption
    # The Tp columns share the rest of the width instead of the bounds collapsing.
    assert view.header.sectionResizeMode(FIRST_TP_COLUMN) == (
        QHeaderView.ResizeMode.Stretch
    )
    window.close()


def test_hstp_header_and_cells_paint(qapp, tmp_path):
    """The three-row header and the rule delegate really paint, without gaps."""
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    window.tabs.setCurrentWidget(view)
    window.resize(900, 620)
    window.show()
    qapp.processEvents()

    header = view.header.grab()  # paints every section, captions included
    assert header.isNull() is False
    assert header.height() == view.header.height() > 0
    # The table as a whole, cell delegate included.
    assert view.grab().isNull() is False
    window.close()


def test_hstp_steps_rebuild_the_table(qapp, tmp_path):
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)

    view.hs_step_spin.setValue(1.0)
    view.tp_step_spin.setValue(2.0)
    model = view.table_model
    assert model.rowCount() == 5  # 0-1 ... 4-5
    assert model.columnCount() == 2 + 4 + 1  # Tp 0-2 ... 6-8, then the total
    # The 1.0 m / 6.0 s sample is in the 1-2 m row and the 6-8 s column.
    assert _hstp_cell(view, 1, FIRST_TP_COLUMN + 3) == "25.00"
    assert _hstp_cell(view, 4, model.total_column) == "25.00"

    # A deleted sample leaves the table, and the typed steps are kept.
    window.import_view.preview.selectRow(3)  # the 4.0 m / 7 s July sample
    window.import_view._delete_selected_rows()
    assert view.hs_step_spin.value() == pytest.approx(1.0)
    assert view.tp_step_spin.value() == pytest.approx(2.0)
    assert view.analysis.sample_count == 3
    # The grid shrank with the data - Hs now stops at 4 m - and the 3.0 m / 7 s
    # sample is the only one of the three left in its band.
    assert model.rowCount() == 4  # 0-1 ... 3-4
    assert _hstp_cell(view, 3, model.total_column) == "33.33"
    assert model.total_column == model.columnCount() - 1
    window.close()


def test_hstp_export_writes_the_table_as_csv(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    messages = []
    view.statusMessage.connect(messages.append)

    target = tmp_path / "hs_tp_table.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(target), "CSV files (*.csv)"),
    )
    assert view._export_table() == target
    assert target.is_file()

    frame = pd.read_csv(target)
    assert len(frame) == view.table_model.rowCount()  # one row per Hs range
    assert list(frame.columns) == [
        "Hs (m) lower",
        "Hs (m) upper",
        "Tp (s) 0-1",
        "Tp (s) 1-2",
        "Tp (s) 2-3",
        "Tp (s) 3-4",
        "Tp (s) 4-5",
        "Tp (s) 5-6",
        "Tp (s) 6-7",
        "Tp (s) 7-8",
        "Total",
    ]
    # The numbers written are the ones on screen.
    assert frame["Hs (m) lower"].tolist()[:3] == [0.0, 0.25, 0.5]
    assert frame["Tp (s) 6-7"].tolist()[4] == 25.0  # the 1-1.25 m band
    assert frame["Total"].tolist()[:6] == [0.0, 0.0, 0.0, 0.0, 25.0, 0.0]

    assert messages == [
        f"Exported 17 Hs range(s) x 8 Tp range(s) to {target.name}."
    ]
    assert view._export_dir == target.parent
    window.close()


def test_hstp_export_needs_a_table_and_is_cancellable(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    view = window.hstp_view
    assert view.export_button.text() == "Export table as..."
    assert view.export_button.isEnabled() is False
    # Called anyway (a keyboard shortcut, say), it does nothing: no file dialog.
    assert view._export_table() is None

    _load_two_months(window, tmp_path)
    assert view.export_button.isEnabled() is True
    proposed: dict[str, str] = {}

    def fake_dialog(parent, title, path, filters):
        proposed["path"] = path
        return "", ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_dialog))
    assert view._export_table() is None  # cancelled
    # The dialog opens beside the imported file, named after the table it writes -
    # the period included, since the file itself carries no date.
    assert Path(proposed["path"]) == tmp_path / "hs_tp_table_1Jan-31Dec.csv"
    assert [path.name for path in tmp_path.iterdir()] == ["seasons.csv"]
    window.close()


def test_hstp_period_starts_as_the_whole_year(qapp, tmp_path):
    """Tab 3 has the same *Begin* / *End* pair, and it opens on the whole year."""
    window = MainWindow()
    view = window.hstp_view
    assert view.period.begin_label.text() == "Begin:"
    assert view.period.end_label.text() == "End:"
    assert view.period.begin_edit.text() == "1 Jan"
    assert view.period.end_edit.text() == "31 Dec"
    assert view.period.month_day() == ((1, 1), (12, 31))
    assert view.period.isEnabled() is False

    _load_two_months(window, tmp_path)
    assert view.period.isEnabled() is True
    assert view.analysis.is_full_year is True
    assert view.analysis.sample_count == 4
    assert "of every year" not in view.summary_label.text()
    assert view._default_export_path().name == "hs_tp_table_1Jan-31Dec.csv"
    # Each tab has a period of its own: this one did not move tab 2's.
    assert window.exceedance_view.period.month_day() == ((1, 1), (12, 31))
    window.close()


def test_hstp_period_filters_the_grid(qapp, tmp_path):
    """A narrower period re-counts the cells, the *Total* column and the bands."""
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    model = view.table_model
    assert view.analysis.sample_count == 4
    assert model.rowCount() == 17  # 0-0.25 ... 4-4.25

    _pick(view.period.end_edit, 1, 15)
    assert view.analysis.sample_count == 2  # the two January samples
    assert view.analysis.hs_maximum == 3.0
    assert view.analysis.is_full_year is False
    assert model.rowCount() == 13  # the bands followed: 0-0.25 ... 3-3.25
    # 1.0 m and 3.0 m are the two samples left, so the 3-3.25 row holds half.
    assert _hstp_cell(view, 12, model.total_column) == "50.00"
    assert "from 1 January to 15 January of every year" in view.summary_label.text()
    assert view._default_export_path().name == "hs_tp_table_1Jan-15Jan.csv"
    # Tab 2 keeps the period it had.
    assert window.exceedance_view.period.month_day() == ((1, 1), (12, 31))
    window.close()


def test_hstp_begin_never_runs_past_the_end(qapp, tmp_path):
    """The clamp of tab 2 applies here too: a reversed period is one day."""
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    _pick(view.period.end_edit, 1, 15)

    _pick(view.period.begin_edit, 8, 1)
    assert view.period.month_day() == ((1, 15), (1, 15))
    assert view.analysis.sample_count == 0
    assert "No sample carries both Hs and Tp on 15 January of every year" in (
        view.summary_label.text()
    )
    window.close()


def test_the_hstp_period_survives_a_deleted_row(qapp, tmp_path):
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    _pick(view.period.end_edit, 1, 15)

    window.import_view.preview.selectRow(1)  # the 3.0 m / 7 s January sample
    window.import_view._delete_selected_rows()

    assert view.period.month_day() == ((1, 1), (1, 15))
    assert view.analysis.sample_count == 1
    window.close()


def test_hstp_export_writes_the_filtered_table_and_names_the_period(
    qapp, tmp_path, monkeypatch
):
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    messages = []
    view.statusMessage.connect(messages.append)
    _pick(view.period.end_edit, 1, 15)

    target = tmp_path / "january.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(target), "CSV files (*.csv)"),
    )
    assert view._export_table() == target

    frame = pd.read_csv(target)
    # One row per Hs range of the period: Hs stops at 3 m, and July is gone.
    assert len(frame) == 13
    assert frame["Total"].tolist()[12] == 50.0
    assert frame["Total"].sum() == pytest.approx(100.0)
    assert messages == [
        "Exported 13 Hs range(s) x 8 Tp range(s) (1 January to 15 January) "
        "to january.csv."
    ]
    window.close()


def test_hstp_tab_needs_both_quantities(qapp, tmp_path):
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    assert view.table_model.rowCount() == 17

    # A file without Tp leaves nothing to tabulate, and the controls say so.
    csv = tmp_path / "no_tp.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "Hs": [1.0, 2.0],
        }
    ).to_csv(csv, index=False)
    window.import_view.path_edit.setText(str(csv))
    window.import_view._load()

    assert view.analysis is None
    assert view.table_model.rowCount() == 0
    assert view.hs_step_spin.isEnabled() is False
    assert view.tp_step_spin.isEnabled() is False
    assert view.export_button.isEnabled() is False
    assert "holding both Hs and Tp" in view.summary_label.text()

    # The tab also clears when the series goes away entirely.
    view.set_series(None)
    assert view.series is None
    assert view.table_model.columnCount() == 0
    window.close()


def test_layout_dialog_places_the_header_and_the_data(qapp, tmp_path):
    path = _write_preamble_export(tmp_path)
    dialog = CsvLayoutDialog(path, read_head_lines(path))

    # Default: the first line holds the names, the second starts the data.
    assert dialog.header_combo.count() == 7  # 6 lines + "No header row"
    assert (dialog.header_row(), dialog.data_row()) == (0, 1)
    assert dialog.data_combo.count() == 5  # every line below the header

    dialog.header_combo.setCurrentIndex(1)  # "Time,Hs,Tp,U10,U10 dir."
    assert dialog.data_row() == 2  # the units line right below the names
    assert dialog.preview_column_names() == ["Time", "Hs", "Tp", "U10", "U10 dir."]
    assert "5 column(s)" in dialog.columns_label.text()

    dialog.data_combo.setCurrentIndex(dialog.data_combo.findData(3))
    assert dialog.layout_choice() == CsvLayout(header_row=1, first_data_row=3)
    assert dialog.ok_button.isEnabled()
    # Both answers are marked in the text, the header above the data.
    assert len(dialog.text.extraSelections()) == 2
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def test_layout_dialog_can_drop_the_header_row(qapp, tmp_path):
    path = _write_preamble_export(tmp_path)
    dialog = CsvLayoutDialog(path, read_head_lines(path))
    position = dialog.header_combo.findData(None)
    assert dialog.header_combo.itemText(position) == CsvLayoutDialog.NO_HEADER_LABEL

    dialog.header_combo.setCurrentIndex(position)
    assert dialog.data_combo.count() == 6  # every line may start the data
    assert dialog.layout_choice().header_row is None
    dialog.data_combo.setCurrentIndex(dialog.data_combo.findData(1))
    assert dialog.layout_choice() == CsvLayout(header_row=None, first_data_row=1)
    assert dialog.preview_column_names() == [f"Column {index}" for index in range(1, 6)]
    assert len(dialog.text.extraSelections()) == 1  # only the data line is marked
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def test_layout_dialog_restores_a_previous_choice(qapp, tmp_path):
    path = _write_preamble_export(tmp_path)
    previous = CsvLayout(header_row=1, first_data_row=3)
    dialog = CsvLayoutDialog(path, read_head_lines(path), previous)
    assert (dialog.header_row(), dialog.data_row()) == (1, 3)
    assert dialog.layout_choice() == previous
    dialog.close()
    dialog.deleteLater()
    qapp.processEvents()


def test_import_menu_asks_for_the_layout(qapp, tmp_path, monkeypatch):
    """*Import Data* shows the first lines of the file and loads the chosen layout."""
    path = _write_preamble_export(tmp_path)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args: (str(path), ""))
    )
    monkeypatch.setattr(CsvLayoutDialog, "exec", _choose_preamble_layout)

    window = MainWindow()
    view = window.import_view
    window.import_action.trigger()  # *Metocean data > Import Data*

    assert view._layout == CsvLayout(header_row=1, first_data_row=3)
    assert view.column_combos["timestamp"].currentText() == "Time"
    assert view.column_combos["hs"].currentText() == "Hs"
    assert view.column_combos["tp"].currentText() == "Tp"
    assert view.column_combos["wind_speed"].currentText() == "U10"
    assert (
        view.column_combos["current_speed"].currentText() == view.NOT_AVAILABLE_LABEL
    )
    series = view.series
    assert series is not None
    assert len(series) == 3
    assert series.has_errors is False
    np.testing.assert_allclose(series.hs, [1.0, 1.2, 1.4])
    np.testing.assert_allclose(series.wind_speed, [5.0, 6.0, 7.0])
    # The preview names the source column, so the mapping is visible.
    assert view.preview_model.rowCount() == 3
    assert view.preview_model.headerData(1, Qt.Orientation.Horizontal) == "Hs (m) [Hs]"
    # The path box names what was read (read-only) and the file actions wake up.
    assert view.path_edit.text() == str(path)
    assert window.headers_action.isEnabled() is True
    assert window.save_data_action.isEnabled() is True
    window.close()


def test_cancelling_the_layout_dialog_loads_nothing(qapp, tmp_path, monkeypatch):
    path = _write_preamble_export(tmp_path)
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", staticmethod(lambda *args: (str(path), ""))
    )
    monkeypatch.setattr(
        CsvLayoutDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected
    )

    window = MainWindow()
    view = window.import_view
    window.import_action.trigger()

    assert view.series is None
    assert view._layout is None
    assert "not chosen" in view.status_label.text()
    # Nothing was read, so the two file actions stay greyed out.
    assert window.headers_action.isEnabled() is False
    assert window.save_data_action.isEnabled() is False
    window.close()


def test_choosing_the_layout_loads_a_preamble_file(qapp, tmp_path, monkeypatch):
    """The preamble is read as data until *Headers & data rows* places the header."""
    path = _write_preamble_export(tmp_path)
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(path))
    assert view._prepare_mapping() is True
    view._apply_mapping()  # default layout: the preamble is taken for the names
    assert view.series is None  # no timestamp column to bind yet
    assert "Cannot load the data" in view.status_label.text()

    monkeypatch.setattr(CsvLayoutDialog, "exec", _choose_preamble_layout)
    # No record reached the preview, so the menu keeps both file actions greyed
    # out: *Import Data* is the way back (it asks for the layout again). The
    # wrapper the menu item calls is what re-places the header here.
    assert window.headers_action.isEnabled() is False
    view.choose_layout()

    assert view.series is not None
    assert len(view.series) == 3
    assert view.series.source_column("timestamp") == "Time"
    assert view.series.source_column("hs") == "Hs"
    assert window.statusBar().currentMessage() != ""
    window.close()


def test_hstp_grid_roundtrip(qapp):
    table = HsTpTable(
        [0.0, 1.0, 2.0],
        [5.0, 10.0],
        np.array([[True, False, True], [False, True, False]]),
    )
    grid = HsTpGrid(table)
    out = grid.to_table()
    assert out.shape == table.shape
    assert np.array_equal(out.workable, table.workable)
    grid.close()
    grid.deleteLater()
    qapp.processEvents()


def test_hstp_grid_puts_the_hs_on_the_rows_and_the_tp_on_the_columns(qapp):
    # workable is the model's (Tp, Hs) matrix: only Hs 0-1 m / Tp 4-6 s and Hs 1-2 m /
    # Tp 6-8 s are workable, so the transpose is visible in the cells and the headers.
    # The thresholds are the centres of those bands.
    table = HsTpTable([0.5, 1.5], [5.0, 7.0], np.array([[True, False], [False, True]]))
    grid = HsTpGrid(table)
    assert grid.table.rowCount() == 2  # one row per Hs band
    assert grid.table.columnCount() == 2  # one column per Tp band
    # Every header names the two edges of its band.
    assert grid.table.verticalHeaderItem(0).text() == "0 - 1"
    assert grid.table.verticalHeaderItem(1).text() == "1 - 2"
    assert grid.table.horizontalHeaderItem(0).text() == "4 - 6"
    assert grid.table.horizontalHeaderItem(1).text() == "6 - 8"
    assert grid.table.item(0, 0).checkState() == Qt.CheckState.Checked  # 0-1 m, 4-6 s
    assert grid.table.item(0, 1).checkState() == Qt.CheckState.Unchecked  # 0-1 m, 6-8 s
    assert grid.table.item(1, 0).checkState() == Qt.CheckState.Unchecked  # 1-2 m, 4-6 s
    assert grid.table.item(1, 1).checkState() == Qt.CheckState.Checked  # 1-2 m, 6-8 s
    grid.close()
    grid.deleteLater()


def test_a_hs_range_redraws_the_grid_at_once_and_keeps_the_ticks(qapp):
    table = HsTpTable([0.5, 1.5], [6.0], np.array([[True, False]]))
    grid = HsTpGrid(table)
    # The controls follow the table they were handed, not the dialog's defaults: the two
    # bands 0-1 and 1-2 m put the range at 0-2 m, and the single Tp band 5.5-6.5 s puts
    # that axis at half a step either side of its centre.
    assert grid.hs_min.value() == pytest.approx(0.0)
    assert grid.hs_max.value() == pytest.approx(2.0)
    assert grid.hs_step.value() == pytest.approx(1.0)
    assert grid.tp_min.value() == pytest.approx(5.5)
    assert grid.tp_max.value() == pytest.approx(6.5)

    grid.hs_max.setValue(3.0)  # no Rebuild button: the grid follows on its own

    assert grid.table.rowCount() == 3  # 0-1, 1-2 and 2-3 m
    out = grid.to_table()
    assert out.hs_thresholds.tolist() == [0.5, 1.5, 2.5]  # the centres of those bands
    assert out.tp_thresholds.tolist() == [6.0]
    # The ticked band stays ticked, the refused one stays refused, and the band the grid
    # did not have repeats the limit it ended on instead of silently starting over.
    assert out.workable[0, :].tolist() == [True, False, False]
    grid.close()
    grid.deleteLater()


def test_a_hs_step_keeps_the_lowest_edge_and_still_covers_the_top(qapp):
    # Hs runs 0.5-3.5 m in 1 m bands: a step change must not quietly re-base the grid at
    # 0 m, which would move every band, and the top must stay the highest edge asked for.
    table = HsTpTable([1.0, 2.0, 3.0], [4.0, 6.0], np.ones((2, 3), dtype=bool))
    grid = HsTpGrid(table)
    assert grid.hs_min.value() == pytest.approx(0.5)
    assert grid.hs_max.value() == pytest.approx(3.5)
    assert grid.table.verticalHeaderItem(0).text() == "0.5 - 1.5"

    grid.hs_step.setValue(2.0)

    out = grid.to_table()
    assert out.hs_thresholds.tolist() == [1.5, 3.5]  # two 2 m bands, from 0.5 m up
    assert grid.table.rowCount() == 2
    assert grid.table.verticalHeaderItem(0).text() == "0.5 - 2.5"
    assert grid.table.verticalHeaderItem(1).text() == "2.5 - 4.5"  # covers the 3.5 m top
    # The step is readable in the summary as well as in the headers.
    summary = grid.summary.text()
    assert summary.startswith("2 Hs rows x 2 Tp columns")
    assert "0.5 - 4.5 m every 2 m" in summary
    grid.close()
    grid.deleteLater()


def test_a_tp_step_gives_every_column_the_same_width(qapp):
    grid = HsTpGrid(HsTpTable([0.5, 1.5], [4.0], np.array([[True, True]])))
    grid.tp_max.setValue(12.0)
    grid.tp_step.setValue(3.0)

    out = grid.to_table()
    assert out.tp_thresholds.tolist() == [5.0, 8.0, 11.0]  # centres of three 3 s bands
    table = grid.table
    assert table.columnCount() == 3
    headers = [
        table.horizontalHeaderItem(c).text() for c in range(table.columnCount())
    ]
    assert headers == ["3.5 - 6.5", "6.5 - 9.5", "9.5 - 12.5"]  # 12 s is covered
    widths = [
        float(label.split(" - ")[1]) - float(label.split(" - ")[0]) for label in headers
    ]
    assert widths == pytest.approx([3.0, 3.0, 3.0])
    grid.close()
    grid.deleteLater()


def test_a_step_that_does_not_divide_the_range_keeps_every_band_equal(qapp):
    grid = HsTpGrid(HsTpTable([0.5, 1.5], [4.0], np.array([[True, True]])))
    grid.hs_max.setValue(4.0)
    grid.hs_step.setValue(1.5)

    out = grid.to_table()
    assert out.hs_thresholds.tolist() == [0.75, 2.25, 3.75]
    # The last band is as wide as the others and simply covers the 4 m typed: a first or
    # last row of another width is what made the grid look like it ignored the step.
    headers = [
        grid.table.verticalHeaderItem(r).text() for r in range(grid.table.rowCount())
    ]
    assert headers == ["0 - 1.5", "1.5 - 3", "3 - 4.5"]
    grid.close()
    grid.deleteLater()


def test_the_default_grid_bands_match_the_step(qapp):
    # The reported bug: the first row and the first column were half a step wide (0-0.5
    # and 4-5) while every other row and column used the full step.
    grid = HsTpGrid()
    table = grid.table
    rows = [table.verticalHeaderItem(r).text() for r in range(table.rowCount())]
    columns = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert rows == ["0 - 1", "1 - 2", "2 - 3", "3 - 4"]
    assert columns == [
        "4 - 6", "6 - 8", "8 - 10", "10 - 12",
        "12 - 14", "14 - 16", "16 - 18", "18 - 20",
    ]
    grid.close()
    grid.deleteLater()


def test_double_clicking_a_row_header_ticks_and_clears_the_whole_row(qapp):
    # workable is the model's (Tp, Hs) matrix: Hs 0 m / Tp 4 s and Hs 1 m / Tp 6 s.
    table = HsTpTable(
        [0.0, 1.0],
        [4.0, 6.0, 8.0],
        np.array([[True, False], [False, True], [False, False]]),
    )
    grid = HsTpGrid(table)

    def states(row: int) -> list[Qt.CheckState]:
        return [grid.table.item(row, c).checkState() for c in range(3)]

    grid.table.verticalHeader().sectionDoubleClicked.emit(0)  # not all ticked: tick it
    assert states(0) == [Qt.CheckState.Checked] * 3
    grid.table.verticalHeader().sectionDoubleClicked.emit(0)  # all ticked: clear it
    assert states(0) == [Qt.CheckState.Unchecked] * 3
    # A double click on one row leaves the others alone.
    assert states(1) == [
        Qt.CheckState.Unchecked,
        Qt.CheckState.Checked,
        Qt.CheckState.Unchecked,
    ]
    grid.close()
    grid.deleteLater()


def test_double_clicking_a_column_header_ticks_and_clears_the_whole_column(qapp):
    table = HsTpTable([0.0, 1.0], [4.0, 6.0], np.array([[True, False], [False, False]]))
    grid = HsTpGrid(table)

    def states(column: int) -> list[Qt.CheckState]:
        return [grid.table.item(r, column).checkState() for r in range(2)]

    grid.table.horizontalHeader().sectionDoubleClicked.emit(1)
    assert states(1) == [Qt.CheckState.Checked] * 2
    grid.table.horizontalHeader().sectionDoubleClicked.emit(1)
    assert states(1) == [Qt.CheckState.Unchecked] * 2
    assert states(0) == [Qt.CheckState.Checked, Qt.CheckState.Unchecked]
    grid.close()
    grid.deleteLater()


def test_activity_dialog_builds_activity(qapp):
    dialog = ActivityDialog()
    dialog.name_edit.setText("Test operation")
    dialog.wind_spin.setValue(12.0)
    dialog.current_spin.setValue(0.8)
    dialog.duration_spin.setValue(4)
    activity = dialog.result_activity()
    assert activity.name == "Test operation"
    assert activity.max_wind == pytest.approx(12.0)
    assert activity.duration_hours == 4
    dialog.close()
    dialog.deleteLater()

def _background(view, row, column):
    """Background brush the model hands out for a cell (``None`` = plain cell)."""
    model = view.table_model
    return model.data(model.index(row, column), Qt.ItemDataRole.BackgroundRole)


def _render_cell(image, view, row, column):
    """Colour of a rendered cell, sampled near its top left corner (no text)."""
    model = view.table_model
    rect = view.table.visualRect(model.index(row, column))
    return image.pixelColor(rect.topLeft() + QPoint(4, 3))


def test_the_exceedance_table_shades_its_percentage_cells(qapp, tmp_path):
    """The largest share takes the full tint; 0 %, a bound and an empty month stay plain."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    model = view.table_model

    # Hs 1 and 3 m in January, 2 and 4 m in July at a 0.25 m step: each sample
    # alone in its band, so a month cell is half of its month and 25 % of the year.
    assert np.nanmax(view.analysis.percentages) == 50.0  # NaN = a month without samples
    assert model.heat_maximum == 50.0  # the months reach 50 %, the year 25 %

    shaded = _background(view, 4, FIRST_MONTH_COLUMN)  # January, 1-1.25 m: 50 %
    assert shaded is not None
    assert shaded.name() == HEAT_COLOR.name()
    assert shaded.alpha() == HEAT_MAXIMUM_ALPHA

    # Half of the maximum takes half of the opacity: the ramp is a square root.
    year = _background(view, 4, YEAR_COLUMN)  # the same range over the year: 25 %
    assert year.alpha() == round(HEAT_MAXIMUM_ALPHA * 0.5**0.5)
    assert year.alpha() < shaded.alpha()

    # Nothing fell in the first range, and February has no sample at all: both
    # keep the normal background, which is what tells "0 %" from a shade.
    assert _cell(view, 0, FIRST_MONTH_COLUMN) == "0.00"
    assert _background(view, 0, FIRST_MONTH_COLUMN) is None
    assert _cell(view, 4, FIRST_MONTH_COLUMN + 1) == "-"
    assert _background(view, 4, FIRST_MONTH_COLUMN + 1) is None
    # A bound is a value, not a share.
    assert _background(view, 4, LOWER_COLUMN) is None
    assert _background(view, 4, UPPER_COLUMN) is None

    # A delegate only leaves the background to the model when it paints the cell
    # itself, so the tint is checked on a rendered table too.
    view.table.setAlternatingRowColors(False)  # both rows then share one base
    window.resize(1000, 620)
    window.show()
    qapp.processEvents()
    image = view.table.viewport().grab().toImage()
    tinted = _render_cell(image, view, 4, FIRST_MONTH_COLUMN)
    plain = _render_cell(image, view, 0, FIRST_MONTH_COLUMN)
    assert tinted.blue() - tinted.red() > plain.blue() - plain.red() + 60
    window.close()

    qapp.processEvents()


def test_the_hs_tp_table_shades_only_its_grid(qapp, tmp_path):
    """Cells of the grid are tinted; the bounds and the Total column are not."""
    window = MainWindow()
    view = window.hstp_view
    _load_two_months(window, tmp_path)
    model = view.table_model

    # Four samples, each in its own cell: every filled cell holds 25 %, and the
    # ramp peaks on the grid only - a row Total is always larger than the cells
    # of its row and would flatten the whole table.
    assert view.analysis.hs_totals.max() == 25.0
    assert model.heat_maximum == 25.0
    shaded = _background(view, 4, FIRST_TP_COLUMN + 6)  # 1-1.25 m / 6-7 s: 25 %
    assert shaded.name() == HEAT_COLOR.name()
    assert shaded.alpha() == HEAT_MAXIMUM_ALPHA

    # An empty combination is 0 %, not a shade.
    assert _hstp_cell(view, 0, FIRST_TP_COLUMN) == "0.00"
    assert _background(view, 0, FIRST_TP_COLUMN) is None
    # Nor do the two bound columns and the bold Total column take the tint.
    for column in (LOWER_COLUMN, UPPER_COLUMN, model.total_column):
        assert _background(view, 4, column) is None

    # The rule delegate is installed on the whole view and paints those cells
    # before the line: it must leave the model's background alone for the grid.
    view.table.setAlternatingRowColors(False)
    window.resize(1000, 620)
    window.show()
    qapp.processEvents()
    image = view.table.viewport().grab().toImage()
    tinted = _render_cell(image, view, 4, FIRST_TP_COLUMN + 6)
    plain = _render_cell(image, view, 4, model.total_column)
    assert tinted.blue() - tinted.red() > plain.blue() - plain.red() + 60
    window.close()



def test_the_colour_scale_switch_turns_the_tint_off_and_on(qapp, tmp_path):
    """*Colour scale* repaints the cells; it never touches the numbers."""
    window = MainWindow()
    view = _load_two_months(window, tmp_path)
    model = view.table_model

    assert view.heat_check.text() == "Colour scale"
    assert view.heat_check.isChecked() is True  # on by default
    assert model.heat_enabled is True
    assert view.heat_scale.isHidden() is False  # a table is described

    changes = []
    model.dataChanged.connect(lambda *args: changes.append(args))
    view.heat_check.setChecked(False)

    assert model.heat_enabled is False
    assert _background(view, 4, FIRST_MONTH_COLUMN) is None
    assert view.heat_scale.isHidden() is True
    # Every cell is asked to repaint in one go - the table is not reset, so the
    # scroll position and the selection of a long table survive the switch.
    assert len(changes) == 1
    top_left, bottom_right, roles = changes[0]
    assert (top_left.row(), top_left.column()) == (0, 0)
    assert (bottom_right.row(), bottom_right.column()) == (
        model.rowCount() - 1,
        model.columnCount() - 1,
    )
    assert [int(role) for role in roles] == [int(Qt.ItemDataRole.BackgroundRole)]

    view.heat_check.setChecked(True)
    assert model.heat_enabled is True
    assert _background(view, 4, FIRST_MONTH_COLUMN).alpha() == HEAT_MAXIMUM_ALPHA
    assert view.heat_scale.isHidden() is False
    # The switch changes a background, never a percentage.
    assert _cell(view, 4, FIRST_MONTH_COLUMN) == "50.00"
    window.close()


def test_the_colour_scale_legend_follows_the_table(qapp, tmp_path):
    """The legend describes the table on screen, and needs one to exist."""
    window = MainWindow()
    view = window.hstp_view
    # Nothing to shade and nothing to describe before a file is loaded.
    assert view.heat_check.isEnabled() is False
    assert view.heat_scale.isHidden() is True
    assert view.heat_scale.maximum == 0.0

    _load_two_months(window, tmp_path)
    assert view.heat_check.isEnabled() is True
    assert view.heat_scale.isHidden() is False
    assert view.heat_scale.maximum == view.table_model.heat_maximum == 25.0

    # A deleted sample changes the shares, and the legend follows the new peak.
    window.import_view.preview.selectRow(3)  # the 4.0 m / 7 s July sample
    window.import_view._delete_selected_rows()
    assert view.table_model.heat_maximum == pytest.approx(33.33)
    assert view.heat_scale.maximum == view.table_model.heat_maximum
    assert _background(view, 4, FIRST_TP_COLUMN + 6).alpha() == HEAT_MAXIMUM_ALPHA

    # Without data the legend goes away again and the switch greys out.
    view.set_series(None)
    assert view.heat_check.isEnabled() is False
    assert view.heat_scale.isHidden() is True
    window.close()


# -- Settings > Heatmap...: the palette of every heat map ------------------


def test_the_heatmap_dialog_offers_both_kinds_with_previews(qapp):
    """The dialog opens on the palette in use and lists each type's gradients."""
    dialog = HeatmapColorsDialog()
    assert dialog.windowTitle() == "Heatmap Colors"
    assert [
        dialog.type_combo.itemText(index)
        for index in range(dialog.type_combo.count())
    ] == ["Sequential", "Diverging"]
    assert dialog.type_combo.currentData() == SEQUENTIAL
    # The field and its label both explain what a type of scale is.
    assert dialog.type_combo.toolTip()
    type_label = dialog.form.labelForField(dialog.type_combo)
    assert type_label is not None
    assert type_label.toolTip() == dialog.type_combo.toolTip()
    # It opens on what the tables draw with, in that type's entry.
    assert dialog.source_palette is DEFAULT_PALETTE
    assert dialog.selected_palette() is DEFAULT_PALETTE
    assert dialog.palette_list.currentItem().text() == DEFAULT_PALETTE.name

    def listed():
        return [
            find_palette(dialog.palette_list.item(row).data(Qt.ItemDataRole.UserRole))
            for row in range(dialog.palette_list.count())
        ]

    sequential = listed()
    assert len(sequential) >= 5
    assert {palette.kind for palette in sequential} == {SEQUENTIAL}
    # Every entry carries the gradient it draws, not a placeholder.
    for row in range(dialog.palette_list.count()):
        swatch = dialog.palette_list.item(row).icon().pixmap(
            SWATCH_WIDTH, SWATCH_HEIGHT
        )
        assert swatch.isNull() is False
        assert swatch.width() == SWATCH_WIDTH

    dialog.type_combo.setCurrentIndex(1)
    diverging = listed()
    assert len(diverging) >= 5
    assert {palette.kind for palette in diverging} == {DIVERGING}
    assert dialog.selected_palette().kind == DIVERGING

    # The entry chosen per type is remembered when the type is switched back.
    dialog.palette_list.setCurrentRow(1)
    remembered = dialog.selected_palette()
    dialog.type_combo.setCurrentIndex(0)
    assert dialog.selected_palette() is DEFAULT_PALETTE
    dialog.palette_list.setCurrentRow(2)  # Viridis
    viridis = dialog.selected_palette()
    dialog.type_combo.setCurrentIndex(1)
    assert dialog.selected_palette() is remembered
    dialog.type_combo.setCurrentIndex(0)
    assert dialog.selected_palette() is viridis
    dialog.deleteLater()

    # Opened on a palette of the other kind, it starts on that kind and entry.
    other = HeatmapColorsDialog(None, find_palette("puor"))
    assert other.type_combo.currentData() == DIVERGING
    assert other.selected_palette().key == "puor"
    other.deleteLater()
    qapp.processEvents()


def test_the_settings_menu_applies_the_chosen_palette_on_ok(qapp, tmp_path, monkeypatch):
    """*Settings > Heatmap...* recolours both heat maps, and only when accepted."""
    window = MainWindow()
    exceedance = _load_two_months(window, tmp_path)
    hstp = window.hstp_view

    assert [action.text() for action in window.menuBar().actions()][-2] == "&Settings"
    settings = window.menuBar().actions()[-2].menu()
    assert [action.text() for action in settings.actions()] == ["&Heatmap..."]
    heatmap_action = settings.actions()[0]
    assert heatmap_action.statusTip()
    assert DEFAULT_PALETTE.name in heatmap_action.toolTip()

    # Both tabs start on the palette the window holds: the held blue.
    assert window.heatmap_palette is DEFAULT_PALETTE
    assert exceedance.heatmap_palette is DEFAULT_PALETTE
    assert hstp.heatmap_palette is DEFAULT_PALETTE
    assert _background(exceedance, 4, FIRST_MONTH_COLUMN).name() == HEAT_COLOR.name()

    opened = []

    class _StubDialog:
        answer = QDialog.DialogCode.Rejected

        def __init__(self, parent=None, palette=None):
            opened.append((parent, palette))

        def exec(self):
            return self.answer

        def selected_palette(self):
            return find_palette("viridis")

        def deleteLater(self):
            pass

    monkeypatch.setattr("app.views.main_window.HeatmapColorsDialog", _StubDialog)

    # A cancelled dialog changes nothing: the tables keep the palette they had.
    assert window.show_heatmap_settings() is False
    assert opened[-1][0] is window  # the dialog sits over the window
    assert opened[-1][1] is DEFAULT_PALETTE  # and opens on what is used
    assert window.heatmap_palette is DEFAULT_PALETTE
    assert _background(exceedance, 4, FIRST_MONTH_COLUMN).name() == HEAT_COLOR.name()

    # *OK* applies it to both tabs, legends included, and says so.
    _StubDialog.answer = QDialog.DialogCode.Accepted
    assert window.show_heatmap_settings() is True
    viridis = find_palette("viridis")
    assert window.heatmap_palette is viridis
    assert exceedance.heatmap_palette is viridis
    assert hstp.heatmap_palette is viridis
    assert exceedance.heat_scale.heat_palette is viridis
    assert hstp.heat_scale.heat_palette is viridis
    peak = _background(exceedance, 4, FIRST_MONTH_COLUMN)
    assert peak.name() == palette_colour(viridis, 1.0).name()
    assert peak.alpha() == HEAT_MAXIMUM_ALPHA  # the ramp itself is untouched
    # The numbers are not rewritten: only their background changed.
    assert _cell(exceedance, 4, FIRST_MONTH_COLUMN) == "50.00"
    assert viridis.name in window.statusBar().currentMessage()
    assert viridis.name in heatmap_action.toolTip()
    # The next dialog opens on the palette now in use.
    window.show_heatmap_settings()
    assert opened[-1][1] is viridis
    window.close()



# -- the downtime tab ------------------------------------------------------


def _downtime_library() -> bool:
    try:
        locate_library()
        return True
    except MarkovCoreError:
        return False


needs_core = pytest.mark.skipif(
    not _downtime_library(), reason="Markov core library not built"
)


def _downtime_series(periods: int = 8784) -> MetoceanSeries:
    """A year of hourly samples: a windy February and a rough April."""
    timestamps = pd.date_range("2020-01-01", periods=periods, freq="h")
    month = np.asarray(timestamps.month)
    return MetoceanSeries(
        timestamps=timestamps,
        hs=np.where(month == 4, 3.0, 0.5),
        tp=np.full(periods, 6.0),
        wind_speed=np.where(month == 2, 25.0, 5.0),
    )


def _downtime_tasks():
    """Two tasks: the second follows the first and waits in its own month."""
    first = Activity(
        "Export cable",
        HsTpTable.all_workable(5.0),
        max_current=1.0,
        max_wind=20.0,
        duration_hours=745.0,
    )
    second = Activity(
        "Install turbine",
        HsTpTable([0.25, 0.75, 1.25], [5.0], [[True, True, False]]),
        max_current=1.0,
        max_wind=30.0,
        duration_hours=24.0,
        links=[Link(first.uid)],
    )
    return first, second


def test_downtime_tab_starts_empty(qapp):
    window = MainWindow()
    view = window.downtime_view
    assert view.series is None
    assert view.table.rowCount() == 0
    assert view.table.columnCount() == 4
    # The headers are two lines, which is what keeps a column narrow enough for the
    # monthly analysis to stand beside it; the exports keep the one-line names.
    assert view.table.horizontalHeaderItem(0).text() == "Downtime\n(h)"
    # The tab is two frames side by side: the run's statistics, then the monthly
    # analysis - each with the controls and the words of the numbers it shows.
    assert [box.title() for box in view.findChildren(QGroupBox)] == [
        "Statistical Analysis",
        "Monthly Analysis",
    ]
    assert view.monthly_table.rowCount() == 12 * DEFAULT_POINTS_PER_MONTH
    assert view.monthly_table.columnCount() == 4
    assert [
        view.monthly_table.horizontalHeaderItem(column).text()
        for column in range(view.monthly_table.columnCount())
    ] == list(MONTHLY_HEADER_LABELS)
    # Both wrapped spellings *are* the exported names, broken over two lines.
    assert [label.replace("\n", " ") for label in DOWNTIME_HEADER_LABELS] == list(
        DOWNTIME_HEADERS
    )
    assert [label.replace("\n", " ") for label in MONTHLY_HEADER_LABELS] == list(
        MONTHLY_HEADERS
    )
    # With nothing run it still names the points it would report, and only them.
    assert view.monthly_table.item(0, 0).text() == "1 January"
    assert view.monthly_table.item(1, 0).text() == "11 January"
    assert view.monthly_table.item(2, 0).text() == "21 January"
    assert view.monthly_table.item(3, 0).text() == "1 February"
    assert view.monthly_table.item(0, 1).text() == ""
    assert view.percentile_combo.currentText() == "P50"
    assert view.percentile_combo.isEnabled() is False
    assert view.op_combo.count() == 0
    # The monthly frame carries its own two buttons, and both wait for a run.
    assert view.monthly_export_button.text() == "Export table as..."
    assert view.daily_button.text() == "Show graph"
    assert view.monthly_export_button.isEnabled() is False
    assert view.daily_button.isEnabled() is False
    assert view.curve_combo.count() == 0
    assert view.settings == SimulationSettings()
    # No run yet, so nothing to pick: only computed days and hours are on offer.
    assert view.date_edit.isEnabled() is False
    assert view.date_edit.date() == QDate(2001, 1, 1)
    assert view.hour_combo.count() == 0
    assert view.hour_combo.isEnabled() is False
    assert view.start_label() == "no start date"
    assert "cumulative probability" in view.summary_label.text()
    # Neither colour scale has a table to describe before a run.
    assert view.heat_check.text() == "Colour scale"
    assert view.heat_check.isEnabled() is False
    assert view.heat_scale.isHidden() is True
    assert view.heat_scale.maximum == 0.0
    assert view.monthly_heat_check.text() == "Colour scale"
    assert view.monthly_heat_check.isEnabled() is False
    # One legend per column of the monthly analysis, all of them waiting for a run.
    assert sorted(view.monthly_heat_scales) == list(MONTHLY_HEAT_COLUMNS)
    assert all(scale.isHidden() for scale in view.monthly_heat_scales.values())
    window.close()

def test_downtime_tab_is_two_frames_side_by_side(qapp):
    """*Statistical Analysis* and *Monthly Analysis*, each with its own material."""
    window = MainWindow()
    view = window.downtime_view
    statistics, monthly = view.findChildren(QGroupBox)

    # The run's controls, its table and its summary are all in the left frame.
    assert view.table.parent() is statistics
    assert view.summary_label.parent() is statistics
    assert view.export_button.parent() is statistics
    assert view._stale_banner.parent() is statistics
    # The monthly pickers, its table and the log of the run in the right one: the
    # text under the monthly analysis belongs to the analysis it explains.
    assert view.monthly_table.parent() is monthly
    assert view.log.parent() is monthly
    assert view.monthly_export_button.parent() is monthly
    assert view.op_combo.parent() is monthly
    # Each table keeps its own *Colour scale* and legend right under it: the two
    # ramps describe two different tables, so they are never shared.
    assert view.heat_check.parent() is statistics
    assert view.heat_scale.parent() is statistics
    assert view.monthly_heat_check.parent() is monthly
    # The monthly frame carries one legend per column, all inside that frame.
    assert all(scale.parent() is monthly for scale in view.monthly_heat_scales.values())

    # Beside each other in one row, not stacked on top of each other.
    row = view.layout()
    assert isinstance(row, QHBoxLayout)
    assert [row.itemAt(index).widget() for index in range(row.count())] == [
        statistics,
        monthly,
    ]

    # The two-line header is what makes that fit: it is narrower than the one-line
    # name the export writes, and it is tall enough to hold both lines.
    header = view.table.horizontalHeader()
    one_line = view.table.fontMetrics().horizontalAdvance(DOWNTIME_HEADERS[1])
    assert header.sectionSizeHint(1) < one_line
    assert header.sizeHint().height() > view.table.fontMetrics().height()
    window.close()




def test_downtime_tab_lists_the_operations_of_the_sequence(qapp):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    assert [view.curve_combo.itemText(i) for i in range(view.curve_combo.count())] == [
        "Total downtime",
        "Project duration",
        "Export cable",
        "Install turbine",
    ]
    # The monthly analysis offers the whole project first, then every operation.
    assert [view.op_combo.itemText(i) for i in range(view.op_combo.count())] == [
        "Full project",
        "Export cable",
        "Install turbine",
    ]
    assert view.op_combo.currentText() == "Full project"
    # The scope can be picked before a run: the table then says which points it
    # would report. The percentile needs numbers, so it waits.
    assert view.op_combo.isEnabled() is True
    assert view.percentile_combo.isEnabled() is False
    assert view.settings.step_minutes == 60  # the interval of the file
    assert view.table.rowCount() == 0
    # Calling it again with the very same inputs leaves the tab as it is.
    view.set_inputs(view.series, view.sequence)
    assert view.curve_combo.count() == 4
    window.close()


def test_downtime_tab_lists_a_parallel_group_as_one_operation(qapp):
    """Section 6.4.4, type 1: tasks that start together get one curve, not two."""
    window = MainWindow()
    view = window.downtime_view
    series = _downtime_series()
    first = Activity(
        "Export cable",
        HsTpTable.all_workable(5.0),
        max_current=1.0,
        max_wind=20.0,
        duration_hours=24.0,
    )
    second = Activity(
        "Install turbine",
        HsTpTable.all_workable(5.0),
        max_current=1.0,
        max_wind=20.0,
        duration_hours=24.0,
        links=[Link(first.uid, LinkKind.START_TO_START)],
    )
    view.set_inputs(series, TaskSequence([first, second]))

    assert [view.curve_combo.itemText(i) for i in range(view.curve_combo.count())] == [
        "Total downtime",
        "Project duration",
        "Export cable + Install turbine",
    ]
    assert view.op_combo.count() == 2
    assert view.op_combo.currentText() == "Full project"

    # Breaking the group puts the two tasks back as operations of their own.
    view.set_inputs(series, TaskSequence(_downtime_tasks()))
    assert view.curve_combo.count() == 4
    assert view.op_combo.count() == 3
    assert view.op_combo.itemText(2) == "Install turbine"
    window.close()


@needs_core
def test_downtime_tab_runs_the_sequence(qapp, monkeypatch):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    complaints = []
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda *args: complaints.append(args[2]))
    )
    view.settings.years = 50
    view._sweep(1)  # the whole year, one start a day at 00:00
    assert complaints == []  # no complaint, no dialog to block on

    assert view.table.rowCount() > 0
    assert view.table.item(0, 0).text() == "0.0"
    assert view.table.item(0, 1).text() == "0.00"
    # The last row holds every sample.
    assert view.table.item(view.table.rowCount() - 1, 1).text() == "100.00"
    # One start a day over the whole year, at 00:00: the table shows 1 January.
    assert len(view._results) == 365
    assert view.date_edit.isEnabled() is True
    assert view.date_edit.date() == QDate(2001, 1, 1)
    assert [view.hour_combo.itemText(index) for index in range(
        view.hour_combo.count())] == ["00:00"]
    assert view.start_label() == "1 January 00:00"
    assert "P50" in view.summary_label.text()
    assert "DKW epsilon" in view.summary_label.text()
    assert "Core library:" in view.log.toPlainText()
    assert "thesis" not in view.log.toPlainText().lower()
    assert "Install turbine" in view.log.toPlainText()
    # The monthly analysis reads the same run at the points the settings name:
    # twelve months of three days, every cell a percentile of that one day.
    def cell(row, column):
        return view.monthly_table.item(row, column).text()

    assert view.monthly_table.rowCount() == 12 * DEFAULT_POINTS_PER_MONTH
    assert cell(0, 0) == "1 January"
    assert cell(1, 0) == "11 January"
    assert cell(2, 0) == "21 January"
    assert cell(3, 0) == "1 February"  # February has 28 days: 1, 10, 19
    values = view.monthly_values()
    assert values is not None
    for row in range(view.monthly_table.rowCount()):
        for column, header in enumerate(MONTHLY_HEADERS[1:], start=1):
            assert cell(row, column) == f"{values[header].ravel()[row]:.2f}"
    # January is workable for the whole project; February blows 25 m/s, and the
    # 3 m sea state of April is above what "Install turbine" can work in.
    assert [cell(row, 3) for row in range(3)] == ["100.00", "100.00", "100.00"]
    assert [cell(row, 3) for row in range(3, 6)] == ["0.00", "0.00", "0.00"]
    assert [cell(row, 3) for row in range(9, 12)] == ["0.00", "0.00", "0.00"]
    # The downtime of a January start is not zero: the run carries on into
    # February, where the cable cannot be laid.
    assert float(cell(0, 1)) > 0.0

    # Another scope is another column of the same run: "Export cable" can lay
    # cable in April, and it is the February wind that stops it.
    view.op_combo.setCurrentIndex(1)  # "Export cable"
    assert [cell(row, 3) for row in range(9, 12)] == ["100.00", "100.00", "100.00"]
    assert [cell(row, 3) for row in range(3, 6)] == ["0.00", "0.00", "0.00"]

    # Another percentile is another column of the same table, not another run: the
    # table asks for the level on screen and shows what comes back.
    median = [cell(row, 1) for row in range(view.monthly_table.rowCount())]
    waiting = [cell(row, 2) for row in range(view.monthly_table.rowCount())]
    asked = []
    original = view.monthly_values

    def spy(scope=0, level=50.0):
        """Record what the table asks for, then answer as the tab would."""
        asked.append((scope, level))
        return original(scope, level)

    monkeypatch.setattr(view, "monthly_values", spy)
    view.percentile_combo.setCurrentIndex(
        list(daily.DAILY_PERCENTILES).index(90.0)
    )
    assert view.monthly_level() == 90.0
    assert asked[-1] == (1, 90.0)  # the scope and the level on screen
    top = [cell(row, 1) for row in range(view.monthly_table.rowCount())]
    p90 = view.monthly_values(1, 90.0)[MONTHLY_HEADERS[1]].ravel()
    assert top == [f"{value:.2f}" for value in p90]
    assert all(float(high) >= float(mid) for high, mid in zip(top, median))
    # The hindcast has one year, so its percentiles sit on each other here.
    assert [cell(row, 2) for row in range(view.monthly_table.rowCount())] == waiting
    view.op_combo.setCurrentIndex(0)
    assert asked[-1] == (0, 90.0)
    view.percentile_combo.setCurrentIndex(
        list(daily.DAILY_PERCENTILES).index(50.0)
    )
    assert asked[-1] == (0, 50.0)

    # Another curve is the same run: no new simulation, a new table.
    view.curve_combo.setCurrentIndex(3)  # the second operation
    assert view.table.item(0, 1).text() == "100.00"  # the link spares it any wait
    view.curve_combo.setCurrentIndex(1)  # project duration
    assert view.table.item(0, 0).text() == "0.0"
    assert view.table.item(0, 1).text() == "0.00"
    window.close()


def _item_background(table, row, column):
    """Tint a widget-table cell carries, ``None`` for a cell left plain."""
    item = table.item(row, column)
    if item is None or item.background().style() == Qt.BrushStyle.NoBrush:
        return None
    return item.background().color()


@needs_core
def test_the_downtime_table_shades_its_percentage_columns(qapp):
    """A share of the starts takes the tint; a 0 % row and the hours stay plain."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    view.settings.years = 50
    view._sweep(1)
    table = view._table
    assert view.heat_check.isEnabled() is True
    assert view.heat_check.isChecked() is True  # on by default
    assert view.heat_scale.isHidden() is False
    # The ramp peaks on the largest percentage the table prints - the 100 % of
    # its last row - so a short and a long table are shaded alike.
    peak = round(float(np.max(table.upper)) * 100.0, 2)
    assert peak == 100.0
    assert view.heat_scale.maximum == peak

    # The first row is reached by none of the starts: a plain cell, not a shade.
    assert view.table.item(0, 1).text() == "0.00"
    assert _item_background(view.table, 0, 1) is None
    # The last row holds every sample, so its share takes the deepest tint of the
    # ramp, and its two bounds take the tint their own share of the table earns.
    last = view.table.rowCount() - 1
    assert _item_background(view.table, last, 1).alpha() == HEAT_MAXIMUM_ALPHA
    for column, values in enumerate(
        (table.probability, table.lower, table.upper), start=1
    ):
        shaded = _item_background(view.table, last, column)
        assert shaded.name() == HEAT_COLOR.name()
        assert shaded.alpha() == heat_alpha(float(values[last]) * 100.0, peak)
    # The downtime column is a number of hours, so the ramp never comments on it.
    assert _item_background(view.table, last, 0) is None

    # A band that is neither 0 % nor the peak takes a share of the tint only: the
    # ramp is the square root, so a cell of 72.84 % in a table peaking at 100 %
    # is a deeper shade than its share of the peak would give it.
    band = _item_background(view.table, last, 2)
    assert band.alpha() == heat_alpha(float(table.lower[last]) * 100.0, peak)
    assert 0 < band.alpha() < HEAT_MAXIMUM_ALPHA

    # The switch repaints a background and never rewrites a number.
    view.heat_check.setChecked(False)
    assert _item_background(view.table, last, 1) is None
    assert view.heat_scale.isHidden() is True
    assert view.table.item(last, 1).text() == "100.00"
    view.heat_check.setChecked(True)
    assert _item_background(view.table, last, 1).alpha() == HEAT_MAXIMUM_ALPHA

    # *Settings > Heatmap...* recolours the cells and the legend of the tab.
    viridis = find_palette("viridis")
    window.set_heatmap_palette(viridis)
    assert view.heatmap_palette is viridis
    assert view.heat_scale.heat_palette is viridis
    # Every ramp of the monthly frame follows the same one choice.
    assert all(
        scale.heat_palette is viridis for scale in view.monthly_heat_scales.values()
    )
    recoloured = _item_background(view.table, last, 1)
    assert recoloured.name() == palette_colour(viridis, 1.0).name()
    assert recoloured.alpha() == HEAT_MAXIMUM_ALPHA  # the ramp itself is untouched
    window.set_heatmap_palette(DEFAULT_PALETTE)
    assert _item_background(view.table, last, 1).name() == HEAT_COLOR.name()
    window.close()


@needs_core
def test_the_monthly_analysis_shades_each_column_against_its_own_ramp(qapp):
    """Three columns of three different quantities: three ramps, never one."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    view.settings.years = 50
    view._sweep(1)
    assert view.monthly_heat_check.isEnabled() is True
    assert view.monthly_heat_check.isChecked() is True  # on by default
    grid = view._monthly_grid
    # Each column has a legend of its own, named after it and written in its unit,
    # and that legend peaks on that column's largest value.
    for column, unit in zip(MONTHLY_HEAT_COLUMNS, MONTHLY_HEAT_UNITS):
        values = np.asarray(grid[MONTHLY_HEADERS[column]], dtype=float).ravel()
        title = view.monthly_heat_titles[column]
        scale = view.monthly_heat_scales[column]
        assert title.text() == MONTHLY_HEADERS[column]
        assert title.isHidden() is False
        assert scale.isHidden() is False
        assert scale.unit == unit
        assert scale.maximum == round(float(np.nanmax(values)), 2)
    # Three ramps are only worth having if they peak somewhere else: the hours and
    # the share of the year cannot share one maximum.
    peaks = {
        view.monthly_heat_scales[column].maximum for column in MONTHLY_HEAT_COLUMNS
    }
    assert len(peaks) > 1
    assert view.monthly_heat_scales[3].maximum == 100.0  # January is workable

    # Every cell of every column takes the shade its own column earns - the ramp
    # of the column beside it is never read into it.
    for column in MONTHLY_HEAT_COLUMNS:
        values = np.asarray(grid[MONTHLY_HEADERS[column]], dtype=float).ravel()
        peak = view.monthly_heat_scales[column].maximum
        for row, value in enumerate(values):
            shade = _item_background(view.monthly_table, row, column)
            expected = heat_alpha(float(value), peak)
            assert (shade is None) is (expected == 0)
            if shade is not None:
                assert shade.alpha() == expected
        # The deepest shade of the column belongs to the row that holds its peak.
        assert _item_background(
            view.monthly_table, int(np.nanargmax(values)), column
        ).alpha() == HEAT_MAXIMUM_ALPHA
    # The dates are not a number of the table, so the ramp never comments on them.
    assert all(
        _item_background(view.monthly_table, row, 0) is None
        for row in range(view.monthly_table.rowCount())
    )
    # February blows 25 m/s: a 0 h point of downtime stays plain as well, because a
    # shade is a share of a column and never a substitute for the number.
    zeroed = np.asarray(grid[MONTHLY_HEADERS[3]], dtype=float).ravel() == 0.0
    assert zeroed.any()
    first_zero = int(np.flatnonzero(zeroed)[0])
    assert _item_background(view.monthly_table, first_zero, 3) is None

    # The switch repaints backgrounds only, and the three legends go with it.
    view.monthly_heat_check.setChecked(False)
    assert all(
        _item_background(view.monthly_table, 0, column) is None
        for column in MONTHLY_HEAT_COLUMNS
    )
    assert view.monthly_table.item(0, 3).text() == "100.00"
    assert all(
        scale.isHidden() and title.isHidden()
        for scale, title in zip(
            view.monthly_heat_scales.values(), view.monthly_heat_titles.values()
        )
    )
    view.monthly_heat_check.setChecked(True)
    assert _item_background(view.monthly_table, 0, 3).alpha() == HEAT_MAXIMUM_ALPHA
    assert all(
        not scale.isHidden() for scale in view.monthly_heat_scales.values()
    )

    # *Settings > Heatmap...* recolours the three ramps and the statistics legend,
    # and the monthly table keeps its own peaks while it does.
    viridis = find_palette("viridis")
    window.set_heatmap_palette(viridis)
    for column in MONTHLY_HEAT_COLUMNS:
        values = np.asarray(grid[MONTHLY_HEADERS[column]], dtype=float).ravel()
        shade = _item_background(view.monthly_table, int(np.nanargmax(values)), column)
        assert shade.name() == palette_colour(viridis, 1.0).name()
    assert view.heat_scale.isHidden() is False
    window.set_heatmap_palette(DEFAULT_PALETTE)
    assert _item_background(view.monthly_table, 0, 3).name() == HEAT_COLOR.name()

    # Without a run there is nothing to shade and nothing to describe: the plan
    # going away empties both frames and their four legends with them.
    view._reset_run()
    assert view.heat_check.isEnabled() is False
    assert view.heat_scale.isHidden() is True
    assert view.monthly_heat_check.isEnabled() is False
    assert all(scale.isHidden() for scale in view.monthly_heat_scales.values())
    assert all(scale.maximum == 0.0 for scale in view.monthly_heat_scales.values())
    window.close()


# -- the Simulation menu: the run's settings and the run itself -----------------


def test_the_simulation_menu_sits_beside_activities(qapp, monkeypatch):
    """Two verbs beside *Activities*, both landing on the tab the run shows on."""
    window = MainWindow()
    assert [action.text() for action in window.menuBar().actions()] == [
        "&File",
        "&Metocean data",
        "&Activities",
        "&Simulation",
        "&Settings",
        "&Help",
    ]
    simulation = window.menuBar().actions()[3].menu()
    assert [action.text() for action in simulation.actions()] == [
        "&Simulation Settings...",
        "&Run Simulation",
    ]
    settings_action, run_action = simulation.actions()
    assert settings_action.statusTip()  # the menu bar says what each verb does
    assert run_action.statusTip()

    # A run needs a record and a plan: either one alone is nothing to simulate.
    assert run_action.isEnabled() is False
    assert settings_action.isEnabled() is True  # the settings need neither
    window.import_view.set_series(_downtime_series())
    assert run_action.isEnabled() is False
    first, second = _downtime_tasks()
    window.activity_view.set_sequence(TaskSequence([first, second]))
    assert run_action.isEnabled() is True
    window.activity_view.set_sequence(TaskSequence())
    assert run_action.isEnabled() is False
    window.activity_view.set_sequence(TaskSequence([first]))

    # Neither verb acts on the page the user happens to be on: tab 5 is where the
    # settings belong and where the table appears.
    asked = []
    monkeypatch.setattr(
        window.downtime_view,
        "edit_simulation_settings",
        lambda: asked.append("settings") or True,
    )
    monkeypatch.setattr(
        window.downtime_view,
        "run_simulation",
        lambda: asked.append("run") or True,
    )
    window.tabs.setCurrentWidget(window.import_view)
    assert window.show_simulation_settings() is True
    assert window.tabs.currentWidget() is window.downtime_view
    window.tabs.setCurrentWidget(window.activity_view)
    assert window.run_simulation() is True
    assert window.tabs.currentWidget() is window.downtime_view
    assert asked == ["settings", "run"]
    window.close()


def test_the_simulation_settings_hold_a_run_with_help_on_every_entry(qapp):
    """The four controls of a run, their defaults and what the sweep costs."""
    from app.views.simulation_settings_dialog import SimulationSettingsDialog

    dialog = SimulationSettingsDialog(None)
    try:
        assert dialog.windowTitle() == "Simulation Settings"
        # The defaults: a thousand years, an hour a step, linked, once a day.
        assert dialog.duration_spin.value() == 1000
        assert dialog.duration_spin.minimum() == 1
        assert dialog.duration_spin.maximum() == 100000
        assert dialog.step_spin.value() == 60
        assert dialog.step_spin.suffix() == " min"
        assert dialog.linked_check.isChecked() is True
        assert dialog.runs_spin.value() == 1
        assert dialog.runs_spin.minimum() == 1
        assert dialog.runs_spin.maximum() == 24
        assert dialog.points_spin.value() == DEFAULT_POINTS_PER_MONTH
        assert dialog.points_spin.minimum() == MIN_POINTS_PER_MONTH
        assert dialog.points_spin.maximum() == MAX_POINTS_PER_MONTH
        assert dialog.points_spin.suffix() == " point(s) a month"
        assert dialog.settings() == SimulationSettings()

        # The hint counts the runs and names the hours before the user agrees.
        assert "365 run(s)" in dialog.info_label.text()
        assert "at 00:00" in dialog.info_label.text()
        assert "1000 simulated year(s)" in dialog.info_label.text()
        # The analysis is 12 points a year per point a month.
        assert "36 point(s) a year" in dialog.info_label.text()
        dialog.points_spin.setValue(12)
        assert "144 point(s) a year" in dialog.info_label.text()
        dialog.runs_spin.setValue(2)
        assert "730 run(s)" in dialog.info_label.text()
        assert "00:00 and 12:00" in dialog.info_label.text()
        dialog.runs_spin.setValue(24)
        assert "8760 run(s)" in dialog.info_label.text()
        assert "23:00" in dialog.info_label.text()
        dialog.duration_spin.setValue(500)  # the cost follows the duration too
        assert "500 simulated year(s)" in dialog.info_label.text()

        # Every entry carries its help on hover, the field and its label alike.
        for widget in (
            dialog.duration_spin,
            dialog.step_spin,
            dialog.linked_check,
            dialog.runs_spin,
            dialog.points_spin,
        ):
            assert widget.toolTip()
            label = dialog.form.labelForField(widget)
            if label is not None:  # a checkbox is its own label
                assert label.toolTip() == widget.toolTip()
        assert dialog.info_label.toolTip()

        dialog.step_spin.setValue(180)
        dialog.linked_check.setChecked(False)
        dialog.runs_spin.setValue(3)
        assert dialog.settings() == SimulationSettings(
            years=500,
            step_minutes=180,
            linked=False,
            runs_per_day=3,
            points_per_month=12,
        )
    finally:
        dialog.close()
        dialog.deleteLater()


def test_the_settings_dialog_writes_the_run_controls(qapp, monkeypatch):
    """An accepted dialog replaces the settings; a cancelled one changes nothing."""
    from PySide6.QtWidgets import QDialog

    from app.views.simulation_settings_dialog import SimulationSettingsDialog

    window = MainWindow()
    view = window.downtime_view
    assert view.settings == SimulationSettings()

    def accept(self) -> int:
        self.duration_spin.setValue(50)
        self.runs_spin.setValue(2)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(SimulationSettingsDialog, "exec", accept)
    assert view.edit_simulation_settings() is True
    assert view.settings.years == 50
    assert view.settings.runs_per_day == 2

    def reject(self) -> int:
        self.duration_spin.setValue(700)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SimulationSettingsDialog, "exec", reject)
    assert view.edit_simulation_settings() is False
    assert view.settings.years == 50  # the cancelled dialog wrote nothing
    window.close()


def test_the_settings_follow_the_record_and_a_restored_run(qapp):
    """The step comes from the file's interval; a project's run brings its own."""
    window = MainWindow()
    view = window.downtime_view
    assert view.settings.step_minutes == 60  # nothing loaded: an hour, as ever
    view.set_inputs(_downtime_series(), TaskSequence(_downtime_tasks()))
    assert view.settings.step_minutes == 60  # the interval of the file

    restored = {
        "start": {"month": 1, "day": 1, "hour": 12},
        "years": 25,
        "step_minutes": 60,
        "linked": False,
        "curve": 0,
        "points_per_month": 6,
        "hours": [0, 12],
        "runs": 730,
        "n_ops": 2,
        "steps": 100,
        "censored": 0,
        "curves": [],
    }
    assert view.set_run(restored) is False  # no curve: refused, the tab stays empty
    assert view.settings.years == 1000  # and nothing was written

    restored["curves"] = [
        {
            "downtime": [0.0, 1.0],
            "probability": [0.0, 1.0],
            "lower": [0.0, 1.0],
            "upper": [0.0, 1.0],
            "n": 730,
        }
    ]
    assert view.set_run(restored) is True
    assert view.settings == SimulationSettings(
        years=25, step_minutes=60, linked=False, runs_per_day=2, points_per_month=6
    )
    # The file's own resolution comes back with it, and shapes the empty table.
    assert view.points_per_month() == 6
    assert view.monthly_table.rowCount() == 12 * 6
    assert view.monthly_table.item(0, 0).text() == "1 January"
    assert view.monthly_table.item(1, 0).text() == "6 January"  # 31 days in six
    assert view.monthly_table.item(0, 1).text() == ""

    # A file written before the monthly analysis carries no resolution: it gets
    # the default, and a hand-edited one outside 1 ... 20 is clamped.
    del restored["points_per_month"]
    assert view.set_run(restored) is True
    assert view.settings.points_per_month == DEFAULT_POINTS_PER_MONTH
    restored["points_per_month"] = 99
    assert view.set_run(restored) is True
    assert view.settings.points_per_month == MAX_POINTS_PER_MONTH
    restored["points_per_month"] = 0
    assert view.set_run(restored) is True
    assert view.settings.points_per_month == MIN_POINTS_PER_MONTH
    window.close()


def test_the_downtime_tab_no_longer_carries_the_run_controls(qapp):
    """Years, step, linked and *Run* are the Simulation menu's, not the tab's."""
    from PySide6.QtWidgets import QCheckBox, QPushButton, QSpinBox

    window = MainWindow()
    view = window.downtime_view
    assert not hasattr(view, "years_spin")
    assert not hasattr(view, "step_spin")
    assert not hasattr(view, "linked_check")
    assert not hasattr(view, "run_btn")
    assert "Run" not in [button.text() for button in view.findChildren(QPushButton)]
    # The only check boxes left are the two *Colour scale* switches of the two
    # tables: neither of them is a run control.
    assert [check.text() for check in view.findChildren(QCheckBox)] == [
        "Colour scale",
        "Colour scale",
    ]
    assert not view.findChildren(QSpinBox)
    # The hint says where the run lives now.
    assert "Simulation > Run Simulation" in view.summary_label.text()
    window.close()


@needs_core
def test_run_simulation_sweeps_the_settings_without_a_dialog(qapp, monkeypatch):
    """*Run Simulation* runs what the settings say: no dialog on the way."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    view.settings.years = 20
    view.settings.runs_per_day = 3

    asked = []
    monkeypatch.setattr(
        view, "edit_simulation_settings", lambda: asked.append("dialog") or True
    )
    assert view.run_simulation() is True
    assert asked == []  # nothing was asked on the way
    assert len(view._results) == 365 * 3
    assert view._hours == [0, 8, 16]

    # The same settings again are the same sweep; fewer years is another one.
    view.settings.years = 5
    assert view.run_simulation() is True
    assert view._sweep_years == 5
    assert view.settings.runs_per_day == 3  # the sweep kept its own choice

    # A run without a record is refused by name and leaves the table alone.
    view.set_inputs(None, TaskSequence([first]))
    complaints = []
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda *args: complaints.append(args[2]))
    )
    assert view.run_simulation() is False
    assert complaints and "metocean" in complaints[0].lower()
    window.close()



@needs_core
def test_a_sweep_computes_every_day_of_the_year_at_its_hours(qapp, monkeypatch):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    complaints = []
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda *args: complaints.append(args[2]))
    )
    view.settings.years = 20

    assert view._sweep(2) is True  # twice a day: 00:00 and 12:00
    assert complaints == []
    # One run per day and hour, over the whole year.
    assert len(view._results) == 730
    assert set(view._results) == {
        (month, day, hour) for month, day in year_days() for hour in (0, 12)
    }
    result = view._results[(4, 1, 0)]
    assert result["downtime"].shape[1] == 2  # the three kinds of sample
    assert result["total"].size == 20  # one per simulated year
    assert "every day of the year was computed at 00:00 and 12:00 (730 " in (
        view.summary_label.text()
    )
    # The hour combo offers exactly the two computed hours, the first selected.
    assert [view.hour_combo.itemText(index) for index in range(2)] == [
        "00:00",
        "12:00",
    ]
    assert view.current_hour() == 0
    assert view.hour_combo.isEnabled() is True
    assert view.date_edit.date() == QDate(2001, 1, 1)
    assert view.start_label() == "1 January 00:00"

    # Another day is another run of the same sweep: no simulation.
    sweeps = []
    monkeypatch.setattr(
        view, "_sweep", lambda runs=1: sweeps.append(runs) or True
    )
    view.date_edit.setDate(QDate(2001, 4, 6))
    assert sweeps == []
    assert view._result is view._results[(4, 6, 0)]
    assert view.start_label() == "6 April 00:00"
    assert "Start: 6 April 00:00" in view.log.toPlainText()
    # So is another hour of the same day.
    view.hour_combo.setCurrentIndex(1)  # 12:00
    assert sweeps == []
    assert view.current_hour() == 12
    assert view._result is view._results[(4, 6, 12)]
    assert view.start_label() == "6 April 12:00"
    assert "Start: 6 April 12:00" in view.log.toPlainText()
    assert view._start_step > 0  # noon is not the first step of the year

    # The same day and hour can be named as a date, for callers that have one.
    assert view.set_start(QDate(2001, 5, 3), 12) is True
    assert view.start_label() == "3 May 12:00"
    assert view.set_start(QDate(2001, 5, 3), 6) is False  # 06:00 was not computed
    assert view.set_start(QDate(2001, 2, 29), 0) is False  # no 29 February
    assert view.start_label() == "3 May 12:00"  # a refused pick changes nothing
    window.close()


# -- the coupled pair of section 6.4.3 --------------------------------------


@needs_core
def test_downtime_tab_runs_a_coupled_pair(qapp, monkeypatch):
    """A coupled pair is one joint chain: the second task starts as the first ends."""
    window = MainWindow()
    view = window.downtime_view
    first = Activity(
        "Export cable",
        HsTpTable.all_workable(5.0),
        max_current=1.0,
        max_wind=20.0,
        duration_hours=48.0,
    )
    second = Activity(
        "Install turbine",
        HsTpTable.all_workable(5.0),
        max_current=1.0,
        max_wind=30.0,
        duration_hours=24.0,
        links=[Link(first.uid, LinkKind.COUPLED)],
    )
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    complaints = []
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda *args: complaints.append(args[2]))
    )
    view.settings.years = 50
    assert view._sweep(1) is True  # the whole year, one start a day
    assert complaints == []
    # February is the month the pair has to wait out: start there.
    assert view.set_start(QDate(2001, 2, 1)) is True
    assert view.start_label() == "1 February 00:00"

    # The pair only advances while both operations are workable, so it waits out
    # February - 672 h - and then works 48 h + 24 h back to back. The wait is the
    # first operation's alone; the second one carries none of it.
    assert view._inputs.coupled == [0, 1]
    assert view._result["downtime"][0, 0] == pytest.approx(672.0)
    assert view._result["downtime"][0, 1] == pytest.approx(0.0)
    assert view._result["project"][0] == pytest.approx(744.0)

    log = view.log.toPlainText()
    assert "coupled: one joint chain" in log
    # The log stops with the operations: no model-assumptions paragraph follows.
    assert "What the model assumes" not in log
    assert "thesis" not in log.lower()
    window.close()


# -- exporting the downtime table (roadmap §8) ------------------------------
@needs_core
def test_downtime_export_writes_the_table_as_csv(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    messages = []
    view.statusMessage.connect(messages.append)

    # Nothing to export before a run.
    assert view.export_button.isEnabled() is False
    assert view._export_table() is None

    view.settings.years = 50
    assert view._sweep(1) is True
    assert view.export_button.isEnabled() is True
    # A series built in memory has no folder: the proposal is the home folder.
    assert view._default_export_path() == Path.home() / "downtime_total.csv"

    total = tmp_path / "downtime_total.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(total), "CSV files (*.csv)"),
    )
    assert view._export_table() == total
    assert messages == [f"Exported {view.table.rowCount()} row(s) to {total.name}."]
    assert view._export_dir == tmp_path

    frame = pd.read_csv(total)
    assert list(frame.columns) == [
        "Downtime (h)",
        "Cumulative probability",
        "95 % lower bound",
        "95 % upper bound",
    ]
    rows = view.table.rowCount()
    assert len(frame) == rows  # one row per band, no index column
    # The numbers written are the ones on screen, digit for digit.
    last = rows - 1
    assert f"{frame['Cumulative probability'].iloc[last]:.2f}" == (
        view.table.item(last, 1).text()
    )
    assert frame["Cumulative probability"].iloc[last] == pytest.approx(100.0)
    assert frame["Downtime (h)"].iloc[last] == pytest.approx(
        float(view.table.item(last, 0).text())
    )
    assert frame["95 % upper bound"].iloc[last] == pytest.approx(100.0)

    # Another curve: another file name, and that curve's own numbers.
    view.curve_combo.setCurrentIndex(1)  # project duration
    assert view._default_export_path() == tmp_path / "downtime_project.csv"
    project = tmp_path / "downtime_project.csv"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(project), "")
    )
    assert view._export_table() == project
    assert project.read_text(encoding="utf-8") != total.read_text(encoding="utf-8")

    # A task's own column is named after the task, as a file name.
    view.curve_combo.setCurrentIndex(3)  # "Install turbine"
    assert view._default_export_path().name == "downtime_install_turbine.csv"

    # Cancelling writes nothing, and the next dialog opens where the last one did.
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args, **kwargs: ("", "")
    )
    assert view._export_table() is None
    assert view._default_export_path() == tmp_path / "downtime_install_turbine.csv"

    # A plan change keeps the table - it is what the analyst is reading - and the
    # strip above it names what moved; the next run replaces the table.
    view.set_inputs(view.series, TaskSequence([first]))
    assert view.export_button.isEnabled() is True
    assert view._stale_banner.isHidden() is False
    window.close()


# -- the downtime graph (roadmap §9) ---------------------------------------
@needs_core
def test_the_downtime_graph_draws_the_table_against_downtime(qapp, monkeypatch):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    # No table, no graph.
    assert view.chart_button.isEnabled() is False
    assert view._show_chart() is None

    view.settings.years = 50
    assert view._sweep(1) is True
    assert view.chart_button.isEnabled() is True
    dialog = view._show_chart()
    try:
        table = view._table
        assert dialog.isVisible() is True
        # One curve per column of the table, in the table's own words.
        assert list(dialog.curve_series) == [
            "Cumulative probability",
            "95 % lower bound",
            "95 % upper bound",
        ]
        assert list(dialog.checkboxes) == list(dialog.curve_series)
        # Qt's own legend cannot carry controls: the check boxes replace it.
        assert dialog.chart.legend().isVisible() is False
        assert all(box.isChecked() for box in dialog.checkboxes.values())

        cumulative = dialog.curve_series["Cumulative probability"]
        lower = dialog.curve_series["95 % lower bound"]
        upper = dialog.curve_series["95 % upper bound"]
        assert cumulative.count() == int(table.downtime.size)
        # The x axis is the downtime, the y axis the probability in percent: the
        # curves are the table's own three columns, point for point.
        np.testing.assert_allclose(
            [point.x() for point in cumulative.points()], table.downtime
        )
        np.testing.assert_allclose(
            [point.y() for point in cumulative.points()], table.probability * 100.0
        )
        np.testing.assert_allclose(
            [point.y() for point in lower.points()], table.lower * 100.0
        )
        np.testing.assert_allclose(
            [point.y() for point in upper.points()], table.upper * 100.0
        )
        # The y axis is the full probability scale; the x axis ends on the last band.
        assert dialog.axis_y.min() == 0.0
        assert dialog.axis_y.max() == 100.0
        assert dialog.axis_y.tickCount() == downtime_chart.Y_AXIS_TICK_COUNT
        assert dialog.axis_x.min() == 0.0
        assert dialog.axis_x.max() == pytest.approx(float(table.downtime[-1]))
        assert dialog.axis_x.titleText() == "Downtime (h)"
        # The three curves are told apart by pen width and by colour.
        assert cumulative.pen().widthF() == downtime_chart.CUMULATIVE_LINE_WIDTH
        assert lower.pen().widthF() == downtime_chart.BOUND_LINE_WIDTH
        assert upper.pen().widthF() == downtime_chart.BOUND_LINE_WIDTH
        assert _swatch_color(dialog.checkboxes["95 % lower bound"]) == (
            downtime_chart.LOWER_COLOR
        )
        assert _swatch_color(dialog.checkboxes["95 % upper bound"]) == (
            downtime_chart.UPPER_COLOR
        )
        assert _swatch_color(dialog.checkboxes["Cumulative probability"]) == (
            downtime_chart.CUMULATIVE_COLOR
        )

        # A second click raises the very same window.
        assert view._show_chart() is dialog

        # Another curve is another column of the same run, not a new simulation.
        runs = []
        sweeps = []
        original = view.run_simulation
        original_sweep = view._sweep
        monkeypatch.setattr(
            view, "run_simulation", lambda: runs.append(1) or original()
        )
        monkeypatch.setattr(
            view, "_sweep", lambda runs=1: sweeps.append(runs) or original_sweep(runs)
        )
        dialog.curve_combo.setCurrentIndex(1)  # project duration
        assert runs == [] and sweeps == []
        assert view.curve_combo.currentIndex() == 1
        assert dialog.table is view._table
        assert dialog.chart.title().startswith("Project duration from 1 January 00:00")
        assert cumulative.count() == int(view._table.downtime.size)
        np.testing.assert_allclose(
            [point.y() for point in cumulative.points()],
            view._table.probability * 100.0,
        )

        # Another start is one of the days and hours the sweep computed: the tab
        # re-reads that run - still no simulation - and the window follows.
        assert dialog.date_edit.date() == QDate(2001, 1, 1)
        assert [dialog.hour_combo.itemText(index) for index in range(
            dialog.hour_combo.count())] == ["00:00"]
        assert dialog.hour_combo.isEnabled() is True
        dialog.date_edit.setDate(QDate(2001, 1, 4))
        assert runs == [] and sweeps == []
        assert view.date_edit.date() == QDate(2001, 1, 4)
        assert dialog.date_edit.date() == QDate(2001, 1, 4)
        assert view.start_label() == "4 January 00:00"
        assert view._result is view._results[(1, 4, 0)]
        assert "Start: 4 January 00:00" in view.log.toPlainText()
        assert dialog.chart.title().startswith("Project duration from 4 January 00:00")
        assert dialog.table is view._table
        np.testing.assert_allclose(
            [point.x() for point in cumulative.points()], view._table.downtime
        )

        # One curve can be hidden, and a redraw keeps that choice.
        dialog.checkboxes["95 % upper bound"].setChecked(False)
        assert upper.isVisible() is False
        assert cumulative.isVisible() is True and lower.isVisible() is True
        dialog.curve_combo.setCurrentIndex(0)  # another table, the same window
        assert upper.isVisible() is False
        assert dialog.checkboxes["95 % upper bound"].isChecked() is False

        # Opening the window again starts with every curve shown.
        dialog.close()
        assert view._show_chart() is dialog
        assert all(box.isChecked() for box in dialog.checkboxes.values())
        assert all(series.isVisible() for series in dialog.curve_series.values())
    finally:
        window.close()


@needs_core
def test_a_refused_run_closes_the_downtime_graph_and_a_new_plan_keeps_it(
    qapp, monkeypatch
):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    view.settings.years = 50
    assert view._sweep(1) is True
    dialog = view._show_chart()
    assert dialog.isVisible() is True

    complaints = []
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda *args: complaints.append(args[2]))
    )
    # The model reads the record's own interval: 30 min is not one of its steps.
    view.settings.step_minutes = 30
    assert view._sweep(1) is False
    assert dialog.isVisible() is False
    assert complaints and "1 h apart" in complaints[0]

    # The graph also stays with the run it was drawn for: another plan is named in
    # the strip above the table, not a reason to close the picture.
    assert view._show_chart().isVisible() is True
    view.set_inputs(view.series, TaskSequence([first]))
    assert dialog.isVisible() is True
    assert view._stale_banner.isHidden() is False
    assert 'task "Install turbine" was removed' in view._stale_detail.text()
    window.close()


# -- the monthly analysis as a file, and the daily graph ----------------------
@needs_core
def test_the_monthly_analysis_is_exported_as_csv(qapp, tmp_path, monkeypatch):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    messages = []
    view.statusMessage.connect(messages.append)

    # Nothing to export before a run; the proposal is named after the scope.
    assert view.monthly_export_button.isEnabled() is False
    assert view._export_monthly() is None
    assert view._default_monthly_path().name == "monthly_project.csv"

    view.settings.years = 50
    assert view._sweep(1) is True
    assert view.monthly_export_button.isEnabled() is True

    target = tmp_path / "monthly_project.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(target), "CSV files (*.csv)"),
    )
    assert view._export_monthly() == target
    assert messages == [
        f"Exported the monthly analysis of Full project at P50 to {target.name}."
    ]
    assert view._export_dir == tmp_path

    frame = pd.read_csv(target)
    assert list(frame.columns) == list(MONTHLY_HEADERS)
    assert len(frame) == 12 * DEFAULT_POINTS_PER_MONTH  # no index column
    assert frame["Month"].iloc[0] == "1 January"
    assert frame["Month"].iloc[1] == "11 January"  # spelled out, not a bare "Jan"
    assert frame["Month"].iloc[3] == "1 February"
    # The numbers written are the ones on screen, digit for digit.
    for row in range(len(frame)):
        for column, header in enumerate(MONTHLY_HEADERS[1:], start=1):
            assert f"{frame[header].iloc[row]:.2f}" == (
                view.monthly_table.item(row, column).text()
            )

    # Another scope and another percentile are other numbers of the same run.
    view.op_combo.setCurrentIndex(1)  # "Export cable"
    assert view._default_monthly_path() == tmp_path / "monthly_export_cable.csv"
    view.percentile_combo.setCurrentIndex(list(daily.DAILY_PERCENTILES).index(90.0))
    taller = tmp_path / "monthly_export_cable_p90.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(taller), "CSV files (*.csv)"),
    )
    assert view._export_monthly() == taller
    assert messages[-1] == (
        f"Exported the monthly analysis of Export cable at P90 to {taller.name}."
    )
    # P90 is never below P50 of the same points: the file is the percentile asked
    # for, not the median relabelled.
    p50 = view.monthly_values(1, 50.0)[MONTHLY_HEADERS[2]].ravel()
    assert (pd.read_csv(taller)[MONTHLY_HEADERS[2]].to_numpy() >= p50 - 1e-9).all()

    # Cancelling writes nothing, and the next dialog opens where the last one did.
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *args, **kwargs: ("", "")
    )
    assert view._export_monthly() is None

    # A plan change keeps the table and its two buttons; the strip above the table
    # says the plan behind it moved.
    view.set_inputs(view.series, TaskSequence([first]))
    assert view.monthly_export_button.isEnabled() is True
    assert view._stale_banner.isHidden() is False
    window.close()


@needs_core
def test_the_daily_graph_draws_six_percentiles_of_every_day(qapp, monkeypatch):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    # Nothing has been run: no button, no scope, no curve.
    assert view.daily_button.isEnabled() is False
    assert view._show_daily_chart() is None
    assert view.daily_scopes() == []
    assert view.daily_curves(daily.DOWNTIME_METRIC) is None
    assert view.daily_curves("no such metric") is None

    view.settings.years = 50
    assert view._sweep(1) is True
    assert view.daily_button.isEnabled() is True
    # The scope offers the whole project first, then every task in plan order.
    assert view.daily_scopes() == ["Full project", "Export cable", "Install turbine"]

    dialog = view._show_daily_chart()
    try:
        assert dialog.isVisible() is True
        assert dialog.tab is view
        # No method of the window may shadow a Qt virtual: Qt calls
        # QPaintDevice.metric() itself while painting the window, so an override
        # of that name raised a TypeError as soon as the graph was drawn.
        assert "metric" not in vars(daily_chart.DailyChartDialog)
        assert dialog.metric_name() == daily.DOWNTIME_METRIC
        assert dialog.scope() == 0
        assert [
            dialog.metric_combo.itemText(index)
            for index in range(dialog.metric_combo.count())
        ] == list(daily.METRICS)
        assert [
            dialog.scope_combo.itemText(index)
            for index in range(dialog.scope_combo.count())
        ] == view.daily_scopes()
        # One curve per percentile, cool to warm, behind a check box each.
        assert list(dialog.curve_series) == ["P25", "P50", "P60", "P70", "P80", "P90"]
        assert list(dialog.checkboxes) == list(dialog.curve_series)
        assert dialog.chart.legend().isVisible() is False
        assert all(box.isChecked() for box in dialog.checkboxes.values())
        median = dialog.curve_series["P50"]
        assert median.pen().widthF() == daily_chart.MEDIAN_LINE_WIDTH
        assert dialog.curve_series["P25"].pen().widthF() == (
            daily_chart.CURVE_LINE_WIDTH
        )
        assert _swatch_color(dialog.checkboxes["P90"]) == daily_chart.CURVE_COLORS[90.0]

        # One point per point of the year: twelve months of the default three.
        curves = view.daily_curves(daily.DOWNTIME_METRIC, 0)
        assert curves.label == daily.PROJECT_LABEL
        assert curves.source == "the 50 simulated year(s) of the 00:00 run of every day"
        assert curves.points_per_month == DEFAULT_POINTS_PER_MONTH
        assert curves.points == daily.points_of_year(DEFAULT_POINTS_PER_MONTH)
        assert len(curves.points) == 12 * DEFAULT_POINTS_PER_MONTH
        for series in dialog.curve_series.values():
            assert series.count() == len(curves.points)
        # The x axis is the days of those points, and the y axis their percentile.
        np.testing.assert_allclose(
            [point.x() for point in median.points()],
            np.asarray(curves.points) - 1.0,
        )
        np.testing.assert_allclose(
            [point.y() for point in median.points()], curves.drawn(50.0)[1]
        )
        # The six curves are ordered, and the band between them is the spread.
        p25 = np.array([point.y() for point in dialog.curve_series["P25"].points()])
        p90 = np.array([point.y() for point in dialog.curve_series["P90"].points()])
        assert np.all(p25 <= p90 + 1e-9)
        # The x axis names the months; the y axis ends on a round number above the
        # tallest curve, because a downtime has no natural top.
        assert dialog.axis_x.titleText() == "Day of the year"
        assert dialog.axis_x.min() == 1.0
        assert dialog.axis_x.max() == float(daily.DAY_COUNT)
        assert dialog.axis_y.titleText() == daily.DOWNTIME_METRIC
        assert dialog.axis_y.min() == 0.0
        assert dialog.axis_y.max() >= curves.maximum()

        # A task is another column of the same run: no simulation, a new grid.
        sweeps = []
        original_sweep = view._sweep
        monkeypatch.setattr(
            view, "_sweep", lambda runs=1: sweeps.append(runs) or original_sweep(runs)
        )
        dialog.scope_combo.setCurrentIndex(1)  # "Export cable"
        assert sweeps == []
        task = view.daily_curves(daily.DOWNTIME_METRIC, 1)
        assert task.label == "Export cable"
        np.testing.assert_allclose(
            [point.y() for point in median.points()], task.drawn(50.0)[1]
        )
        # A scope past the last task falls back to the whole project.
        assert view.daily_curves(daily.DOWNTIME_METRIC, 99).label == (
            daily.PROJECT_LABEL
        )

        # The record's own diagnostics come from the hindcast, not from the model.
        dialog.metric_combo.setCurrentIndex(2)  # workability
        assert sweeps == []
        assert dialog.axis_y.titleText() == daily.WORKABILITY_METRIC
        # A share has a natural top: the full scale, one tick per 10 %.
        assert dialog.axis_y.min() == 0.0
        assert dialog.axis_y.max() == daily_chart.PERCENT_METRIC_MAXIMUM
        assert dialog.axis_y.tickCount() == daily_chart.PERCENT_TICK_COUNT
        share = view.daily_curves(daily.WORKABILITY_METRIC, 1)
        assert share.source == "the 1 year(s) of the hindcast"

        def point_value(curve, month, day):
            """``curve``'s P50 at the point of ``month`` nearest ``day``."""
            days = daily.month_points(curve.points_per_month)[month - 1]
            day = min(days, key=lambda candidate: abs(candidate - day))
            return curve.curve(50.0)[daily.day_number(month, day) - 1]

        # The record has one year, so the six curves sit on it: February blows at
        # 25 m/s and April carries a 3 m sea state, so the task cannot work then.
        assert point_value(share, 2, 15) == pytest.approx(0.0)
        assert point_value(share, 7, 1) == pytest.approx(100.0)
        np.testing.assert_allclose(
            [point.y() for point in median.points()], share.drawn(50.0)[1]
        )

        # Waiting time is the third metric, and it grows through a storm.
        dialog.metric_combo.setCurrentIndex(1)  # window waiting
        assert dialog.axis_y.titleText() == daily.WAITING_METRIC
        waiting = view.daily_curves(daily.WAITING_METRIC, 1)
        assert point_value(waiting, 7, 1) == pytest.approx(0.0)
        assert point_value(waiting, 2, 20) > 0.0

        # One curve can be hidden, and a redraw keeps that choice.
        dialog.checkboxes["P90"].setChecked(False)
        assert dialog.curve_series["P90"].isVisible() is False
        dialog.scope_combo.setCurrentIndex(0)  # another scope, the same window
        assert dialog.curve_series["P90"].isVisible() is False

        # Opening the window again starts with every curve shown.
        dialog.close()
        assert view._show_daily_chart() is dialog
        assert all(box.isChecked() for box in dialog.checkboxes.values())
        assert all(series.isVisible() for series in dialog.curve_series.values())
    finally:
        window.close()


@needs_core
def test_a_refused_run_closes_the_daily_graph_and_a_new_plan_keeps_it(
    qapp, monkeypatch
):
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    view.settings.years = 50
    assert view._sweep(1) is True
    dialog = view._show_daily_chart()
    assert dialog.isVisible() is True

    complaints = []
    monkeypatch.setattr(
        QMessageBox, "warning", staticmethod(lambda *args: complaints.append(args[2]))
    )
    # The model reads the record's own interval: 30 min is not one of its steps.
    view.settings.step_minutes = 30
    assert view._sweep(1) is False
    assert dialog.isVisible() is False
    assert complaints and "1 h apart" in complaints[0]

    # The graph also stays with the run it was drawn for: another plan is named in
    # the strip above the table, not a reason to close the picture.
    assert view._show_daily_chart().isVisible() is True
    view.set_inputs(view.series, TaskSequence([first]))
    assert dialog.isVisible() is True
    assert view._stale_banner.isHidden() is False
    window.close()


# -- the strip that says a run is older than its inputs ----------------------


@needs_core
def test_the_strip_names_the_settings_that_moved_since_the_run(qapp):
    """The table stays and the strip above it says which control moved."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))

    # Nothing has been run, so nothing can be out of date.
    assert view.stale_changes() == []
    assert view._stale_banner.isHidden() is True

    view.settings.years = 50
    assert view.run_simulation() is True
    assert view._stale_banner.isHidden() is True  # the table is the run it describes

    # *Points per month* is the analysis's resolution, not the run's: another
    # number re-reads the table on the spot and never asks for a simulation.
    assert view.monthly_table.rowCount() == 12 * DEFAULT_POINTS_PER_MONTH
    view.set_settings(
        SimulationSettings(
            years=50,
            step_minutes=60,
            linked=True,
            runs_per_day=1,
            points_per_month=12,
        )
    )
    assert view._stale_banner.isHidden() is True
    assert view.monthly_table.rowCount() == 12 * 12
    assert view.monthly_table.item(1, 0).text() == "3 January"  # 31 days in twelve
    assert view.monthly_table.item(1, 1).text() != ""
    view.set_settings(
        SimulationSettings(years=50, step_minutes=60, linked=True, runs_per_day=1)
    )
    assert view._stale_banner.isHidden() is True
    assert view.monthly_table.rowCount() == 12 * DEFAULT_POINTS_PER_MONTH

    # The settings dialog's OK writes the settings in one go: the table the analyst
    # is reading stays, and the strip names every control that moved, in the tab's
    # own words - with the starts the new choice would compute.
    view.set_settings(
        SimulationSettings(years=60, step_minutes=60, linked=False, runs_per_day=2)
    )
    assert view._stale_banner.isHidden() is False
    detail = view._stale_detail.text()
    assert "simulated years 50 -> 60" in detail
    assert "mode linked (influence periods) -> independent baseline" in detail
    assert "runs a day 1 -> 2 (00:00 and 12:00)" in detail
    assert "timestep" not in detail  # the record's interval, and it did not move
    assert view.table.rowCount() > 0  # the old table is still there to read

    # The strip's own button runs those settings, and the warning goes with the
    # table it was warning about.
    assert view._stale_button.text() == "Run Simulation"
    view._stale_button.click()
    assert view.stale_changes() == []
    assert view._stale_banner.isHidden() is True
    assert view._sweep_years == 60
    assert view._hours == [0, 12]
    window.close()


@needs_core
def test_the_strip_names_what_moved_in_the_record_and_the_plan(qapp):
    """Every input of a run is named: a task, a task's limit, the record itself."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    view.settings.years = 20
    assert view.run_simulation() is True
    assert view._stale_banner.isHidden() is True

    # A limit edited in the Activities tab, named with the field that moved.
    first.max_wind = 25.0
    view.set_inputs(view.series, view.sequence)
    assert view._stale_banner.isHidden() is False
    assert 'task "Export cable": maximum wind 20 -> 25 m/s' in view._stale_detail.text()

    # Another plan: the task that went is named.
    view.set_inputs(view.series, TaskSequence([first]))
    assert 'task "Install turbine" was removed' in view._stale_detail.text()

    # Another record: the run read the old one, and the strip says which was which.
    view.set_inputs(_downtime_series(periods=720), view.sequence)
    detail = view._stale_detail.text()
    assert (
        "the metocean record is another one: 720 sample(s) of 60 min "
        "(was 8,784 sample(s) of 60 min)" in detail
    )
    assert view.table.rowCount() > 0  # still the table of the run on screen

    # The same samples built again are the same record - the strip compares the
    # numbers, not the object - so only the plan still differs.
    view.set_inputs(_downtime_series(), view.sequence)
    detail = view._stale_detail.text()
    assert "the metocean record" not in detail
    assert 'task "Install turbine" was removed' in detail

    # Running again answers for all of them at once, and the strip goes.
    assert view.run_simulation() is True
    assert view.stale_changes() == []
    assert view._stale_banner.isHidden() is True
    window.close()


@needs_core
def test_a_restored_run_is_older_than_what_moves_after_it(qapp):
    """A project's stored table is a run too: the strip compares against it."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    assert view.set_run(
        {
            "start": {"month": 1, "day": 1, "hour": 0},
            "years": 25,
            "step_minutes": 60,
            "linked": True,
            "curve": 0,
            "hours": [0],
            "runs": 365,
            "n_ops": 2,
            "steps": 100,
            "censored": 0,
            "curves": [
                {
                    "downtime": [0.0, 1.0],
                    "probability": [0.0, 1.0],
                    "lower": [0.0, 1.0],
                    "upper": [0.0, 1.0],
                    "n": 365,
                }
            ],
        }
    ) is True
    assert view.stale_changes() == []
    assert view._stale_banner.isHidden() is True

    # A file written before the monthly analysis was kept carries no monthly block:
    # the frame beside the table stays empty, and its buttons grey with it.
    assert view.has_monthly is False
    assert view.monthly_export_button.isEnabled() is False
    assert view.monthly_heat_check.isEnabled() is False

    # The inputs the file came back with are its reference point: a plan edited
    # over a restored table is named above it, like any other run.
    view.set_inputs(view.series, TaskSequence([first]))
    assert 'task "Install turbine" was removed' in view._stale_detail.text()
    assert view._stale_banner.isHidden() is False

    # *Run Simulation* replaces the stored table with a computed one.
    assert view.run_simulation() is True
    assert view._restored is None
    assert view.stale_changes() == []
    assert view._stale_banner.isHidden() is True
    window.close()


def test_a_restored_run_brings_its_monthly_numbers(qapp, tmp_path, monkeypatch):
    """A project file carries the monthly analysis too: reopening fills the frame.

    No core library and no simulation: the numbers are the file's own, at the one
    percentile it kept, and the scope picker is a lookup over them.
    """
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    points = 4

    def stored_scope(index: int) -> dict:
        """One scope: a hundred per scope, so the columns say which one it is."""
        rows = [
            [
                float(100 * (index + 1) + month * points + column)
                for column in range(points)
            ]
            for month in range(12)
        ]
        rows[0][1] = None  # a point no simulated year answered
        return {header: [list(row) for row in rows] for header in MONTHLY_HEADERS[1:]}

    scopes = [stored_scope(index) for index in range(view.op_combo.count())]
    assert len(scopes) >= 3
    assert view.set_run(
        {
            "start": {"month": 1, "day": 1, "hour": 0},
            "years": 25,
            "step_minutes": 60,
            "linked": True,
            "curve": 0,
            "points_per_month": points,
            "hours": [0],
            "runs": 365,
            "n_ops": 2,
            "steps": 100,
            "censored": 0,
            "curves": [
                {
                    "downtime": [0.0, 1.0],
                    "probability": [0.0, 1.0],
                    "lower": [0.0, 1.0],
                    "upper": [0.0, 1.0],
                    "n": 365,
                }
            ],
            "monthly": {"level": 90.0, "scope": 1, "scopes": scopes},
        }
    ) is True

    # The frame shows the numbers the file kept, at the scope and the percentile
    # it kept them at - the table above it is the file's too.
    assert view.has_run is True
    assert view.has_monthly is True
    assert view.monthly_level() == 90.0
    assert view.op_combo.currentIndex() == 1
    assert view.monthly_table.rowCount() == 12 * points
    assert view.monthly_table.item(0, 0).text() == "1 January"
    assert view.monthly_table.item(0, 1).text() == "200.00"
    assert view.monthly_table.item(1, 1).text() == ""  # the point left null
    assert view.monthly_table.item(2, 1).text() == "202.00"
    # Its export and its three ramps follow those numbers, without a run behind
    # them; another percentile is what needs the years, and this file kept no
    # curves for the graph either.
    assert view.monthly_export_button.isEnabled() is True
    assert view.monthly_heat_check.isEnabled() is True
    assert set(view._monthly_grid) == set(MONTHLY_HEADERS[1:])
    assert view.daily_button.isEnabled() is False
    assert view.percentile_combo.isEnabled() is False
    assert "The monthly analysis needs the simulated years" not in (
        view.log.toPlainText()
    )

    # The scope picker is a lookup, never a simulation.
    def refuse(*_args, **_kwargs):
        raise AssertionError("a stored monthly analysis is read, not simulated")

    monkeypatch.setattr(view, "run_simulation", refuse)
    monkeypatch.setattr(view, "_sweep", refuse)
    last = view.op_combo.count() - 1
    view.op_combo.setCurrentIndex(last)
    assert view.monthly_table.item(2, 1).text() == f"{100 * (last + 1) + 2}.00"

    # Another percentile is not in the file: the frame goes blank rather than
    # relabelling the one percentile it kept, and comes back with the right one.
    view.percentile_combo.setCurrentIndex(list(daily.DAILY_PERCENTILES).index(50.0))
    assert view._monthly_grid is None
    assert view.monthly_table.item(2, 1).text() == ""
    # A frame with nothing in it has nothing to export or shade, and greys both.
    assert view.monthly_export_button.isEnabled() is False
    assert view.monthly_heat_check.isEnabled() is False
    view.percentile_combo.setCurrentIndex(list(daily.DAILY_PERCENTILES).index(90.0))
    assert view.monthly_table.item(2, 1).text() == f"{100 * (last + 1) + 2}.00"
    assert view.monthly_export_button.isEnabled() is True

    # The export writes the stored numbers, digit for digit.
    target = tmp_path / "monthly_restored.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(target), "CSV files (*.csv)"),
    )
    assert view._export_monthly() == target
    frame = pd.read_csv(target)
    assert list(frame.columns) == list(MONTHLY_HEADERS)
    assert len(frame) == 12 * points
    assert frame[MONTHLY_HEADERS[1]].iloc[2] == 100 * (last + 1) + 2
    assert pd.isna(frame[MONTHLY_HEADERS[1]].iloc[1])
    window.close()


def test_a_restored_run_opens_its_daily_graph(qapp, monkeypatch):
    """A project file carries the graph's six curves: *Show graph* opens on reopening.

    No core library and no simulation: the curves are the file's own, the way its
    monthly numbers are, and both combos stay lookups into them.
    """
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    points = 4
    levels = [float(level) for level in daily.DAILY_PERCENTILES]

    def value(metric_index: int, scope: int, level: float, day: int) -> float:
        """One number of the block: it names its scope, its metric and its level."""
        return 1.0 + 0.3 * metric_index + scope + level / 10.0 + day / 100.0

    def stored_curves(metric: str, metric_index: int, scope: int) -> dict:
        rows = [
            [value(metric_index, scope, level, day) for level in levels]
            for day in range(12 * points)
        ]
        rows[0][1] = None  # the median of the first point: no year answered it
        return {
            "metric": metric,
            "label": view.op_combo.itemText(scope),
            "levels": list(levels),
            "points_per_month": points,
            "source": "the 25 simulated year(s) of the 00:00 run of every day",
            "values": rows,
        }

    block = [
        {
            metric: stored_curves(metric, index, scope)
            for index, metric in enumerate(daily.METRICS)
        }
        for scope in range(view.op_combo.count())
    ]
    assert len(block) >= 3
    assert view.set_run(
        {
            "start": {"month": 1, "day": 1, "hour": 0},
            "years": 25,
            "step_minutes": 60,
            "linked": True,
            "curve": 0,
            "points_per_month": points,
            "hours": [0],
            "runs": 365,
            "n_ops": 2,
            "steps": 100,
            "censored": 0,
            "curves": [
                {
                    "downtime": [0.0, 1.0],
                    "probability": [0.0, 1.0],
                    "lower": [0.0, 1.0],
                    "upper": [0.0, 1.0],
                    "n": 365,
                }
            ],
            "daily": block,
        }
    ) is True

    # Nothing has been run, and the graph is live: the file kept its curves. It
    # does not need the monthly frame either - this file kept no monthly numbers.
    assert view.has_run is True
    assert view.has_monthly is False
    assert view.has_daily is True
    assert view.daily_button.isEnabled() is True
    assert view.percentile_combo.isEnabled() is False
    curves = view.daily_curves(daily.DOWNTIME_METRIC, 1)
    assert curves.label == view.op_combo.itemText(1)
    assert curves.points_per_month == points
    assert curves.points == daily.points_of_year(points)
    assert curves.source == "the 25 simulated year(s) of the 00:00 run of every day"
    assert "The daily graph comes back the same way" in view.log.toPlainText()

    # The window draws the file's numbers, and reading them simulates nothing.
    sweeps: list = []
    monkeypatch.setattr(view, "_sweep", lambda *_args: sweeps.append(1))
    dialog = view._show_daily_chart()
    try:
        assert dialog.isVisible() is True
        assert [
            dialog.scope_combo.itemText(index)
            for index in range(dialog.scope_combo.count())
        ] == view.daily_scopes()
        median = dialog.curve_series["P50"]
        # Every point but the one left null, straight from the block. The window
        # opens on the whole project, which is scope 0 of the block.
        assert median.count() == len(curves.points) - 1
        project = view.daily_curves(daily.DOWNTIME_METRIC, 0)
        np.testing.assert_allclose(
            [point.y() for point in median.points()], project.drawn(50.0)[1]
        )
        # Another scope is another entry of the same block: same window, redrawn.
        dialog.scope_combo.setCurrentIndex(2)
        task = view.daily_curves(daily.DOWNTIME_METRIC, 2)
        np.testing.assert_allclose(
            [point.y() for point in median.points()], task.drawn(50.0)[1]
        )
        assert task.drawn(50.0)[1][0] > project.drawn(50.0)[1][0]
        # And another metric is the same scope's other entry.
        dialog.metric_combo.setCurrentIndex(len(daily.METRICS) - 1)
        assert dialog.axis_y.titleText() == daily.WORKABILITY_METRIC
        share = view.daily_curves(daily.WORKABILITY_METRIC, 2)
        np.testing.assert_allclose(
            [point.y() for point in median.points()], share.drawn(50.0)[1]
        )
        assert sweeps == []
        # Writing the session again keeps the block it was read from.
        assert view.run_state()["daily"] == block
    finally:
        dialog.close()
        window.close()


@needs_core
def test_a_real_run_writes_the_graph_and_reads_it_back(qapp, monkeypatch):
    """What a sweep writes is what a second tab draws - without simulating again."""
    window = MainWindow()
    view = window.downtime_view
    first, second = _downtime_tasks()
    view.set_inputs(_downtime_series(), TaskSequence([first, second]))
    view.settings.years = 50
    assert view._sweep(1) is True

    run = view.run_state()
    points = view.points_per_month()
    block = run["daily"]
    assert len(block) == view.op_combo.count() == 3
    for entry in block:
        for metric in daily.METRICS:
            stored = entry[metric]
            assert stored["metric"] == metric
            assert stored["levels"] == [
                float(level) for level in daily.DAILY_PERCENTILES
            ]
            assert stored["points_per_month"] == points
            assert len(stored["values"]) == len(daily.points_of_year(points))
            assert all(
                len(row) == len(daily.DAILY_PERCENTILES)
                for row in stored["values"]
            )
    live = {
        (metric, scope): view.daily_curves(metric, scope)
        for metric in daily.METRICS
        for scope in range(3)
    }

    # A second tab, given only the file's block, draws the same curves.
    other = MainWindow()
    reopened = other.downtime_view
    reopened.set_inputs(_downtime_series(), TaskSequence([first, second]))
    assert reopened.daily_button.isEnabled() is False  # nothing run here yet
    assert reopened.set_run(run) is True

    def refuse(*_args, **_kwargs):
        raise AssertionError("a stored graph is read, not simulated")

    monkeypatch.setattr(reopened, "_sweep", refuse)
    monkeypatch.setattr(reopened, "run_simulation", refuse)
    assert reopened.has_daily is True
    assert reopened.daily_button.isEnabled() is True
    for scope in range(3):
        for metric in daily.METRICS:
            stored = reopened.daily_curves(metric, scope)
            assert stored.label == live[(metric, scope)].label
            assert stored.source == live[(metric, scope)].source
            np.testing.assert_allclose(
                stored.values, live[(metric, scope)].values, equal_nan=True
            )
    dialog = reopened._show_daily_chart()
    assert dialog.isVisible() is True
    dialog.close()
    window.close()
    other.close()


def test_the_activity_grid_opens_from_its_table_cell(qapp, monkeypatch):
    """Roadmap §7 through the real window: double click the cell, get the task's grid."""
    window = MainWindow()
    view = window.activity_view
    first, second = _downtime_tasks()
    view.set_sequence(TaskSequence([first, second]))
    opened: list[HsTpTable] = []

    def fake_exec(self) -> int:
        opened.append(self.grid.to_table())
        # The click a user would make: close the last Hs band, then accept.
        grid = self.grid
        for column in range(grid.table.columnCount()):
            grid.table.item(grid.table.rowCount() - 1, column).setCheckState(
                Qt.CheckState.Unchecked
            )
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(HsTpDialog, "exec", fake_exec)

    row = view.table_model.index(1, GRID_COLUMN)
    assert view.table_model.data(row) == "3 Hs x 1 Tp"  # Hs first, as the panel reads it
    view.table.selectRow(1)
    view.table.activated.emit(row)

    assert opened == [second.hs_tp_table]  # the task's own grid came up
    edited = view.sequence[1]
    assert edited.uid == second.uid and edited.name == "Install turbine"
    assert edited.hs_tp_table.is_workable(1.25, 5.0) is False  # the band was closed
    assert edited.hs_tp_table.is_workable(0.25, 5.0) is True
    # The panel offers the same way in, and it went through the same commit path.
    assert view.detail.grid_button.text() == "Edit grid..."
    window.close()


def test_the_activity_gantt_keeps_its_ruler_above_the_rows(qapp):
    """The tab's chart: the hours pinned above the rows, and one bar for the zoom."""
    window = MainWindow()
    window.resize(1100, 820)
    window.show()
    qapp.processEvents()
    view = window.activity_view
    window.tabs.setCurrentWidget(view)  # the page has to be laid out to be measured
    qapp.processEvents()
    panel = view.gantt
    assert panel.timeline is view.timeline  # one Gantt, reached by either name
    assert panel.ruler.timeline is view.timeline  # the ruler draws that Gantt's axis
    assert panel.bar.isHidden() is True  # nothing is zoomed, so no bar to drag

    first, second = _downtime_tasks()
    view.set_sequence(TaskSequence([first, second]))
    qapp.processEvents()
    assert view.timeline.zoom == pytest.approx(1.0)  # the whole plan, opening a plan

    view.zoom_in_button.click()
    qapp.processEvents()
    assert view.timeline.zoom > 1.0
    assert panel.bar.isHidden() is False  # part of the plan left the window

    view.fit_button.click()
    qapp.processEvents()
    assert view.timeline.zoom == pytest.approx(1.0)
    assert panel.bar.isHidden() is True  # and the bar goes away with the overflow
    window.close()


# -- filling the gaps on the import tab (roadmap §3) ------------------------
def _gap_csv(path, hours=(3, 4), span=10):
    """Hourly Hs/Tp/wind record with the given hours of the span left out.

    ``Hs`` rises by 0.1 m an hour, so a spline through the samples gives a known
    value for an hour the file does not have (hour 3 of the default fixture is
    1.3 m), and every measured sample keeps its own value.
    """
    kept = [hour for hour in range(span) if hour not in set(hours)]
    csv = path / "gapped.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=span, freq="h")[kept],
            "Hs": [1.0 + 0.1 * hour for hour in kept],
            "Tp": [6.0 + 0.1 * hour for hour in kept],
            "Windspeed": [5.0 + 0.1 * hour for hour in kept],
        }
    ).to_csv(csv, index=False)
    return csv


def _load_gapped(window, tmp_path, hours=(3, 4), span=10):
    """Import a record with a hole in it and return the import view."""
    csv = _gap_csv(tmp_path, hours, span)
    window.import_view.path_edit.setText(str(csv))
    window.import_view._load()
    return window.import_view


def test_a_gapped_record_is_offered_a_fill_on_load(qapp, tmp_path):
    """The strip says what the gap is and what filling it would mean."""
    window = MainWindow()
    view = _load_gapped(window, tmp_path, hours=(3,))  # 10 hourly samples, 3 missing

    assert view.preview_model.rowCount() == 9
    assert view.series.has_errors is True  # the gap refuses the analysis
    assert "Loaded with ERRORS" in view.status_label.text()

    # The strip names the record's own step first: it is the grid the fill lands on.
    assert view.proposal.isHidden() is False
    assert view._proposal_kind == "gaps"
    text = view.proposal_label.text()
    assert (
        "The record is 1 h apart and has 1 gap(s) - about 1 missing sample(s), the "
        "longest 1 h" in text
    )
    # ...then what one press will do, by class of hole. There is no limit to raise.
    assert "the 1 gap(s) of up to 24 h (1 sample(s)) are interpolated by cubic" in text
    assert "Filling them keeps that interval exactly" in text
    assert "not measured" in text
    assert "disk is not changed" in text
    assert view.dismiss_button.text() == "Not now"

    assert view.fill_button.text() == "Fill gaps"
    assert view.fill_button.isEnabled() is True
    window.close()


def _two_year_csv(path, name="two_years.csv"):
    """4-hourly record over two calendar years, with one small and one wide hole.

    The first year is what the wide hole is filled from - the same day and hour of
    the year before - while the 4 h hole is read off its own neighbours.
    """
    grid = pd.date_range("2019-01-01", "2020-12-31 20:00", freq="4h")
    hole = (grid == pd.Timestamp("2020-03-01 04:00")) | (
        (grid >= pd.Timestamp("2020-07-01")) & (grid < pd.Timestamp("2020-07-03"))
    )
    csv = path / name
    pd.DataFrame(
        {
            "timestamp": grid[~hole],
            "Hs": [1.0 + day / 100.0 for day in grid.day[~hole]],
            "Tp": [6.0 + day / 100.0 for day in grid.day[~hole]],
        }
    ).to_csv(csv, index=False)
    return csv, grid


def test_one_press_fills_the_small_and_the_wide_holes(qapp, tmp_path, monkeypatch):
    """The record decides the method: nothing is asked, and nothing is left over."""
    csv, grid = _two_year_csv(tmp_path)
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    gaps = find_gaps(view.series)
    assert [gap.hours for gap in gaps] == [4.0, 48.0]
    assert [gap.is_wide for gap in gaps] == [False, True]
    assert view.proposal.isHidden() is False
    text = view.proposal_label.text()
    assert "the 1 wider one(s) (12 sample(s)) are taken from the record's other" in text

    # No limit, so no question: the press cannot be stopped by a dialog.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *args: pytest.fail("the fill asks nothing any more")),
    )
    view.fill_button.click()

    assert view.preview_model.rowCount() == len(grid)  # the whole two-year 4 h grid
    assert view.series.has_errors is False
    assert view._fill_gaps is True
    status = view.status_label.text()
    assert "1 interpolated by spline" in status
    assert "12 taken from the record's other years" in status
    assert view._default_save_path().name == "two_years_filled.csv"
    window.close()


def test_a_record_shorter_than_a_year_still_gets_its_outage_filled(qapp, tmp_path):
    """An outage has nothing above it to raise: the fill bridges it and says how."""
    csv = _record_csv(tmp_path, "long_outage.csv", [0, 1, 817])
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    (gap,) = find_gaps(view.series)
    assert gap.hours == 815.0  # 816 h between the neighbours, one of them observed
    assert gap.is_wide is True

    view.fill_button.click()

    assert view.preview_model.rowCount() == 818  # the whole 0-817 h span, hourly
    assert view.series.has_errors is False
    assert "815 bridged by a line" in view.status_label.text()
    window.close()


def test_not_now_keeps_the_gaps_and_says_so(qapp, tmp_path):
    """*Not now* only puts the strip away: the record is as measured."""
    window = MainWindow()
    view = _load_gapped(window, tmp_path)

    view.dismiss_button.click()

    assert view.proposal.isHidden() is True
    assert view._proposal_kind == ""
    assert view.status_label.text() == (
        "The gaps are kept: the record stays an error until they are filled "
        "with *Fill gaps*."
    )
    assert view.preview_model.rowCount() == 8
    assert view.series.has_errors is True
    assert view._fill_gaps is False
    window.close()


def test_filling_the_gaps_shows_the_interpolated_record_and_takes_it_back(
    qapp, tmp_path
):
    """The button switches the record, and the analysis tabs follow it."""
    window = MainWindow()
    view = _load_gapped(window, tmp_path)  # two of the ten hours missing

    view.fill_button.click()  # one press: no limit to set first

    # The record's own interval, stretched over the same span: the two missing
    # samples are back and the gap is no longer an error.
    assert view.preview_model.rowCount() == 10
    assert view.series.has_errors is False
    assert view._fill_gaps is True
    assert view.fill_button.text() == "Undo gap filling"
    # Interpolated, not measured: a warning says so, and the value is the spline's.
    assert any(
        "interpolated by cubic spline" in issue.message for issue in view.series.issues
    )
    np.testing.assert_allclose(view.series.hs[[3, 4]], [1.3, 1.4])
    np.testing.assert_allclose(view.series.hs[5], 1.5)  # measured, untouched
    status = view.status_label.text()
    assert "Loaded 10 samples with warnings (step 1 h)" in status
    assert (
        "Filled 1 gap(s): 2 sample(s) on the record's own 1 h grid - 2 interpolated "
        "by spline."
    ) in status
    # Both analysis tabs analyse the filled record, and the save name says so.
    assert window.exceedance_view.series is view.series
    assert window.hstp_view.series is view.series
    assert view._default_save_path().name == "gapped_filled.csv"

    view.fill_button.click()

    # Back to the measured record: the gap is an error again, and the plain name.
    assert view.preview_model.rowCount() == 8
    assert view.series.has_errors is True
    assert view._fill_gaps is False
    assert view.fill_button.text() == "Fill gaps"
    assert view._default_save_path().name == "gapped_rd.csv"
    window.close()


def _record_csv(path, name, hours):
    """Record with one sample per entry of ``hours`` (hours since 2020-01-01).

    The interval is whatever the entries imply, so a coarse (3 h) record and an
    outage of hundreds of hours come from the same helper.
    """
    csv = path / name
    pd.DataFrame(
        {
            "timestamp": pd.Timestamp("2020-01-01") + pd.to_timedelta(hours, unit="h"),
            "Hs": [1.0 + 0.1 * hour for hour in hours],
            "Tp": [6.0 + 0.1 * hour for hour in hours],
        }
    ).to_csv(csv, index=False)
    return csv


def test_filling_a_coarse_record_is_followed_by_the_hourly_offer(qapp, tmp_path):
    """The gaps come first, and the record made resampleable is offered the grid."""
    # A 3-hourly record with one sample missing: filling it leaves it 3-hourly.
    csv = _record_csv(tmp_path, "coarse.csv", [0, 3, 6, 9, 15, 18, 21])
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    # The gaps are what stops everything else, so that is what the strip says first.
    assert view._proposal_kind == "gaps"
    assert view.proposal.isHidden() is False

    view.fill_button.click()

    assert view.preview_model.rowCount() == 8  # 0-21 h every 3 h
    assert view.series.has_errors is False
    # The filled record is still coarser than the model's timestep, so the strip
    # now offers the hourly grid in its place.
    assert view._proposal_kind == "grid"
    assert view.proposal.isHidden() is False
    text = view.proposal_label.text()
    assert "count as 2 steps" in text
    assert "Resample the record to a 1 h grid by cubic spline?" in text
    window.close()


def test_a_record_without_gaps_has_nothing_to_fill(qapp, tmp_path):
    """No hole, no button, and pressing it anyway explains itself."""
    csv = _record_csv(tmp_path, "regular.csv", [0, 1, 2, 3])
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.series.has_errors is False
    assert view.proposal.isHidden() is True  # no strip on a sound record
    assert view._proposal_kind == ""
    assert view.fill_button.isEnabled() is False
    # A greyed button carries its reason in the tooltip, ahead of what it would do.
    assert view.fill_button.toolTip() == (
        "This record has no gaps to fill: its samples are already one interval "
        "apart.\n\n" + view.FILL_HINT
    )

    view._on_fill_clicked()  # what a disabled button cannot deliver

    assert view.status_label.text() == (
        "This record has no gaps to fill: its samples are already one interval apart."
    )
    assert view.preview_model.rowCount() == 4
    assert view._fill_gaps is False
    window.close()


def test_a_record_off_the_grid_says_why_it_cannot_be_filled(qapp, tmp_path):
    """Samples that carry minutes: no grid to fill on, and the tab says so.

    This is the shape the NOAA hindcast had before the merge tool stamped its
    hours: an hour with a second row at ``:30``, so a 30 min step sits beside the
    1 h ones. *Fill gaps* greys out - and the refusal names the axis instead of
    pretending the record has no gaps (it has one, 04:00 - 07:00).
    """
    csv = tmp_path / "off_grid.csv"
    pd.DataFrame(
        {
            "timestamp": pd.to_datetime(
                [
                    "2020-01-01 00:00",
                    "2020-01-01 01:00",
                    "2020-01-01 02:00",
                    "2020-01-01 02:30",
                    "2020-01-01 03:00",
                    "2020-01-01 04:00",
                    "2020-01-01 07:00",
                ]
            ),
            "Hs": np.arange(7.0),
        }
    ).to_csv(csv, index=False)
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.series.has_errors is True
    assert view.fill_button.isEnabled() is False
    assert view.proposal.isHidden() is True  # nothing the tab could offer to act on
    reason = (
        "The samples are not evenly spaced: 2 of the 6 step(s) are not a whole "
        "number of the record's 1 h interval (the shortest is 30 min), so filling "
        "the gaps would have to move the samples."
    )
    assert view.fill_button.toolTip() == f"{reason}\n\n{view.FILL_HINT}"

    view._on_fill_clicked()

    assert view.status_label.text() == reason
    assert view.preview_model.rowCount() == 7
    assert view._fill_gaps is False
    window.close()


def test_row_deletion_is_refused_while_the_fill_is_shown(qapp, tmp_path):
    """An interpolated sample is not a sample of the file, so it cannot be dropped."""
    window = MainWindow()
    view = _load_gapped(window, tmp_path)
    view.fill_button.click()  # the two missing samples of the fixture come back

    view.preview.selectRow(1)
    view._delete_selected_rows()

    assert view.status_label.text() == (
        "The filled gaps are interpolated: press *Undo gap filling* to delete "
        "samples of the file itself."
    )
    assert view.preview_model.rowCount() == 10
    assert not view._excluded_rows

    # Undo the fill and the very same deletion goes through.
    view.fill_button.click()
    view.preview.selectRow(0)
    view._delete_selected_rows()

    assert view.preview_model.rowCount() == 7  # 8 measured samples, one dropped
    assert "1 row(s) deleted" in view.status_label.text()
    window.close()


# -- the *Edit* frame and *Remove Negatives* --------------------------------
def _negatives_csv(
    path,
    hs_rows=(2,),
    wind_rows=(),
    name="negatives.csv",
    freq="h",
    count=6,
):
    """Record of ``count`` samples ``freq`` apart, the named rows negative."""
    hs = [1.0 + 0.1 * row for row in range(count)]
    wind = [5.0 + 0.1 * row for row in range(count)]
    for row in hs_rows:
        hs[row] = -0.1
    for row in wind_rows:
        wind[row] = -1.0
    csv = path / name
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=count, freq=freq),
            "Hs": hs,
            "Windspeed": wind,
        }
    ).to_csv(csv, index=False)
    return csv


def test_the_edit_frame_stands_beside_the_column_mapping(qapp):
    """The *Edit* buttons are a column beside the mapping, not a row above it."""
    window = MainWindow()
    window.show()  # shown so the layouts have real geometries
    qapp.processEvents()
    view = window.import_view
    mapping = view.mapping_group.geometry()
    edits = view.edit_group.geometry()

    # Side by side on one row: the mapping keeps the width (a form against a column
    # of four buttons) and the edit frame stands at its right, sharing its height.
    assert edits.left() >= mapping.right()
    assert edits.top() == mapping.top()
    assert edits.bottom() == mapping.bottom()
    assert mapping.width() > edits.width()

    # Stacked top down: one button under the next, all at the same x.
    buttons = [
        view.fill_button,
        view.resample_button,
        view.remove_negatives_button,
        view.remove_above_button,
    ]
    tops = [button.geometry().top() for button in buttons]
    assert tops == sorted(tops)
    assert len(set(tops)) == len(buttons)
    assert len({button.geometry().left() for button in buttons}) == 1
    window.close()
    window.deleteLater()
    qapp.processEvents()


def test_the_import_edits_sit_in_one_frame_named_edit(qapp, tmp_path):
    """The two switches and the two deletions share the *Edit* frame."""
    window = MainWindow()
    view = window.import_view
    frame = view.fill_button.parent()
    assert isinstance(frame, QGroupBox)
    assert frame is view.edit_group
    assert frame.title() == "Edit"
    # One frame, four buttons, in the order a record is prepared in.
    assert [button.text() for button in frame.findChildren(QPushButton)] == [
        "Fill gaps",
        "Resample to 1 h",
        "Remove Negatives",
        "Remove above",
    ]
    assert view.remove_negatives_button.toolTip() == view.REMOVE_NEGATIVES_HINT
    assert view.remove_negatives_button.isEnabled() is False  # nothing loaded yet
    assert view.remove_above_button.toolTip() == view.REMOVE_ABOVE_HINT
    assert view.remove_above_button.isEnabled() is False  # nothing to cut yet

    csv = _negatives_csv(tmp_path, hs_rows=(2,), wind_rows=(4,))
    view.path_edit.setText(str(csv))
    view._load()

    assert view.remove_negatives_button.isEnabled() is True
    assert view.remove_negatives_button.toolTip() == view.REMOVE_NEGATIVES_HINT
    # *Remove above* has something to compare a value with as soon as a record is on
    # screen: which quantity and which value is asked for after the press.
    assert view.remove_above_button.isEnabled() is True
    assert view.remove_above_button.toolTip() == view.REMOVE_ABOVE_HINT
    window.close()


def test_remove_negatives_deletes_every_row_that_holds_one(qapp, tmp_path):
    """One press drops each row with a value below zero, in memory only."""
    csv = _negatives_csv(tmp_path, hs_rows=(1, 4), wind_rows=(2,))
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.preview_model.rowCount() == 6
    assert view.series.negative_mask().tolist() == [
        False,
        True,
        True,
        False,
        True,
        False,
    ]

    view.remove_negatives_button.click()

    assert view.preview_model.rowCount() == 3
    assert "3 row(s) deleted" in view.status_label.text()
    assert not view.series.negative_mask().any()
    assert not any("negative" in issue.message for issue in view.series.issues)
    # The file on disk is untouched: only the preview was edited.
    assert len(pd.read_csv(csv)) == 6

    # A second press finds nothing below zero and says so - and the button itself has
    # gone grey, with the reason in its tooltip: there is nothing left to clean.
    assert view.remove_negatives_button.isEnabled() is False
    assert view.remove_negatives_button.toolTip() == (
        "This record holds no value below zero in Hs, Tp, wind speed or current, "
        "so there is nothing to remove.\n\n" + view.REMOVE_NEGATIVES_HINT
    )

    view._on_remove_negatives_clicked()  # what a disabled button cannot deliver

    assert view.status_label.text() == (
        "No sample holds a negative value: nothing was deleted."
    )
    assert view.preview_model.rowCount() == 3

    # A context-menu restore is the way back, like any other deletion - and the
    # button is live again once a row below zero is back on the record.
    view._restore_deleted_rows()
    assert view.preview_model.rowCount() == 6
    assert view.remove_negatives_button.isEnabled() is True
    assert view.remove_negatives_button.toolTip() == view.REMOVE_NEGATIVES_HINT
    window.close()


def test_remove_negatives_is_greyed_when_no_value_is_below_zero(qapp, tmp_path):
    """Nothing below zero is nothing to delete: the button waits and says why."""
    csv = _negatives_csv(tmp_path, hs_rows=(), wind_rows=(), name="clean.csv")
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.preview_model.rowCount() == 6
    assert not view.series.negative_mask().any()
    assert view.remove_negatives_button.isEnabled() is False
    assert view.remove_negatives_button.toolTip() == (
        "This record holds no value below zero in Hs, Tp, wind speed or current, "
        "so there is nothing to remove.\n\n" + view.REMOVE_NEGATIVES_HINT
    )

    view._on_remove_negatives_clicked()  # what a disabled button cannot deliver

    assert view.status_label.text() == (
        "No sample holds a negative value: nothing was deleted."
    )
    assert view.preview_model.rowCount() == 6
    assert not view._excluded_rows
    window.close()


def test_remove_negatives_needs_the_measured_record(qapp, tmp_path):
    """An interpolated hour is not a sample of the file, so it cannot be dropped."""
    csv = _negatives_csv(tmp_path, hs_rows=(2,), name="coarse.csv", freq="3h")
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    view.resample_button.click()  # a 3 h record is offered the model's 1 h grid
    assert view._hourly is True
    assert view.remove_negatives_button.isEnabled() is False
    assert view.remove_negatives_button.toolTip() == (
        "The 1 h grid is interpolated: press *Use original record* to delete "
        "samples of the file itself.\n\n" + view.REMOVE_NEGATIVES_HINT
    )

    view._on_remove_negatives_clicked()  # what a disabled button cannot deliver

    assert view.status_label.text().startswith("The 1 h grid is interpolated")
    assert not view._excluded_rows

    # Back to the measured samples, and the very same press goes through.
    view.resample_button.click()
    assert view._hourly is False
    assert view.remove_negatives_button.isEnabled() is True
    view.remove_negatives_button.click()

    assert view.preview_model.rowCount() == 5
    assert "1 row(s) deleted" in view.status_label.text()
    window.close()


def test_an_all_negative_record_keeps_one_sample(qapp, tmp_path):
    """Deleting every row would leave no record at all, so nothing is deleted."""
    csv = _negatives_csv(
        tmp_path, hs_rows=(0, 1, 2), name="all_negative.csv", count=3
    )
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    view.remove_negatives_button.click()

    assert view.status_label.text() == (
        "Every row holds a negative value - at least one sample must remain, so "
        "nothing was deleted."
    )
    assert view.preview_model.rowCount() == 3
    assert not view._excluded_rows
    window.close()


# -- the other deletion: *Remove above* a value the user picks ----------------
def _sentinel_csv(path, hs_rows=(1,), name="sentinel.csv", count=6):
    """Record of ``count`` hourly samples whose Hs climbs - with a 99 m where the
    hindcast has no measurement (``hs_rows``), which is what *Remove above* is for."""
    hs = [1.0 + 0.1 * row for row in range(count)]
    for row in hs_rows:
        hs[row] = 99.0
    csv = path / name
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=count, freq="h"),
            "Hs": hs,
            "Tp": [6.0 + 0.1 * row for row in range(count)],
            "Windspeed": [5.0 + 0.1 * row for row in range(count)],
        }
    ).to_csv(csv, index=False)
    return csv


def test_the_remove_above_dialog_counts_and_gates_the_deletion(qapp):
    """The dialog reads a quantity and a value, and says what the answer would drop."""
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="h"),
        hs=np.array([1.0, 2.0, 2.5, 3.0]),
        tp=np.array([6.0, 7.0, 8.0, 6.5]),
        wind_speed=None,
    )
    dialog = RemoveAboveDialog(series)

    # Only the record's own quantities are offered, in the tab's order, and the value
    # carries the unit of the chosen one.
    assert [
        dialog.field_combo.itemData(index)
        for index in range(dialog.field_combo.count())
    ] == ["hs", "tp"]
    assert dialog.field_combo.currentText() == "Hs - wave height (m)"
    assert dialog.value_spin.suffix() == " m"

    # At 0 every sample is at or above the value: an accepted *OK* would empty the
    # record, so the button waits and the line under it says why.
    assert dialog.value_spin.value() == 0.0
    assert dialog.ok_button.isEnabled() is False
    assert dialog.info_label.text() == (
        "Every sample holds Hs at or above 0 m - at least one sample must remain."
    )
    assert dialog.choice() is None

    # A value between the samples counts the rows it would delete (the one sitting on
    # it included).
    dialog.value_spin.setValue(2.0)
    assert dialog.ok_button.isEnabled() is True
    assert dialog.info_label.text() == (
        "3 of 4 row(s) hold Hs at or above 2 m and would be deleted."
    )
    assert dialog.choice() == ("hs", 2.0)

    # A value no sample reaches deletes nothing, so it is refused just the same.
    dialog.value_spin.setValue(99.0)
    assert dialog.ok_button.isEnabled() is False
    assert dialog.info_label.text() == (
        "No sample holds Hs at or above 99 m, so there is nothing to remove."
    )
    assert dialog.choice() is None

    # The unit follows the quantity, and the count follows the unit.
    dialog.field_combo.setCurrentIndex(1)
    assert dialog.value_spin.suffix() == " s"
    dialog.value_spin.setValue(8.0)
    assert dialog.info_label.text() == (
        "1 of 4 row(s) hold Tp at or above 8 s and would be deleted."
    )
    assert dialog.choice() == ("tp", 8.0)
    dialog.deleteLater()


def test_remove_above_deletes_every_row_at_or_above_the_value(
    qapp, tmp_path, monkeypatch
):
    """One choice drops its rows - the sentinels - and leaves the file alone."""
    csv = _sentinel_csv(tmp_path, hs_rows=(1, 4))
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    assert view.preview_model.rowCount() == 6
    assert view.remove_above_button.isEnabled() is True
    assert view.remove_above_button.toolTip() == view.REMOVE_ABOVE_HINT

    def accept(dialog):
        """Answer the dialog the way a user would: Hs, 99 m, *OK*."""
        dialog.field_combo.setCurrentIndex(dialog.field_combo.findData("hs"))
        dialog.value_spin.setValue(99.0)
        assert dialog.ok_button.isEnabled() is True
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(RemoveAboveDialog, "exec", accept)
    view.remove_above_button.click()

    # Both sentinels are gone and the four measured samples are untouched.
    assert view.preview_model.rowCount() == 4
    assert "2 row(s) deleted" in view.status_label.text()
    assert len(view.series) == 4
    assert float(view.series.hs.max()) < 99.0
    # The file on disk is untouched: only the preview was edited.
    assert len(pd.read_csv(csv)) == 6

    # A context-menu restore is the way back, like any other deletion.
    view._restore_deleted_rows()
    assert view.preview_model.rowCount() == 6
    window.close()


def test_a_cancelled_remove_above_deletes_nothing(qapp, tmp_path, monkeypatch):
    """*Cancel* is not a choice: no row is dropped and nothing is recorded."""
    csv = _sentinel_csv(tmp_path)
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    monkeypatch.setattr(
        RemoveAboveDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected
    )
    view.remove_above_button.click()

    assert view.preview_model.rowCount() == 6
    assert not view._excluded_rows
    assert not view.data_notes()  # nothing deleted, so nothing to report
    window.close()


def test_remove_above_needs_the_measured_record(qapp, tmp_path):
    """An interpolated hour is not a sample of the file, so it cannot be dropped."""
    csv = _sentinel_csv(tmp_path, name="coarse.csv")
    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()

    view._hourly = True  # what *Resample to 1 h* turns on, without interpolating
    view._update_series_actions()

    assert view.remove_above_button.isEnabled() is False
    assert view.remove_above_button.toolTip() == (
        "The 1 h grid is interpolated: press *Use original record* to delete "
        "samples of the file itself.\n\n" + view.REMOVE_ABOVE_HINT
    )

    view._on_remove_above_clicked()  # what a disabled button cannot deliver

    assert view.status_label.text().startswith("The 1 h grid is interpolated")
    assert not view._excluded_rows
    window.close()


# -- the Help menu: the application about itself, and the two links out --------


def test_the_help_menu_closes_the_bar(qapp):
    """*Help* sits after *Settings*, with the four items a user may need."""
    window = MainWindow()
    assert [action.text() for action in window.menuBar().actions()][-1] == "&Help"
    help_menu = window.menuBar().actions()[-1].menu()
    assert [action.text() for action in help_menu.actions()] == [
        "&About",
        "&Licence",
        "GitHub &repository",
        "Check for &updates",
    ]
    about, licence, repository, updates = help_menu.actions()
    for action in (about, licence, repository, updates):
        assert action.statusTip()  # the menu bar says what each item does
        # Nothing here reads the record, the plan or the run: no greyed item.
        assert action.isEnabled() is True
    assert window.about_action is about
    assert window.licence_action is licence
    assert window.repository_action is repository
    assert window.update_action is updates
    # The two links name the address they open, so the item explains itself.
    assert REPOSITORY_URL in repository.statusTip()
    assert LATEST_RELEASE_URL in updates.statusTip()
    window.close()


def test_the_about_box_names_the_version_and_the_work(qapp):
    """*Help > About*: the name, the version, the author and what it is for."""
    dialog = AboutDialog()
    assert dialog.windowTitle() == f"About {APP_NAME}"
    assert dialog.name_label.text() == APP_NAME
    assert dialog.version_label.text() == f"Version {__version__}"
    assert dialog.author_label.text() == f"Author: {AUTHOR}"

    # The three identity lines stand under the icon in that order - name, the
    # version this copy runs, then who publishes it.
    header = dialog.layout().itemAt(0).layout()
    identity = header.itemAt(1).layout()
    assert [identity.itemAt(index).widget().text() for index in range(3)] == [
        APP_NAME,
        f"Version {__version__}",
        f"Author: {AUTHOR}",
    ]

    # The summary is prose in paragraphs, one paragraph per subject.
    assert len(PURPOSE_PARAGRAPHS) >= 4
    for paragraph in PURPOSE_PARAGRAPHS:
        assert len(paragraph.split()) >= 20, paragraph
    text = dialog.summary.toPlainText()
    assert text == purpose_summary()
    assert text.count("\n\n") == len(PURPOSE_PARAGRAPHS) - 1  # blank lines between
    # ...and short enough to be read: the brief allows at most 150 lines.
    assert 0 < len(text.splitlines()) <= 150
    assert "GNU General Public License" in text  # what it may be used for
    assert "Markov" in text  # how the downtime is computed

    # A read-only page with one way out: nothing to fill in, nothing to choose.
    assert dialog.summary.isReadOnly() is True
    buttons = dialog.findChildren(QDialogButtonBox)
    assert len(buttons) == 1
    assert [button.text() for button in buttons[0].buttons()] == ["Close"]
    dialog.deleteLater()


def test_the_licence_box_shows_the_file_that_ships(qapp):
    """*Help > Licence*: the ``LICENSE`` text itself, read from the file."""
    dialog = LicenceDialog()
    path = licence_path()
    assert path is not None and path.name == "LICENSE"
    assert dialog.source_path == path
    # Where this machine keeps the file is not on screen: the reader gets the
    # terms, not a folder name.
    assert str(path) not in dialog.path_label.text()
    assert dialog.path_label.isVisibleTo(dialog) is False

    text = dialog.viewer.toPlainText()
    assert text.lstrip().startswith("GNU GENERAL PUBLIC LICENSE")
    assert "Version 3" in text
    assert dialog.viewer.isReadOnly() is True
    # The same words as the file, character for character: nothing is retyped.
    assert text == path.read_text(encoding="utf-8", errors="replace")
    dialog.deleteLater()


def test_a_missing_licence_file_says_so(qapp, monkeypatch):
    """A copy that lost the file explains itself instead of showing nothing."""
    monkeypatch.setattr("app.views.licence_dialog.licence_path", lambda: None)
    dialog = LicenceDialog()
    assert dialog.source_path is None
    assert dialog.viewer.toPlainText() == ""
    assert "was not found" in dialog.intro_label.text()
    # ...and where it looked, which is the one case the hint helps.
    assert "Searched for LICENSE" in dialog.path_label.text()
    assert dialog.path_label.isVisibleTo(dialog) is True
    dialog.deleteLater()


def test_the_two_help_dialogs_open_over_the_window(qapp, monkeypatch):
    """*About* and *Licence* are the window's dialogs, shown and then dropped."""
    window = MainWindow()
    calls = []

    class _StubDialog:
        def __init__(self, parent=None):
            calls.append(("built", parent))

        def exec(self):
            calls.append("shown")

        def deleteLater(self):
            calls.append("dropped")

    monkeypatch.setattr("app.views.main_window.AboutDialog", _StubDialog)
    window.about_action.trigger()
    assert calls == [("built", window), "shown", "dropped"]

    monkeypatch.setattr("app.views.main_window.LicenceDialog", _StubDialog)
    window.licence_action.trigger()
    assert calls[3:] == [("built", window), "shown", "dropped"]
    window.close()


def test_the_two_help_links_open_the_project_and_its_releases(qapp, monkeypatch):
    """The items that leave the application, and what the user is told."""
    window = MainWindow()
    opened = []
    monkeypatch.setattr(
        "app.views.main_window._open_url", lambda url: opened.append(url) or True
    )

    window.repository_action.trigger()
    assert opened == [REPOSITORY_URL]
    assert window.statusBar().currentMessage() == (
        f"Opened the project page: {REPOSITORY_URL}"
    )

    window.update_action.trigger()
    assert opened == [REPOSITORY_URL, LATEST_RELEASE_URL]
    assert window.statusBar().currentMessage() == (
        f"Opened the latest release page: {LATEST_RELEASE_URL}"
    )

    # A machine with no browser is told the address instead of nothing at all.
    monkeypatch.setattr("app.views.main_window._open_url", lambda url: False)
    assert window.check_for_updates() is False
    assert window.statusBar().currentMessage() == (
        f"Could not open the latest release page - visit {LATEST_RELEASE_URL} "
        "in a browser."
    )
    window.close()


# -- the glyphs on the menu bar --------------------------------------------


def _drawn(icon) -> object:
    """The 16 px drawing an icon holds, which is what a menu shows."""
    return icon.pixmap(QSize(16, 16)).toImage()


def _leaf_items(window) -> list:
    """Every action of the bar that is not a menu title, in the bar's order."""
    return [
        action
        for title in window.menuBar().actions()
        for action in title.menu().actions()
    ]


def test_every_menu_item_carries_a_glyph_and_no_title_does(qapp):
    """The bar says what an item does twice: in a word and in a picture."""
    window = MainWindow()
    titles = window.menuBar().actions()
    assert len(titles) == 6
    pictures = []
    for title in titles:
        assert title.icon().isNull() is True, title.text()  # a title is a word
        assert title.menu().actions()
        for action in title.menu().actions():
            assert action.icon().isNull() is False, action.text()
            # Sixteen items, sixteen drawings: no two of them share a picture, so the
            # shape of an entry says which entry it is.
            drawn = _drawn(action.icon())
            if any(drawn == other for other in pictures):
                raise AssertionError(f"{action.text()} repeats another item's glyph")
            pictures.append(drawn)
    assert len(pictures) == 16
    window.close()


def test_a_greyed_out_item_keeps_its_picture(qapp):
    """Four items start greyed out, and a greyed item is still a shape, not a smudge."""
    window = MainWindow()
    greyed = [action for action in _leaf_items(window) if action.isEnabled() is False]
    assert [action.text() for action in greyed] == [
        "Headers && data rows",
        "Save Metocean data",
        "Save Sequence",
        "&Run Simulation",
    ]
    for action in greyed:
        icon = action.icon()
        assert icon.isNull() is False, action.text()
        # The disabled drawing is the one the menu shows, and it is not the normal one
        # faded: it was painted in a colour chosen to read at this stroke width.
        disabled = icon.pixmap(QSize(16, 16), QIcon.Mode.Disabled).toImage()
        assert disabled != _drawn(icon), action.text()
        assert any(
            disabled.pixelColor(x, y).alpha() > 0
            for y in range(disabled.height())
            for x in range(disabled.width())
        ), action.text()
    window.close()


def test_the_bar_repaints_its_glyphs_when_the_palette_changes(qapp):
    """A theme switch reaches the pictures too, and leaves nothing of the old one."""
    window = MainWindow()
    before = _drawn(window.about_action.icon())
    palette = QApplication.instance().palette()
    dark = QPalette(palette)
    dark.setColor(QPalette.ColorRole.Window, QColor("#2b2b2b"))
    dark.setColor(QPalette.ColorRole.Text, QColor("#ffffff"))
    try:
        QApplication.instance().setPalette(dark)
        QApplication.sendEvent(window, QEvent(QEvent.Type.ApplicationPaletteChange))
        assert _drawn(window.about_action.icon()) != before
        # Every item is repainted, not only the one that was looked at.
        assert all(action.icon().isNull() is False for action in _leaf_items(window))
    finally:
        QApplication.instance().setPalette(palette)
        QApplication.sendEvent(window, QEvent(QEvent.Type.ApplicationPaletteChange))
    assert _drawn(window.about_action.icon()) == before
    window.close()
