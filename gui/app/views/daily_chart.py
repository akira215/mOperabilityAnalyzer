"""Daily graph: the six percentiles of each point of the year, one curve each.

Where the monthly analysis of the downtime tab reports one number per point of a
month, this window opens the same question as a picture: the x axis is the
calendar (twelve month bands, so it names months rather than printing day
numbers) and the y axis is the chosen metric. Six curves carry the spread of a
point's answer - P25, P50, P60, P70, P80 and P90 - from the light blue of the
lower quartile to the red of the upper decile, so the band between the outermost
two is how much one day differs from year to year, and the median is drawn
thicker because it is the line a reader follows first.

The points themselves are the tab's: *points per month* cuts every month into
equal parts and the first day of each part stands for it
(:func:`~app.analysis.daily.month_points`), so the graph and the table below it
describe exactly the same days - three points a month are thirty-six a year.

The window follows the pattern of the other two graphs
(:mod:`app.views.downtime_chart`, :mod:`app.views.exceedance_chart`): one
``QLineSeries`` per curve, one check box per curve behind a colour swatch instead
of a ``QLegend``, every curve re-checked when the window opens, no animation, and
a ``set_curves`` that redraws without rebuilding the window.

Its two combos are its own - they choose what is measured, not what the tab is
showing - and both go through the tab (:meth:`app.views.downtime_view
DowntimeView.daily_curves`), which owns the runs and the hindcast. *Metric* picks
the model's downtime or one of the record's own two diagnostics, and *Scope*
picks one task or the whole project; changing either redraws, and nothing is
simulated again. A reopened project answers the same two combos from the curves
its file kept: the window draws the picture it was saved with, six percentiles and
all, without the simulated years.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
from PySide6.QtCharts import (
    QCategoryAxis,
    QChart,
    QChartView,
    QLineSeries,
    QValueAxis,
)
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ..analysis.daily import (
    DAILY_PERCENTILES,
    DAY_COUNT,
    METRICS,
    WORKABILITY_METRIC,
    DailyCurves,
    month_ticks,
    percentile_label,
)
from .exceedance_chart import color_swatch

#: One colour per percentile, cool to warm: the lower quartile is the pale blue
#: that leaves the darker lines of the middle visible on top of it.
CURVE_COLORS: dict[float, str] = {
    25.0: "#aec7e8",
    50.0: "#1f77b4",
    60.0: "#9467bd",
    70.0: "#2ca02c",
    80.0: "#ff7f0e",
    90.0: "#d62728",
}

#: The median is the line a reader follows first, so it is drawn thicker.
MEDIAN_LEVEL = 50.0
MEDIAN_LINE_WIDTH = 2.4
CURVE_LINE_WIDTH = 1.2

#: A percentage metric always shows the full 0 - 100 % scale, one tick per 10 %.
PERCENT_METRIC_MAXIMUM = 100.0
PERCENT_TICK_COUNT = 11

#: Hours: about five grid lines above zero, on a top a reader can divide.
Y_TICK_TARGET = 5

#: What the window says when there is nothing to draw.
EMPTY_MESSAGE = (
    "Run the downtime tab first: the daily graph percentiles the days of its "
    "sweep, or the years of the hindcast."
)


def choose_y_axis(values) -> tuple[float, int]:
    """``(top, tick count)``: a round top for the y axis and its grid lines.

    Downtime is open above - a task may wait weeks - so the axis ends on a round
    number rather than on the exact maximum, which would label it 47.3 and 94.6:
    the smallest step of 0.5, 1, 2, 2.5 or 5 times a power of ten that needs no
    more than :data:`Y_TICK_TARGET` steps to clear the tallest curve. The tick
    count is one more than the steps, so the top itself carries a label.
    """
    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    top = float(finite.max()) if finite.size else 0.0
    if top <= 0.0:
        return 1.0, 2
    magnitude = 10.0 ** math.floor(math.log10(top))
    for factor in (0.5, 1.0, 2.0, 2.5, 5.0, 10.0):
        step = factor * magnitude
        count = max(int(math.ceil(top / step - 1e-9)), 1)
        if count <= Y_TICK_TARGET:
            return step * count, count + 1
    return top, 2


class DailyChartDialog(QDialog):
    """The P25 - P90 curves of each day of the year, for the tab's chosen pair."""

    def __init__(self, tab, parent=None) -> None:
        """``tab`` is the Downtime tab: this window asks it for the curves."""
        super().__init__(parent)
        #: The tab the window draws from (a ``DowntimeView``).
        self.tab = tab
        #: The curves on screen, ``None`` until the tab has something to draw.
        self.curves: Optional[DailyCurves] = None
        #: The percentiles, in the order the legend lists them.
        self.levels = DAILY_PERCENTILES
        #: True while the window fills its own controls - not a user's choice.
        self._syncing = False
        self._build()
        self.resize(960, 600)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.addLayout(self._build_controls())

        self.chart = QChart()
        # No animation: another metric or task must redraw at once.
        self.chart.setAnimationOptions(QChart.AnimationOption.NoAnimation)
        self.chart.setBackgroundRoundness(0)
        # Replaced by the check boxes below: Qt's legend cannot carry controls.
        self.chart.legend().setVisible(False)

        # The axes are created once and re-used by every metric: another task or
        # hour only re-fills the series, so a hidden curve stays hidden.
        self.axis_x = QCategoryAxis()
        self.axis_x.setTitleText("Day of the year")
        self.axis_x.setLabelsPosition(
            QCategoryAxis.AxisLabelsPosition.AxisLabelsPositionCenter
        )
        self.axis_x.setRange(1.0, float(DAY_COUNT))
        for name, last_day in month_ticks():
            self.axis_x.append(name, float(last_day))
        self.axis_x.setRange(1.0, float(DAY_COUNT))
        self.axis_y = QValueAxis()
        self.axis_y.setRange(0.0, 1.0)
        self.axis_y.setTickCount(2)
        self.axis_y.setLabelFormat("%g")
        self.chart.addAxis(self.axis_x, Qt.AlignmentFlag.AlignBottom)
        self.chart.addAxis(self.axis_y, Qt.AlignmentFlag.AlignLeft)

        self.curve_series: dict[str, QLineSeries] = {}
        self.checkboxes: dict[str, QCheckBox] = {}
        for level in self.levels:
            name = percentile_label(level)
            series = QLineSeries()
            series.setName(name)
            pen = QPen(QColor(CURVE_COLORS[level]))
            pen.setWidthF(
                MEDIAN_LINE_WIDTH if level == MEDIAN_LEVEL else CURVE_LINE_WIDTH
            )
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
        self.hint_label = QLabel(EMPTY_MESSAGE)
        self.hint_label.setWordWrap(True)
        bottom.addWidget(self.hint_label, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        layout.addLayout(bottom)

    def _build_controls(self) -> QHBoxLayout:
        """What is measured, and over which scope: the window's own two choices."""
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Metric:"))
        self.metric_combo = QComboBox()
        for metric in METRICS:
            self.metric_combo.addItem(metric)
        self.metric_combo.setToolTip(
            "What a day is measured by: the model's downtime, or the hindcast's "
            "own window waiting time and workability."
        )
        self.metric_combo.currentIndexChanged.connect(self._on_choice_changed)
        controls.addWidget(self.metric_combo, 1)

        controls.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.setToolTip(
            "The whole project at once, or one task of the sequence: a task's own "
            "downtime, its own windows."
        )
        self.scope_combo.currentIndexChanged.connect(self._on_choice_changed)
        controls.addWidget(self.scope_combo, 1)
        controls.addStretch(1)
        return controls

    def _build_legend(self) -> QWidget:
        """One check box per percentile, behind a swatch of its pen colour."""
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

    def refresh(self) -> None:
        """Re-read the tab: its scopes first, then the curves of the chosen pair."""
        self._sync_scopes()
        self.set_curves(self.tab.daily_curves(self.metric_name(), self.scope()))

    def metric_name(self) -> str:
        """The metric the *Metric* combo names.

        Not ``metric``: that is a ``QPaintDevice`` virtual, which Qt calls with
        the device metric it wants while painting the window, so an override of
        that name raises a ``TypeError`` the first time the dialog is drawn.
        """
        index = self.metric_combo.currentIndex()
        return METRICS[index] if 0 <= index < len(METRICS) else METRICS[0]

    def scope(self) -> int:
        """The scope the *Scope* combo names: 0 is the whole project, ``k`` task ``k``."""
        return max(self.scope_combo.currentIndex(), 0)

    def set_curves(self, curves: Optional[DailyCurves]) -> None:
        """Draw ``curves`` in place (the tab calls this on every run and choice)."""
        self.curves = curves
        if curves is None or not np.any(np.isfinite(curves.values)):
            for series in self.curve_series.values():
                series.clear()
            self.chart.setTitle("Daily graph")
            self.setWindowTitle("Daily graph")
            self.axis_y.setTitleText("")
            self.axis_y.setRange(0.0, 1.0)
            self.axis_y.setTickCount(2)
            self.hint_label.setText(EMPTY_MESSAGE)
            return

        first = percentile_label(curves.levels[0])
        last = percentile_label(curves.levels[-1])
        sample = (
            f"every one of the {DAY_COUNT} days"
            if curves.points_per_month is None
            else f"{len(curves.points)} point(s) a year - {curves.points_per_month} a month"
        )
        self.setWindowTitle(f"Daily graph - {curves.label}")
        self.chart.setTitle(
            f"{curves.label}: {curves.metric} at {sample} of the year, {first} - {last}"
        )
        self.axis_y.setTitleText(curves.metric)

        for level in self.levels:
            x, y = curves.drawn(level)
            self.curve_series[percentile_label(level)].replace(
                [QPointF(float(day), float(value)) for day, value in zip(x, y)]
            )

        if curves.metric == WORKABILITY_METRIC:
            # A share has a natural top: the full scale, as every other graph has.
            self.axis_y.setRange(0.0, PERCENT_METRIC_MAXIMUM)
            self.axis_y.setTickCount(PERCENT_TICK_COUNT)
        else:
            top, ticks = choose_y_axis(curves.values)
            self.axis_y.setRange(0.0, top)
            self.axis_y.setTickCount(ticks)
        self.hint_label.setText(
            "Each curve is one percentile over the years a point collected: "
            f"{curves.source}. The points are the ones the monthly analysis "
            f"reports ({sample}), and 29 February is left out - the model's year "
            f"has {DAY_COUNT} days."
        )

    def _sync_scopes(self) -> None:
        """Offer the tab's scopes, keeping the one the user picked when it survives."""
        current = self.scope_combo.currentText()
        self._syncing = True
        try:
            self.scope_combo.clear()
            self.scope_combo.addItems(self.tab.daily_scopes())
            index = self.scope_combo.findText(current)
            self.scope_combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self._syncing = False

    # -- legend ------------------------------------------------------------

    def showEvent(self, event) -> None:
        """Opening the window starts from the tab's state, every curve shown.

        The window is re-used while the tab is open, so this is what makes *Show
        graph* behave like opening a graph rather than resuming one.
        """
        super().showEvent(event)
        self.check_all()
        self.refresh()

    def check_all(self) -> None:
        """Tick every legend box, i.e. show every curve."""
        for box in self.checkboxes.values():
            box.setChecked(True)

    def _set_series_shown(self, name: str, shown: bool) -> None:
        """Show or hide one curve; a redraw keeps the choice (the line outlives it)."""
        self.curve_series[name].setVisible(shown)

    def _on_choice_changed(self, *_args) -> None:
        """Another metric or scope: redraw from the tab - nothing is simulated."""
        if self._syncing:
            return
        self.refresh()
