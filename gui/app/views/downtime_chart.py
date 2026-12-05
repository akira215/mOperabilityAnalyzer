"""Downtime graph: the table of tab 5 drawn as three curves against downtime.

The x axis is the downtime in hours and the y axis its cumulative probability, in
percent, so the graph reads the way the table reads: *no wait at all* at the bottom
left, *every sample waited at most this long* at the top right. Three curves carry
the table's three numbers - the cumulative probability itself (a thicker blue, the
reference line) and the two edges of the DKW 95 % band (green and red, thinner).
Distinct colours rather than a filled band, because the request is one curve per
bound and a reader may want the median alone.

The window follows the pattern of tab 2's graph (:mod:`app.views.exceedance_chart`):
one ``QLineSeries`` per curve, one check box per curve behind a colour swatch instead
of a ``QLegend``, every curve re-checked when the window opens, no animation, and a
``set_table`` that redraws without rebuilding the window.

What it does **not** have is a model of its own. The *Curve* combo, the *Start
date* calendar and the *hour* combo are views of the downtime tab's controls and
write through to them: another curve moves the tab's combo (another column of the
same run, no new simulation), and another day or hour moves the tab's controls,
which re-read the run the tab's sweep already holds and push the new table back
here. Both windows therefore offer the same days - the whole year the model
simulates - and the same hours - only the ones the sweep computed - and there is
one state, in the tab, so the picture and the table beside it cannot disagree.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ..analysis.linked import DOWNTIME_HEADERS, DowntimeTable
from .exceedance_chart import color_swatch

#: The cumulative curve: the reference line, in the blue tab 2 gives January.
CUMULATIVE_COLOR = "#1f77b4"
CUMULATIVE_LINE_WIDTH = 2.0

#: The two edges of the 95 % band: the green and red of the same palette.
LOWER_COLOR = "#2ca02c"
UPPER_COLOR = "#d62728"
BOUND_LINE_WIDTH = 1.2

#: The three curves, in the order of the table's own columns, with their pen.
CURVES: tuple[tuple[str, str, float], ...] = (
    (DOWNTIME_HEADERS[1], CUMULATIVE_COLOR, CUMULATIVE_LINE_WIDTH),
    (DOWNTIME_HEADERS[2], LOWER_COLOR, BOUND_LINE_WIDTH),
    (DOWNTIME_HEADERS[3], UPPER_COLOR, BOUND_LINE_WIDTH),
)

#: The y axis always shows the full 0 - 100 % scale.
Y_AXIS_MAXIMUM = 100.0

#: Labels on the y axis: one every 10 % (0, 10, ... 100), i.e. a grid line per 10 %.
Y_AXIS_TICK_COUNT = 11

#: "About ten" grid lines across the downtime the table reaches - its own last band.
X_AXIS_TICK_COUNT = 11


class DowntimeChartDialog(QDialog):
    """The downtime table's three curves, for the curve and start the tab shows."""

    def __init__(self, tab, parent=None) -> None:
        """``tab`` is the Downtime tab: this window draws what it is showing."""
        super().__init__(parent)
        #: The tab the window draws and writes through to (a ``DowntimeView``).
        self.tab = tab
        #: The table on screen, ``None`` before the tab has run.
        self.table: Optional[DowntimeTable] = None
        #: True while the window copies the tab's state - not a user's choice.
        self._syncing = False
        self._build()
        self._sync_controls()
        self.resize(900, 560)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.addLayout(self._build_controls())

        self.chart = QChart()
        # No animation: another curve or start date must redraw at once.
        self.chart.setAnimationOptions(QChart.AnimationOption.NoAnimation)
        self.chart.setBackgroundRoundness(0)
        # Replaced by the check boxes below: Qt's legend cannot carry controls.
        self.chart.legend().setVisible(False)

        # The axes are created once and re-used by every table, so another curve
        # only has to re-fill the series.
        self.axis_x = QValueAxis()
        self.axis_x.setTickType(QValueAxis.TickType.TicksFixed)
        self.axis_x.setTickCount(X_AXIS_TICK_COUNT)
        self.axis_x.setLabelFormat("%g")
        self.axis_x.setTitleText(DOWNTIME_HEADERS[0])
        self.axis_y = QValueAxis()
        self.axis_y.setRange(0.0, Y_AXIS_MAXIMUM)
        self.axis_y.setTickCount(Y_AXIS_TICK_COUNT)  # 0, 10, 20, ... 100
        self.axis_y.setLabelFormat("%.0f")
        self.axis_y.setTitleText("Cumulative probability (%)")
        self.chart.addAxis(self.axis_x, Qt.AlignmentFlag.AlignBottom)
        self.chart.addAxis(self.axis_y, Qt.AlignmentFlag.AlignLeft)

        # The curves are created once and re-filled by set_table, so the check
        # boxes that name them (and a hidden curve the user chose) survive a redraw.
        self.curve_series: dict[str, QLineSeries] = {}
        self.checkboxes: dict[str, QCheckBox] = {}
        for name, color, width in CURVES:
            series = QLineSeries()
            series.setName(name)
            pen = QPen(QColor(color))
            pen.setWidthF(width)
            series.setPen(pen)
            self.chart.addSeries(series)
            series.attachAxis(self.axis_x)
            series.attachAxis(self.axis_y)
            self.curve_series[name] = series

        self.chart_view = QChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        layout.addWidget(self.chart_view, 1)
        layout.addWidget(self._build_legend())

        bottom = QHBoxLayout()
        bottom.setContentsMargins(12, 0, 12, 0)
        bottom.addWidget(
            QLabel(
                "The band is the Dvoretzky-Kiefer-Wolfowitz 95 % interval of the "
                "cumulative probability."
            )
        )
        bottom.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        layout.addLayout(bottom)

    def _build_controls(self) -> QHBoxLayout:
        """The curve and the start date: the tab's own state, written through."""
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Curve:"))
        self.curve_combo = QComboBox()
        self.curve_combo.setToolTip(
            "What the tab is showing: the sequence's total downtime, the project's "
            "duration, or one task's own downtime."
        )
        self.curve_combo.currentIndexChanged.connect(self._on_curve_changed)
        controls.addWidget(self.curve_combo, 1)

        controls.addWidget(QLabel("Start date:"))
        self.date_edit = QDateEdit()
        self.date_edit.setDisplayFormat("d MMMM")
        self.date_edit.setCalendarPopup(True)
        # The same non-leap year the tab offers: the model has no other.
        self.date_edit.setMinimumDate(self.tab.date_edit.minimumDate())
        self.date_edit.setMaximumDate(self.tab.date_edit.maximumDate())
        self.date_edit.setToolTip(
            "The day of the year to draw: pick it in the calendar. The tab's sweep "
            "computed every day, so another one redraws this window from the run "
            "that is already in memory - no simulation."
        )
        self.date_edit.dateChanged.connect(self._on_start_changed)
        controls.addWidget(self.date_edit)
        self.hour_combo = QComboBox()
        self.hour_combo.setMinimumWidth(80)
        self.hour_combo.setToolTip(
            "The hours the tab's sweep computed, for every day of the year: one "
            "entry per run a day, from 00:00. Only a computed hour can be picked."
        )
        self.hour_combo.currentIndexChanged.connect(self._on_start_changed)
        controls.addWidget(self.hour_combo)
        controls.addStretch(1)
        return controls

    def _build_legend(self) -> QWidget:
        """One check box per curve, behind a swatch of its pen colour."""
        legend = QWidget()
        row = QHBoxLayout(legend)
        row.setContentsMargins(12, 0, 12, 0)
        for name, series in self.curve_series.items():
            box = QCheckBox(name)
            box.setIcon(color_swatch(series.pen().color().name()))
            box.setToolTip(f"Show or hide the {name} curve.")
            box.setChecked(True)
            box.toggled.connect(
                lambda checked, key=name: self._set_series_shown(key, checked)
            )
            self.checkboxes[name] = box
            row.addWidget(box)
        row.addStretch(1)
        return legend

    # -- drawing -----------------------------------------------------------

    def set_table(self, table: Optional[DowntimeTable]) -> None:
        """Draw ``table`` in place (the tab calls this on every run and curve)."""
        self.table = table
        self._sync_controls()
        label = self._label()
        self.setWindowTitle(f"Downtime graph - {label}")
        self.chart.setTitle(
            f"{label}: downtime against its cumulative probability, "
            "with the 95 % DKW band"
        )
        if table is None or table.downtime.size == 0:
            for series in self.curve_series.values():
                series.clear()
            self.axis_x.setRange(0.0, 1.0)
            return
        columns = (table.probability, table.lower, table.upper)
        for (name, _color, _width), values in zip(CURVES, columns):
            self.curve_series[name].replace(
                [
                    QPointF(float(downtime), float(share) * 100.0)
                    for downtime, share in zip(table.downtime, values)
                ]
            )
        # The axis ends on the last band of the table: that is where the longest
        # wait is, and the curves' closing point sits on it.
        right = float(table.downtime[-1])
        self.axis_x.setRange(0.0, right if right > 0 else 1.0)

    def _label(self) -> str:
        """What the window is showing, in the tab's own words."""
        return f"{self.tab.curve_combo.currentText()} from {self.tab.start_label()}"

    # -- legend ------------------------------------------------------------

    def showEvent(self, event) -> None:
        """Opening the window starts from the tab's state, every curve shown.

        The window is re-used while the tab is open, so this is what makes *Show
        graph* behave like opening a graph rather than resuming one.
        """
        super().showEvent(event)
        self.check_all()
        self._sync_controls()

    def check_all(self) -> None:
        """Tick every legend box, i.e. show every curve."""
        for box in self.checkboxes.values():
            box.setChecked(True)

    def _set_series_shown(self, name: str, shown: bool) -> None:
        """Show or hide one curve; a redraw keeps the choice (the line outlives it)."""
        self.curve_series[name].setVisible(shown)

    # -- the tab's state, written through ----------------------------------

    def _sync_controls(self) -> None:
        """Copy the tab's state into the window's controls, without writing back."""
        self._syncing = True
        try:
            self.curve_combo.clear()
            for index in range(self.tab.curve_combo.count()):
                self.curve_combo.addItem(self.tab.curve_combo.itemText(index))
            self.curve_combo.setCurrentIndex(self.tab.curve_combo.currentIndex())
            self.date_edit.setDate(self.tab.date_edit.date())
            self.date_edit.setEnabled(self.tab.date_edit.isEnabled())
            self.hour_combo.clear()
            for hour in self.tab.computed_hours():
                self.hour_combo.addItem(f"{hour:02d}:00")
            self.hour_combo.setCurrentIndex(self.tab.hour_combo.currentIndex())
            self.hour_combo.setEnabled(self.tab.hour_combo.isEnabled())
        finally:
            self._syncing = False

    def _on_curve_changed(self, index: int) -> None:
        """Another curve: move the tab's combo - its table follows, no new run."""
        if self._syncing:
            return
        self.tab.set_curve_index(index)

    def _on_start_changed(self, *_args) -> None:
        """Another computed day or hour: the tab re-reads that run and pushes the table."""
        if self._syncing:
            return
        index = self.hour_combo.currentIndex()
        hours = self.tab.computed_hours()
        if not 0 <= index < len(hours):
            return
        self.tab.set_start(self.date_edit.date(), hours[index])
