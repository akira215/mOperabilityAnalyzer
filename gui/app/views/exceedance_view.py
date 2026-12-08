"""Exceedance tab: how the samples spread over value ranges, month by month.

The tab is fed by the import tab (``ImportView.seriesLoaded``), so it always
analyses exactly what the user sees in the preview - after re-binding and after row
deletion. Two controls drive the table: the variable (only the quantities the file
actually contains are offered) and the width of the ranges, which starts at the
variable's own step (0.25 m for Hs, 0.5 m/s for wind and current) and can be typed
over to build a finer or coarser table. The table itself has one row per range, its
lower and upper bound in two columns under one centred caption (``Hs (m)``), one
column per month and a last column for the whole record, set apart by a strong rule.

Beside the step, two **period** controls named *Begin* and *End* say which part of
the year the table describes: each holds a day of the year - a month and a day,
never a year (:mod:`app.views.month_day_calendar`) - and the table counts only the
samples whose own date lies between them, so a period narrower than the year mixes
the same days of *every* year of the record. The table opens on the whole year
(1 January to 31 December), *Begin* is midnight of its day and *End* the last second
of its, and a *Begin* the user pushes past *End* becomes that end - a period of
exactly one day rather than one the analysis would have to refuse.

Two buttons sit at the right of the controls: *Export table as...* writes the table
on screen to a CSV file (:func:`~app.analysis.exceedance.exceedance_frame` supplies
the columns) and *Show graph* opens the exceedance curves of the same numbers - one
line per month plus a thicker one for the whole record (see
:mod:`app.views.exceedance_chart`). Both stay disabled until there is a table, and an
open graph follows the tab when the variable, the step or the period changes.

Under the table, *Colour scale* tints every percentage cell by its value
(:mod:`app.views.heat`) and shows the legend of the ramp - the strongest shade is the
largest share of the table, so the ranges the record is made of stand out. Clearing
the box gives the plain table back.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..analysis.exceedance import (
    FULL_YEAR_BEGIN,
    FULL_YEAR_END,
    available_fields,
    exceedance_frame,
    field_spec,
    monthly_exceedance,
    period_slug,
)
from ..models.metocean import MetoceanFormatError, write_csv_frame
from .exceedance_chart import ExceedanceChartDialog
from .exceedance_table_model import (
    LOWER_COLUMN,
    RANGE_HEADER_ROLE,
    UPPER_COLUMN,
    YEAR_COLUMN,
    ExceedanceTableModel,
)
from .heat import HeatPalette, HeatScale
from .month_day_calendar import PeriodFields
from .range_table import (
    BOUND_PADDING,
    DIVIDER_WIDTH,
    MAXIMUM_STEP,
    MIN_BOUND_WIDTH,
    MINIMUM_STEP,
    STEP_INCREMENT,
    LeftRuleDelegate,
    format_bound,
)


class BoundHeader(QHeaderView):
    """Horizontal header with one caption centred over the two bound columns.

    The model leaves the headers of both bound columns empty and publishes the
    caption under :data:`RANGE_HEADER_ROLE`, so *Hs (m)* can be drawn once, across
    the two sections, instead of being squeezed above the first one only. The same
    header also draws the rule that closes the month columns.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)

    def paintSection(self, painter, rect, logical_index) -> None:
        super().paintSection(painter, rect, logical_index)
        if logical_index == YEAR_COLUMN:
            self._paint_divider(painter, rect)
            return
        # The caption is drawn while painting the *last* bound column: sections are
        # painted left to right, so drawing it from the first one let the second
        # section's background erase its right half.
        if logical_index != UPPER_COLUMN:
            return
        caption = self._caption()
        if not caption:
            return
        left = self.sectionViewportPosition(LOWER_COLUMN)
        area = QRect(left, rect.top(), rect.right() + 1 - left, rect.height())
        painter.save()
        # QHeaderView clips the painter to the section being painted; the caption is
        # wider than that, so the clip has to go.
        painter.setClipping(False)
        painter.setPen(self.palette().color(QPalette.ColorRole.ButtonText))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, caption)
        painter.restore()

    def _caption(self) -> str:
        """Caption shared by the two bound columns (``"Hs (m)"``)."""
        model = self.model()
        if model is None:
            return ""
        return (
            model.headerData(
                LOWER_COLUMN, Qt.Orientation.Horizontal, RANGE_HEADER_ROLE
            )
            or ""
        )

    def _paint_divider(self, painter, rect) -> None:
        """The strong rule of the cells, continued through the header."""
        painter.fillRect(
            QRect(rect.left(), rect.top(), DIVIDER_WIDTH, rect.height()),
            self.palette().color(QPalette.ColorRole.ButtonText),
        )


class YearDividerDelegate(LeftRuleDelegate):
    """Draws the strong rule that separates the year column from the months."""


class ExceedanceView(QWidget):
    """Range table of the loaded series for one variable and one range step."""

    #: Message for the window's status bar (results of an export, mostly).
    statusMessage = Signal(str)

    #: Emitted with the folder an export was written to, so the window can
    #: remember it for the next run (``app.preferences``). A cancelled dialog
    #: never emits.
    folderUsed = Signal(object)  # emits a Path


    #: Hint shown while there is nothing to analyse.
    _empty_hint = "Load a metocean file to analyse its ranges."

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.series = None
        #: Table currently on screen (``None`` before a load or without samples).
        self.analysis = None
        #: Graph window, created on first use and parented to the tab.
        self._chart_dialog: ExceedanceChartDialog | None = None
        #: Folder of the last CSV export - the fallback for the next dialog when the
        #: analysed series has no source file (the imported file's folder wins). The
        #: window seeds it with the folder it remembers from the last run.
        self._export_dir = Path.home()
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Variable:"))
        self.field_combo = QComboBox()
        self.field_combo.currentIndexChanged.connect(self._on_field_changed)
        controls.addWidget(self.field_combo)
        controls.addSpacing(24)
        self.step_label = QLabel("Range step:")
        controls.addWidget(self.step_label)
        self.step_spin = QDoubleSpinBox()
        self.step_spin.setDecimals(2)
        self.step_spin.setRange(MINIMUM_STEP, MAXIMUM_STEP)
        self.step_spin.setSingleStep(STEP_INCREMENT)
        # Without keyboard tracking a typed "0.75" is not analysed as "0.0", "0.7",
        # ... on every keystroke: the table follows Enter, the arrows or losing focus.
        self.step_spin.setKeyboardTracking(False)
        self.step_spin.setToolTip(
            "Width of the value ranges: the table reads 0-step, step-2*step, ... "
            "Defaults to 0.25 m for Hs and 0.5 m/s for wind and current."
        )
        self.step_spin.valueChanged.connect(self._refresh)
        controls.addWidget(self.step_spin)
        controls.addSpacing(24)

        # The period the table covers, as two days of the year: no year is offered
        # or printed anywhere. The pair and its rule are shared with the Hs-Tp tab
        # (see views/month_day_calendar); *Begin* is midnight of its day, *End* the
        # last second of its, so both ends of a day count.
        self.period = PeriodFields()
        self.period.set_month_day(FULL_YEAR_BEGIN, FULL_YEAR_END)
        self.period.periodChanged.connect(self._refresh)
        controls.addWidget(self.period)
        controls.addStretch(1)

        # Both act on the table below, so they stay grey until there is one.
        self.export_button = QPushButton("Export table as...")
        self.export_button.setToolTip(
            "Write the table to a new CSV file: one row per range, one column per "
            "month and the year total, with the percentages the table shows."
        )
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export_table)
        controls.addWidget(self.export_button)
        self.chart_button = QPushButton("Show graph")
        self.chart_button.setToolTip(
            "Plot the same numbers as exceedance curves: the value on the x axis, "
            "the share of the samples at or above it on the y axis, one curve per "
            "month and a thicker one for the whole record."
        )
        self.chart_button.setEnabled(False)
        self.chart_button.clicked.connect(self._show_chart)
        controls.addWidget(self.chart_button)
        layout.addLayout(controls)

        self.table = QTableView()
        self.table_model = ExceedanceTableModel()
        self.table.setModel(self.table_model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        # The year column sits behind a strong rule and its numbers are bold.
        self.table.setItemDelegateForColumn(
            YEAR_COLUMN, YearDividerDelegate(self.table)
        )
        self.header = BoundHeader(self.table)
        self.table.setHorizontalHeader(self.header)
        # The twelve months share the width; the two bound columns are switched to a
        # fixed width by _fit_bound_columns once the model has columns (a header
        # without sections only remembers the global mode).
        self.header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        # How to read the tint, and the switch that turns it off for a plain table.
        # The two sit together, right under the table they describe.
        scale_row = QHBoxLayout()
        self.heat_check = QCheckBox("Colour scale")
        self.heat_check.setChecked(True)
        self.heat_check.setToolTip(
            "Tint every percentage cell by its value: the strongest shade is the "
            "largest share of the table, a 0 % cell stays plain. The two bound "
            "columns and a month without samples keep their normal background."
        )
        self.heat_check.toggled.connect(self._on_heat_toggled)
        scale_row.addWidget(self.heat_check)
        self.heat_scale = HeatScale()
        self.heat_scale.setToolTip(
            "The ramp of the table: the left end is 0 % and the right end the "
            "largest share on screen. The tint follows the square root of a "
            "percentage, so the small shares stay visible too."
        )
        scale_row.addWidget(self.heat_scale)
        scale_row.addStretch(1)
        layout.addLayout(scale_row)

        self.summary_label = QLabel(self._empty_hint)

        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.field_combo.setEnabled(False)
        self.step_spin.setEnabled(False)
        self.period.setEnabled(False)
        # Nothing to shade and nothing to describe before a file is loaded.
        self.heat_check.setEnabled(False)
        self.heat_scale.setVisible(False)

    # -- data ---------------------------------------------------------------
    def set_series(self, series) -> None:
        """Analyse ``series`` (or clear the tab when it is ``None``).

        The variable picker only lists the quantities the file actually contains and
        keeps the current choice when the newly loaded file has it too. The step is
        re-set to the variable's default only when the variable changes, so a step
        typed by the user survives a re-binding or a row deletion in the preview -
        and the period survives it the same way, because it says which days of the
        year are of interest, not which file is open.
        """
        previous = self.field_combo.currentData()
        self.series = series
        self.field_combo.blockSignals(True)
        self.field_combo.clear()
        for field_name in available_fields(series):
            label, unit, _step = field_spec(field_name)
            self.field_combo.addItem(f"{label} ({unit})", field_name)
        index = self.field_combo.findData(previous)
        self.field_combo.setCurrentIndex(index if index >= 0 else 0)
        self.field_combo.blockSignals(False)

        can_analyse = self.field_combo.count() > 0
        self.field_combo.setEnabled(can_analyse)
        self.step_spin.setEnabled(can_analyse)
        self.period.setEnabled(can_analyse)
        if self.field_combo.currentData() != previous:
            self._set_default_step()
        self._refresh()

    def _set_default_step(self) -> None:
        """Show the step of the current variable (0.25 m for Hs, 0.5 m/s for wind)."""
        field_name = self.field_combo.currentData()
        if field_name is None:
            return
        _label, unit, step = field_spec(field_name)
        self.step_label.setText(f"Range step ({unit}):")
        self.step_spin.blockSignals(True)
        self.step_spin.setValue(step)
        self.step_spin.blockSignals(False)

    # -- rendering ----------------------------------------------------------
    def _on_field_changed(self, *_args) -> None:
        """A new variable brings its own default step, then the table follows."""
        self._set_default_step()
        self._refresh()

    def _fit_bound_columns(self) -> None:
        """Size the two bound columns to their numbers and to their caption.

        The per-section modes are set here rather than in ``_build``: a header
        without sections only remembers the global mode, so the two bound columns
        would fall back to *Stretch* once the model hands out its columns.
        """
        metrics = QFontMetrics(self.header.font())
        caption = self.table_model.headerData(
            LOWER_COLUMN, Qt.Orientation.Horizontal, RANGE_HEADER_ROLE
        )
        width = metrics.horizontalAdvance(caption or "") // 2 + BOUND_PADDING
        table = self.table_model.table
        if table is not None and table.edges.size:
            widest = max(
                metrics.horizontalAdvance(format_bound(edge)) for edge in table.edges
            )
            width = max(width, widest + BOUND_PADDING)
        width = max(width, MIN_BOUND_WIDTH)
        for column in (LOWER_COLUMN, UPPER_COLUMN):
            self.header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.Interactive
            )
            self.table.setColumnWidth(column, width)

    def _refresh(self, *_args) -> None:
        """Rebuild the table for the current variable, range step and period."""
        self.analysis = None
        self.table_model.set_table(None)
        field_name = self.field_combo.currentData()
        if self.series is None or field_name is None:
            self.summary_label.setText(self._empty_hint)
            self._update_actions()
            return

        try:
            analysis = monthly_exceedance(
                self.series,
                field_name,
                self.step_spin.value(),
                *self.period.month_day(),
            )
        except ValueError as exc:  # the quantity vanished from the series
            self.summary_label.setText(str(exc))
            self._update_actions()
            return

        self.analysis = analysis
        self.table_model.set_table(analysis)
        self._fit_bound_columns()
        self.heat_scale.set_maximum(self.table_model.heat_maximum)
        self.table.scrollToTop()
        self.summary_label.setText(analysis.summary())
        self._update_actions()

    def _on_heat_toggled(self, enabled: bool) -> None:
        """Show or hide the tint (and its legend) on the table on screen."""
        self.table_model.set_heat_enabled(enabled)
        self.heat_scale.setVisible(enabled and self.analysis is not None)

    @property
    def heatmap_palette(self) -> HeatPalette:
        """Palette the table and its legend are drawn with."""
        return self.table_model.heat_palette

    def set_heatmap_palette(self, palette: HeatPalette) -> None:
        """Recolour the table and its legend - *Settings > Heatmap...* accepted.

        The numbers, the maximum and the scroll position stay as they are: only
        the hue of every background changes, so a palette can be tried without
        rebuilding the table.
        """
        self.table_model.set_heat_palette(palette)
        self.heat_scale.set_heat_palette(palette)

    def _update_actions(self) -> None:
        """Follow the table: grey the buttons out, refresh an open graph."""
        has_table = self.analysis is not None
        self.export_button.setEnabled(has_table)
        self.chart_button.setEnabled(has_table)
        self.heat_check.setEnabled(has_table)
        self.heat_scale.setVisible(has_table and self.heat_check.isChecked())
        dialog = self._chart_dialog
        if dialog is None or not dialog.isVisible():
            return
        if has_table:
            dialog.set_table(self.analysis)
        else:  # the data is gone: an empty graph would be misleading
            dialog.close()

    # -- exporting and plotting ---------------------------------------------
    def set_export_dir(self, folder) -> None:
        """Export the next table into ``folder`` (the window's remembered one).

        Only the fallback changes: while the analysed series has a source file,
        the export still lands beside it (``None`` or ``""`` restores the home
        folder this tab starts with).
        """
        self._export_dir = Path(folder) if folder else Path.home()

    def _default_export_path(self) -> Path:
        """``<variable>_exceedance_<period>.csv`` in the folder of the imported file.

        The dialog opens where the analysed CSV was read from, so the export lands
        beside its source. A series without a file (built in memory) falls back to
        the folder of the last export - the one remembered from the previous run
        until this session exports something itself. The period is part of the name
        (``hs_exceedance_1Jan-31Dec.csv``), because the file itself carries no date
        and two periods would otherwise overwrite each other.
        """
        field_name = self.analysis.field_name if self.analysis else "exceedance"
        source = getattr(self.series, "source_path", None)
        folder = Path(source).parent if source is not None else self._export_dir
        period = period_slug(*self.period.month_day())
        return folder / f"{field_name}_exceedance_{period}.csv"

    def _export_table(self) -> Path | None:
        """Ask for a file name and write the table on screen there.

        The file holds what the table shows - one row per range with its two bounds,
        then the twelve months and the year - so it can be opened as-is in a
        spreadsheet. The days the table covers are not part of it (the file is
        numbers only), so the status bar names them instead. Returns the file
        written, or ``None`` when the user cancelled or nothing has been analysed.
        """
        table = self.analysis
        if table is None:
            return None
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Export the exceedance table",
            str(self._default_export_path()),
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return None  # cancelled
        target = Path(path)
        try:
            write_csv_frame(exceedance_frame(table), target)
        except MetoceanFormatError as exc:
            self.statusMessage.emit("The table could not be exported.")
            QMessageBox.critical(self, "Cannot export the table", str(exc))
            return None
        self._export_dir = target.parent
        self.folderUsed.emit(target.parent)
        # A table of a few days says which ones: the file holds no date itself.
        period = "" if table.is_full_year else f" ({table.period_label})"
        self.statusMessage.emit(
            f"Exported {table.band_count} range(s){period} to {target.name}."
        )
        return target

    def _show_chart(self) -> ExceedanceChartDialog | None:
        """Open the graph window (one instance, kept in step with the table)."""
        if self.analysis is None:
            return None
        if self._chart_dialog is None:
            # Parented to the tab, so closing the window closes the graph with it.
            self._chart_dialog = ExceedanceChartDialog(self.analysis, self)
        else:
            self._chart_dialog.set_table(self.analysis)
        self._chart_dialog.show()
        self._chart_dialog.raise_()
        self._chart_dialog.activateWindow()
        return self._chart_dialog

