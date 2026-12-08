"""Exceedance graph of a monthly range table: one curve per month, one for the year.

The x axis is the value of the analysed quantity (the lower bound of every range,
so ``0, 0.25, 0.5, ...`` for Hs with the default step) and the y axis is the share of
the samples *at or above* that value, in percent. The curves come straight from the
table on tab 2 - :meth:`MonthlyExceedance.month_exceedance` sums each month's bands
from the top down - so the graph and the numbers always agree.

Both axes are gridded finely: the y axis every 10 %, the x axis on **the range step
the user chose in the tab**, so the grid sits exactly on the table's bounds. A label on
every bound would overlap itself on a long record, so the labels are thinned to every
2nd, 5th, 10th ... bound (:func:`choose_x_tick_factor`) while the bounds in between
keep a minor grid line - never a fraction of the step, which would label values the
table does not show.

A choice under the graph switches the y axis from the default linear scale to a
**logarithmic** one, which is what makes the tail of the curves (the rare, high
ranges) readable. A logarithmic axis cannot show 0 %, so it starts one decade below
the smallest positive share the curves actually reach (:func:`choose_log_floor`) and
the closing point of every curve - the top edge, at 0 % - is left out while that
scale is chosen.

Twelve months need twelve distinguishable colours, hence a hand-picked palette (dark
and light pairs of the same hue family) instead of Qt's automatic ones. The whole
record is drawn last, in near-black and with a thicker pen, so it reads as the
reference curve.

Qt's own legend cannot carry controls, so it stays hidden and a row of check boxes
below the graph names every curve behind a swatch of its pen colour: clearing a box
hides that curve (all of them start checked), which is how a reader can compare a
handful of months without the other ten lines in the way.
"""
from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCharts import QChart, QChartView, QLineSeries, QLogValueAxis, QValueAxis
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..analysis.exceedance import MONTH_NAMES, YEAR_HEADER, MonthlyExceedance

#: One colour per month, in calendar order; light and dark pairs stay apart.
MONTH_COLORS: tuple[str, ...] = (
    "#1f77b4",  # January   blue
    "#ff7f0e",  # February  orange
    "#2ca02c",  # March     green
    "#d62728",  # April     red
    "#9467bd",  # May       purple
    "#8c564b",  # June      brown
    "#e377c2",  # July      pink
    "#7f7f7f",  # August    grey
    "#bcbd22",  # September olive
    "#17becf",  # October   cyan
    "#aec7e8",  # November  light blue
    "#ffbb78",  # December  light orange
)

#: Colour of the year curve: near-black, so it stands out over every month colour.
YEAR_COLOR = "#111111"

#: Pen widths: the year is the reference curve, the months are the detail.
MONTH_LINE_WIDTH = 1.8
YEAR_LINE_WIDTH = 3.2

#: The y axis always shows the full 0-100 % scale, whatever the data reaches.
Y_AXIS_MAXIMUM = 100.0

#: Labels on the y axis: one every 10 % (0, 10, ... 100), i.e. a grid line per 10 %.
Y_AXIS_TICK_COUNT = 11

#: Base of the logarithmic y axis: a labelled grid line per decade (1 %, 10 %, ...).
Y_LOG_BASE = 10.0

#: Minor grid lines of the logarithmic axis, i.e. the lines at 2, 3, ... 9 of a decade.
Y_LOG_MINOR_TICK_COUNT = 8

#: Multiples of the range step tried for the x labels: a label on every bound when the
#: window can show them all, else one every 2nd, 5th, 10th ... bound - 1, 2, 5, 10, 20,
#: 50, ... up to 5000 of them.
X_TICK_FACTORS: tuple[int, ...] = tuple(
    factor * decade for decade in (1, 10, 100, 1000) for factor in (1, 2, 5)
)

#: Space (px) kept free beside a tick label so that two labels never touch.
X_LABEL_GAP = 24.0

#: Width (px) the y axis, its title and the plot margins take off the dialog's width.
X_AXIS_INSET = 110.0

#: Narrowest label room the x ticks are laid out for (a very small window).
X_AXIS_MIN_ROOM = 120.0

#: Narrowest pixel spacing between two bounds for the minor grid lines to be drawn.
MIN_MINOR_TICK_SPACING = 6.0

#: Month check boxes per row under the graph (twelve months -> two rows).
LEGEND_COLUMNS = 6

#: Side of the colour square that stands in front of a curve name in the legend.
SWATCH_SIZE = 12


def choose_x_tick_factor(
    step: float, right: float, available: float, label_width: float
) -> int:
    """Smallest multiple of ``step`` that lets the x labels sit side by side.

    The ticks sit on the bounds of the table (``0, step, 2 * step, ...``), so a label
    on every bound is what a reader wants; on a long or narrow record (a 20 000-band
    table, a small window) the numbers would be printed on top of each other, so the
    labels fall back to every 2nd, 5th, 10th ... bound - always a whole number of
    ranges, never a fraction of the step, which would label values the table does not
    show. ``available`` is the width the labels may use and ``label_width`` the width
    of one label in the axis font.
    """
    if step <= 0 or right <= 0:
        return 1
    room = max(float(label_width) + X_LABEL_GAP, 1.0)
    for factor in X_TICK_FACTORS:
        labels = int(math.floor(right / (step * factor) + 1e-9)) + 1
        if labels <= 1 or labels * room <= available:
            return factor
    return X_TICK_FACTORS[-1]


def choose_log_floor(percentages) -> float:
    """Deepest value the logarithmic y axis reaches for these curve percentages.

    A logarithmic axis cannot show 0 %, so it starts at the decade at or below the
    smallest *positive* share the curves reach: a record whose rarest range is still
    25 % exceeded gets ``10 ... 100 %``, one that reaches 0.4 % gets ``0.1 ... 100 %``.
    Every point of the curves therefore sits inside the range - the rare high ranges,
    the very reason for switching to a logarithmic scale, stay visible. The floor
    never rises into the top decade (10 %), so the axis always spans at least one
    decade; a table that is 100 % everywhere therefore still shows ``10 ... 100 %``.
    Percentages that are ``NaN`` (a month without samples) or negative are skipped.
    """
    smallest = None
    for value in percentages:
        number = float(value)
        if math.isfinite(number) and number > 0 and (
            smallest is None or number < smallest
        ):
            smallest = number
    top_decade = Y_AXIS_MAXIMUM / Y_LOG_BASE
    if smallest is None:
        return top_decade
    floor = Y_LOG_BASE ** math.floor(math.log(smallest, Y_LOG_BASE))
    return min(floor, top_decade)


def color_swatch(color: str) -> QIcon:
    """A small square in ``color``: the legend's key to a curve.

    The names stay in the normal text colour, so a pale palette entry (the light
    blue of November, the grey of August) remains readable - unlike coloured text.
    """
    pixmap = QPixmap(SWATCH_SIZE, SWATCH_SIZE)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


class ExceedanceChartDialog(QDialog):
    """Exceedance curves of one range table, one line per month plus the year."""

    def __init__(self, table: MonthlyExceedance, parent=None) -> None:
        super().__init__(parent)
        self.table = table
        self.month_series: list[QLineSeries] = []
        self.year_series: Optional[QLineSeries] = None
        #: Curve name -> shown? Kept when the table is redrawn, so a curve the user
        #: hid stays hidden; a curve seen for the first time starts checked.
        self._shown: dict[str, bool] = {}
        #: Check box of every curve drawn, ``"Year"`` included.
        self.checkboxes: dict[str, QCheckBox] = {}
        #: Linear y axis unless the user asks for the logarithmic one.
        self._log_scale = False
        #: Bottom of the logarithmic axis, set from the curves by _fit_y_log_axis.
        self._log_floor = Y_AXIS_MAXIMUM / Y_LOG_BASE
        self._build()
        #: The y axis the series are attached to (the linear one until switched).
        self._y_axis = self.axis_y
        self.set_table(table)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        self.chart = QChart()
        # No animation: a step typed in the tab must redraw the curves at once.
        self.chart.setAnimationOptions(QChart.AnimationOption.NoAnimation)
        self.chart.setBackgroundRoundness(0)
        # Replaced by the check boxes below: Qt's legend cannot carry controls.
        self.chart.legend().setVisible(False)

        # The axes are created once and re-used by every table, so switching the
        # variable or the step only has to re-fill the series and the grid.
        # The x ticks are placed by the table's range step (see _fit_x_axis): one
        # tick per bound, anchored on 0.
        self.axis_x = QValueAxis()
        self.axis_x.setLabelFormat("%g")
        self.axis_x.setTickType(QValueAxis.TickType.TicksDynamic)
        self.axis_x.setTickAnchor(0.0)
        self.axis_y = QValueAxis()
        self.axis_y.setRange(0.0, Y_AXIS_MAXIMUM)
        self.axis_y.setTickCount(Y_AXIS_TICK_COUNT)  # 0, 10, 20, ... 100
        self.axis_y.setLabelFormat("%.0f")
        self.axis_y.setTitleText("Exceedance (%)")
        # The logarithmic alternative, ready and hidden until the choice is switched:
        # a decade per labelled grid line, the ninths of a decade as minor lines.
        self.axis_y_log = QLogValueAxis()
        self.axis_y_log.setBase(Y_LOG_BASE)
        # A placeholder range, replaced by _fit_y_log_axis before it is shown.
        self.axis_y_log.setRange(Y_AXIS_MAXIMUM / Y_LOG_BASE, Y_AXIS_MAXIMUM)
        self.axis_y_log.setMinorTickCount(Y_LOG_MINOR_TICK_COUNT)
        self.axis_y_log.setLabelFormat("%g")
        self.axis_y_log.setTitleText("Exceedance (%)")
        self.axis_y_log.setVisible(False)
        self.chart.addAxis(self.axis_x, Qt.AlignmentFlag.AlignBottom)
        self.chart.addAxis(self.axis_y, Qt.AlignmentFlag.AlignLeft)
        self.chart.addAxis(self.axis_y_log, Qt.AlignmentFlag.AlignLeft)

        self.chart_view = QChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        layout.addWidget(self.chart_view, 1)
        layout.addWidget(self._build_legend())

        # The y scale is a display choice like the curve boxes: it sits under the
        # graph, next to the Close button.
        bottom = QHBoxLayout()
        bottom.setContentsMargins(12, 0, 12, 0)
        bottom.addWidget(QLabel("Y axis scale:"))
        self.linear_button = QRadioButton("Linear")
        self.linear_button.setToolTip("Even spacing of the percentages (the default).")
        self.log_button = QRadioButton("Logarithmic")
        self.log_button.setToolTip(
            "Spacing by decade, so the rare high ranges stay readable: the axis "
            "then starts below the smallest share the curves reach."
        )
        self.scale_group = QButtonGroup(self)
        self.scale_group.addButton(self.linear_button)
        self.scale_group.addButton(self.log_button)
        self.linear_button.setChecked(True)  # the default, before any table is drawn
        self.log_button.toggled.connect(self._on_log_toggled)
        bottom.addWidget(self.linear_button)
        bottom.addWidget(self.log_button)
        bottom.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        layout.addLayout(bottom)

        self.resize(960, 560)

    def _build_legend(self) -> QWidget:
        """Legend area: the month check boxes on a grid, the year on the right."""
        legend = QWidget()
        row = QHBoxLayout(legend)
        row.setContentsMargins(12, 0, 12, 0)
        self.month_check_layout = QGridLayout()
        self.month_check_layout.setHorizontalSpacing(18)
        self.month_check_layout.setVerticalSpacing(2)
        row.addLayout(self.month_check_layout)
        row.addStretch(1)
        # Created once and re-labelled by _update_legend: the year curve is rebuilt
        # on every redraw, this box must survive it.
        self.year_check = QCheckBox(YEAR_HEADER)
        self.year_check.toggled.connect(self._on_year_toggled)
        row.addWidget(self.year_check)
        return legend

    def set_table(self, table: MonthlyExceedance) -> None:
        """Draw the curves of ``table`` (also used when the tab re-analyses)."""
        self.table = table
        # A table narrower than the year names its days in both titles: the curves
        # of "1 March to 15 May" are not the curves of the whole record.
        period = "" if table.is_full_year else f" - {table.period_label}"
        self.setWindowTitle(
            f"Exceedance graph - {table.label} ({table.unit}){period}"
        )
        self.chart.setTitle(
            f"{table.label}: share of the samples at or above each value "
            f"(ranges of {table.step:g} {table.unit})"
            + ("" if table.is_full_year else f"{period}, in every year")
        )
        self.axis_x.setTitleText(f"{table.label} ({table.unit})")
        self.chart.removeAllSeries()
        self.month_series = []
        self.year_series = None
        self._apply_y_axis()

        curves = table.month_exceedance()
        for index, name in enumerate(MONTH_NAMES):
            # A month without a single sample has no curve at all (its row is NaN):
            # plotting it would draw a misleading 0 % line.
            if not table.month_counts[index]:
                continue
            self.month_series.append(
                self._add_curve(
                    name, MONTH_COLORS[index], MONTH_LINE_WIDTH, table, curves[index]
                )
            )
        self.year_series = self._add_curve(
            YEAR_HEADER, YEAR_COLOR, YEAR_LINE_WIDTH, table, table.year_exceedance()
        )
        self._update_legend()
        self._fit_x_axis(table)

    # -- legend -------------------------------------------------------------
    def showEvent(self, event) -> None:
        """Opening the window always starts with every curve shown.

        The dialog is re-used while the tab is open, so this is what makes *Show
        graph* behave like opening a graph rather than resuming one. The x grid is
        re-fitted too: before the first show the view has no real width to lay the
        labels out for.
        """
        super().showEvent(event)
        self.check_all()
        self._fit_x_axis(self.table)

    def resizeEvent(self, event) -> None:
        """A wider window may fit a label on every bound, a narrower one may not."""
        super().resizeEvent(event)
        self._fit_x_axis(self.table)

    def check_all(self) -> None:
        """Tick every legend box, i.e. show every curve."""
        for box in self.checkboxes.values():
            box.setChecked(True)

    def _update_legend(self) -> None:
        """One check box per curve drawn, all of them checked on a new table.

        A curve the user has hidden keeps its state when the same window is redrawn
        for another variable or step, so the comparison does not have to be set up
        again; re-opening the window (:meth:`showEvent`) shows everything again.
        """
        while self.month_check_layout.count():
            item = self.month_check_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.checkboxes = {}
        for index, series in enumerate(self.month_series):
            box = QCheckBox()
            self._prepare_checkbox(box, series)
            # A fresh box per redraw, so its connection dies with it.
            box.toggled.connect(
                lambda checked, line=series: self._set_series_shown(line, checked)
            )
            self.month_check_layout.addWidget(
                box, index // LEGEND_COLUMNS, index % LEGEND_COLUMNS
            )
            self.checkboxes[series.name()] = box
        if self.year_series is not None:
            # The year box survives every redraw: it is wired once, in _build.
            self._prepare_checkbox(self.year_check, self.year_series, bold=True)
            self.checkboxes[self.year_series.name()] = self.year_check

    def _prepare_checkbox(
        self, box: QCheckBox, series: QLineSeries, bold: bool = False
    ) -> None:
        """Label ``box`` like ``series``, behind a swatch of its colour."""
        box.setText(series.name())
        box.setIcon(color_swatch(series.pen().color().name()))
        box.setToolTip(f"Show or hide the {series.name()} curve.")
        font = box.font()
        font.setBold(bold)
        box.setFont(font)
        shown = self._shown.get(series.name(), True)
        # Blocked: restoring the state of a redraw is not a user choice.
        box.blockSignals(True)
        box.setChecked(shown)
        box.blockSignals(False)
        series.setVisible(shown)

    def _set_series_shown(self, series: QLineSeries, shown: bool) -> None:
        """Show or hide one curve, and remember the choice for the next redraw."""
        series.setVisible(shown)
        self._shown[series.name()] = shown

    def _on_year_toggled(self, shown: bool) -> None:
        """The year box outlives the curves, so it acts on the current one."""
        if self.year_series is not None:
            self._set_series_shown(self.year_series, shown)

    # -- y axis scale -------------------------------------------------------
    def _on_log_toggled(self, checked: bool) -> None:
        """Switch the y axis between the default linear and the logarithmic scale.

        The curves are rebuilt rather than merely re-attached because the closing
        point of every curve sits on 0 %, which a logarithmic axis cannot plot; the
        legend boxes keep the curves the user hid (``_shown``).
        """
        if checked == self._log_scale:
            return
        self._log_scale = checked
        self.set_table(self.table)

    def _apply_y_axis(self) -> None:
        """Show the chosen y axis (and hide the other) and scale it to the curves.

        Both axes live in the chart from the start, one of them hidden - a hidden
        axis takes no layout space - so switching the scale only has to swap which
        one the series attach to; Qt's ``removeAxis`` would drop the axis object.
        """
        self._y_axis = self.axis_y_log if self._log_scale else self.axis_y
        self.axis_y.setVisible(not self._log_scale)
        self.axis_y_log.setVisible(self._log_scale)
        if self._log_scale:
            self._fit_y_log_axis()

    def _fit_y_log_axis(self) -> None:
        """Start the logarithmic axis a decade below the rarest share on the graph."""
        curves = list(self.table.month_exceedance()) + [self.table.year_exceedance()]
        self._log_floor = choose_log_floor(
            percent for curve in curves for percent in curve
        )
        self.axis_y_log.setRange(self._log_floor, Y_AXIS_MAXIMUM)

    def _add_curve(self, name, color, width, table, curve) -> QLineSeries:
        """One line through ``curve``, closed at the top edge of the last range.

        On the logarithmic scale the points at or below the axis floor are left out
        (they are the closing 0 % ones), so the curve ends on the last range that is
        still exceeded instead of dragging the plot down to a value it cannot show.
        """
        series = QLineSeries()
        series.setName(name)
        pen = QPen(QColor(color))
        pen.setWidthF(width)
        series.setPen(pen)
        points = [
            QPointF(float(value), float(percent))
            for value, percent in zip(table.thresholds, curve)
            if not self._log_scale or float(percent) >= self._log_floor
        ]
        if table.edges.size and not self._log_scale:
            # The top edge lies above the observed maximum, so nothing exceeds it:
            # ending the curve on 0 % is exact, not an extrapolation.
            points.append(QPointF(float(table.edges[-1]), 0.0))
        series.replace(points)
        self.chart.addSeries(series)
        series.attachAxis(self.axis_x)
        series.attachAxis(self._y_axis)
        return series

    def _fit_x_axis(self, table: MonthlyExceedance) -> None:
        """Span the x axis over the analysed ranges and grid it by the range step.

        The ticks and labels sit on the bounds of the table (``0, step, 2 * step, ...``)
        - that is where the rows are, so a curve can be read off the grid - and the axis
        ends on the top bound instead of being rounded out to a "nice" number that no
        row reaches. When the labels would overlap, every further bound keeps only its
        minor grid line, so the step stays visible at any width.
        """
        right = float(table.edges[-1]) if table.edges.size else 1.0
        self.axis_x.setRange(0.0, right if right > 0 else 1.0)
        right = self.axis_x.max()
        step = float(table.step)
        if step <= 0:
            step = right
        room = self._x_axis_room()
        factor = choose_x_tick_factor(
            step, right, room, self._x_label_width(step, right)
        )
        self.axis_x.setTickInterval(step * factor)
        # The minor lines are what keeps the grid on the step itself: drawn only while
        # they are far enough apart to read (a 20 000-band table would be solid grey).
        per_step = room / max(right / step, 1.0)
        self.axis_x.setMinorTickCount(
            factor - 1 if factor > 1 and per_step >= MIN_MINOR_TICK_SPACING else 0
        )

    def _x_axis_room(self) -> float:
        """Width (px) the x labels may use: the window less the y axis and its title."""
        # The dialog's own width, not the chart view's: inside resizeEvent the child
        # widgets still have their previous geometry.
        room = float(self.width()) - X_AXIS_INSET
        return max(room, X_AXIS_MIN_ROOM)

    def _x_label_width(self, step: float, right: float) -> float:
        """Width (px) of the widest x label under the chart's font."""
        # The axis labels are drawn in the chart's font (QAbstractAxis does not publish
        # its own font in QtCharts' Python bindings). 0 is the shortest label and the
        # top bound usually the longest; the step shows how many decimals they carry.
        metrics = QFontMetrics(self.chart.font())
        widths = [
            metrics.horizontalAdvance(self._x_label(value))
            for value in (0.0, step, right)
        ]
        return float(max(widths))

    @staticmethod
    def _x_label(value: float) -> str:
        """One x label, formatted like the axis does it (``labelFormat`` = ``%g``)."""
        return f"{value:g}"
