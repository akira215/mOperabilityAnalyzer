"""Hs-Tp tab: how the record's samples spread over Hs and Tp bands together.

The tab is fed by the import tab (``ImportView.seriesLoaded``), so it always
describes exactly what the user sees in the preview - after re-binding a column and
after row deletion. Three controls drive the table: the width of the Hs bands, the
width of the Tp bands, and the **period** it covers - the same *Begin* / *End* pair
of days of the year the exceedance tab shows, never a year, so a period narrower
than the year mixes the same days of every year of the record
(:mod:`app.views.month_day_calendar`). *Export table as...* writes the table on
screen - the filtered one - to a CSV file (the columns come from
:func:`~app.analysis.hstp.hstp_frame`), and its proposed name carries the period
(``hs_tp_table_1Jan-31Dec.csv``).

The table is a scatter matrix: **one row per Hs band**, **one column per Tp band**,
each cell the percentage of the period falling in that combination of sea states. A
Hs band takes **two columns**, its lower and upper bound, under a caption centred
over both; a Tp band takes **two header rows**, its lower and upper bound, under a
caption centred over the block of Tp columns (see :class:`HsTpHeader`). The last
column is the *Total* of the row - the share of the whole Hs band, whatever the
period - in bold and set apart by a strong rule, as in the exceedance tab.

Under the table, *Colour scale* tints every cell of the grid by its value
(:mod:`app.views.heat`) and shows the legend of the ramp - the strongest shade is the
largest cell of the table, so the sea states the record is made of stand out.
Clearing the box gives the plain table back.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..analysis.exceedance import FULL_YEAR_BEGIN, FULL_YEAR_END, period_slug
from ..analysis.hstp import (
    HS_LABEL,
    HS_STEP,
    HS_UNIT,
    TOTAL_HEADER,
    TP_LABEL,
    TP_STEP,
    TP_UNIT,
    HsTpJointTable,
    hs_tp_table,
    hstp_frame,
)
from ..models.metocean import MetoceanFormatError, write_csv_frame
from .exceedance_table_model import RANGE_HEADER_ROLE
from .heat import HeatPalette, HeatScale
from .hstp_table_model import (
    FIRST_TP_COLUMN,
    LOWER_COLUMN,
    TP_BOUNDS_ROLE,
    TP_CAPTION_ROLE,
    UPPER_COLUMN,
    HsTpTableModel,
)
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


def _step_spin(default: float, tooltip: str) -> QDoubleSpinBox:
    """Entry field of a band width, shared by the Hs and the Tp control."""
    spin = QDoubleSpinBox()
    spin.setDecimals(2)
    spin.setRange(MINIMUM_STEP, MAXIMUM_STEP)
    spin.setSingleStep(STEP_INCREMENT)
    # Without keyboard tracking a typed "0.75" is not tabulated as "0.0", "0.7",
    # ... on every keystroke: the table follows Enter, the arrows or losing focus.
    spin.setKeyboardTracking(False)
    spin.setToolTip(tooltip)
    spin.setValue(default)
    return spin


class HsTpHeader(QHeaderView):
    """Horizontal header: the Hs caption over two columns, the Tp bounds on two rows.

    The Hs band is described by the two bound columns under one caption centred over
    them. A Tp band is described by two header rows holding its lower and its upper
    bound, under a caption centred over the whole block of period columns. The total
    column spans all three rows and closes the header with the cells' own rule.
    """

    #: Caption row, then the lower and the upper bound of a Tp band.
    ROWS = 3

    def __init__(self, parent=None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)

    def _row_height(self) -> int:
        """Height of one header row: the height a plain header would take."""
        return super().sizeHint().height()

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(self._row_height() * self.ROWS)
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setHeight(self._row_height() * self.ROWS)
        return hint

    def paintSection(self, painter, rect, logical_index) -> None:
        super().paintSection(painter, rect, logical_index)
        model = self.model()
        if not isinstance(model, HsTpTableModel):
            return
        row = max(rect.height() // self.ROWS, 1)
        painter.save()
        # QHeaderView clips the painter to the section being painted; both captions
        # are wider than that, so the clip has to go.
        painter.setClipping(False)
        painter.setPen(self.palette().color(QPalette.ColorRole.ButtonText))
        if logical_index == model.total_column:
            self._paint_divider(painter, rect)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, TOTAL_HEADER)
        elif logical_index in (LOWER_COLUMN, UPPER_COLUMN):
            self._paint_hs_section(painter, rect, logical_index, row)
        else:
            self._paint_tp_section(painter, rect, logical_index, row, model)
        painter.restore()
        if logical_index != model.total_column:
            self._paint_row_rule(painter, rect, row)

    def _paint_hs_section(self, painter, rect, logical_index, row) -> None:
        """``Hs (m)`` over both bound columns, then *lower* / *upper* under it."""
        if logical_index == UPPER_COLUMN:
            # Drawn while painting the *last* bound column: sections are painted
            # left to right, so drawing it from the first one let the second
            # section's background erase its right half.
            caption = self._header_text(LOWER_COLUMN, RANGE_HEADER_ROLE)
            left = self.sectionViewportPosition(LOWER_COLUMN)
            area = QRect(left, rect.top(), rect.right() + 1 - left, row)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, caption)
        labels = QRect(
            rect.left(), rect.top() + row, rect.width(), rect.height() - row
        )
        text = "lower" if logical_index == LOWER_COLUMN else "upper"
        painter.drawText(labels, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_tp_section(self, painter, rect, logical_index, row, model) -> None:
        """The band's two bounds on the two rows, and the caption over all of them."""
        bound_rects = self._bound_rects(rect, row)
        bounds = self._header_data(logical_index, TP_BOUNDS_ROLE) or ()
        for area, text in zip(bound_rects, bounds):
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)
        if logical_index != model.total_column - 1:
            return
        left = self.sectionViewportPosition(FIRST_TP_COLUMN)
        area = QRect(left, rect.top(), rect.right() + 1 - left, row)
        caption = self._header_text(FIRST_TP_COLUMN, TP_CAPTION_ROLE)
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, caption)

    def _bound_rects(self, rect, row) -> tuple[QRect, QRect]:
        """The lower and the upper bound row of a Tp column."""
        lower = QRect(rect.left(), rect.top() + row, rect.width(), row)
        upper = QRect(
            rect.left(), lower.bottom() + 1, rect.width(), rect.height() - 2 * row
        )
        return lower, upper

    def _header_text(self, section: int, role: int) -> str:
        """Text the model publishes for ``section`` under ``role``."""
        model = self.model()
        if model is None:
            return ""
        return model.headerData(section, Qt.Orientation.Horizontal, role) or ""

    def _header_data(self, section: int, role: int):
        """Data the model publishes for ``section`` under ``role``."""
        model = self.model()
        if model is None:
            return None
        return model.headerData(section, Qt.Orientation.Horizontal, role)

    def _paint_row_rule(self, painter, rect, row) -> None:
        """A thin line under the caption row, so the three rows read as a table."""
        painter.fillRect(
            QRect(rect.left(), rect.top() + row - 1, rect.width(), 1),
            self.palette().color(QPalette.ColorRole.Mid),
        )

    def _paint_divider(self, painter, rect) -> None:
        """The strong rule of the cells, continued through the header."""
        painter.fillRect(
            QRect(rect.left(), rect.top(), DIVIDER_WIDTH, rect.height()),
            self.palette().color(QPalette.ColorRole.ButtonText),
        )


class TotalRuleDelegate(LeftRuleDelegate):
    """The rule of the *Total* column, which moves when the Tp step changes.

    The delegate is installed on the whole view - the exceedance table can install
    its own on a fixed column, but here the total column is the last one of however
    many Tp bands the current step gives - so it asks the model which column to set
    apart.
    """

    def paint(self, painter, option, index) -> None:
        model = index.model()
        if not isinstance(model, HsTpTableModel):
            return
        if index.column() == model.total_column:
            super().paint(painter, option, index)
            return
        QStyledItemDelegate.paint(self, painter, option, index)


class HsTpView(QWidget):
    """Joint Hs-Tp frequency table of the loaded series."""

    #: Message for the window's status bar (results of an export, mostly).
    statusMessage = Signal(str)

    #: Emitted with the folder an export was written to, so the window can
    #: remember it for the next run (``app.preferences``). A cancelled dialog
    #: never emits.
    folderUsed = Signal(object)  # emits a Path

    #: Hint shown while there is nothing to tabulate.
    _empty_hint = "Load a metocean file holding both Hs and Tp."

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.series = None
        #: Table currently on screen (``None`` before a load or without samples).
        self.analysis: HsTpJointTable | None = None
        #: Folder of the last CSV export - the fallback for the next dialog when the
        #: tabulated series has no source file (the imported file's folder wins).
        #: The window seeds it with the folder it remembers from the last run.
        self._export_dir = Path.home()
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        self.hs_step_label = QLabel(f"{HS_LABEL} range step ({HS_UNIT}):")
        controls.addWidget(self.hs_step_label)
        self.hs_step_spin = _step_spin(
            HS_STEP,
            "Width of the Hs ranges: one row per step, from 0 up to the largest "
            f"value. Defaults to {HS_STEP:g} {HS_UNIT}, as in the exceedance tab.",
        )
        self.hs_step_spin.valueChanged.connect(self._refresh)
        controls.addWidget(self.hs_step_spin)
        controls.addSpacing(24)
        self.tp_step_label = QLabel(f"{TP_LABEL} range step ({TP_UNIT}):")
        controls.addWidget(self.tp_step_label)
        self.tp_step_spin = _step_spin(
            TP_STEP,
            "Width of the Tp ranges: one column per step, from 0 up to the "
            f"largest value. Defaults to {TP_STEP:g} {TP_UNIT}.",
        )
        self.tp_step_spin.valueChanged.connect(self._refresh)
        controls.addWidget(self.tp_step_spin)
        controls.addSpacing(24)

        # The period the table covers: the same day-of-the-year pair, with the same
        # rule, as the exceedance tab (see views/month_day_calendar).
        self.period = PeriodFields()
        self.period.set_month_day(FULL_YEAR_BEGIN, FULL_YEAR_END)
        self.period.periodChanged.connect(self._refresh)
        controls.addWidget(self.period)
        controls.addStretch(1)

        # Acts on the table below, so it stays grey until there is one.
        self.export_button = QPushButton("Export table as...")
        self.export_button.setToolTip(
            "Write the table to a new CSV file: one row per Hs range, one column "
            "per Tp range and the total of every row, with the percentages the "
            "table shows."
        )
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export_table)
        controls.addWidget(self.export_button)
        layout.addLayout(controls)

        self.table = QTableView()
        self.table_model = HsTpTableModel()
        self.table.setModel(self.table_model)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        # The total column sits behind a strong rule and its numbers are bold.
        self.table.setItemDelegate(TotalRuleDelegate(self.table))
        self.header = HsTpHeader(self.table)
        self.table.setHorizontalHeader(self.header)
        # The Tp columns share the width; the two bound columns and the total column
        # get a fixed width from _fit_columns once the model has columns (a header
        # without sections only remembers the global mode).
        self.header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        # How to read the tint, and the switch that turns it off for a plain table.
        # The two sit together, right under the table they describe.
        scale_row = QHBoxLayout()
        self.heat_check = QCheckBox("Colour scale")
        self.heat_check.setChecked(True)
        self.heat_check.setToolTip(
            "Tint every cell of the grid by its value: the strongest shade is the "
            "largest share of the table, a 0 % cell stays plain. The two bound "
            "columns and the Total column keep their normal background."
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

        self.hs_step_spin.setEnabled(False)
        self.tp_step_spin.setEnabled(False)
        self.period.setEnabled(False)
        # Nothing to shade and nothing to describe before a file is loaded.
        self.heat_check.setEnabled(False)
        self.heat_scale.setVisible(False)

    # -- data ---------------------------------------------------------------
    def set_series(self, series) -> None:
        """Tabulate ``series`` (or clear the tab when it is ``None``).

        Both steps are kept as the user typed them: there is no variable to switch
        here, so re-binding a column or deleting a row in the preview must not reset
        them - and the period survives it the same way, because it says which days
        of the year are of interest, not which file is open.
        """
        self.series = series
        can_tabulate = (
            series is not None and series.hs is not None and series.tp is not None
        )
        self.hs_step_spin.setEnabled(can_tabulate)
        self.tp_step_spin.setEnabled(can_tabulate)
        self.period.setEnabled(can_tabulate)
        self._refresh()

    # -- rendering ----------------------------------------------------------
    def _fit_columns(self) -> None:
        """Size the two bound columns and the total column to their text.

        The per-section modes are set here rather than in ``_build``: a header
        without sections only remembers the global mode, so those columns would fall
        back to *Stretch* once the model hands out its columns.
        """
        metrics = QFontMetrics(self.header.font())
        caption = self.table_model.headerData(
            LOWER_COLUMN, Qt.Orientation.Horizontal, RANGE_HEADER_ROLE
        )
        width = metrics.horizontalAdvance(caption or "") // 2 + BOUND_PADDING
        # The two bound columns also carry the "lower" / "upper" labels of their
        # header row, which are wider than a bound itself.
        labels = max(
            metrics.horizontalAdvance("lower"), metrics.horizontalAdvance("upper")
        )
        width = max(width, labels + BOUND_PADDING)
        table = self.table_model.table
        edges = np.zeros(0) if table is None else np.asarray(table.hs_edges)
        if edges.size:
            widest = max(
                metrics.horizontalAdvance(format_bound(edge)) for edge in edges
            )
            width = max(width, widest + BOUND_PADDING)
        width = max(width, MIN_BOUND_WIDTH)
        for column in (LOWER_COLUMN, UPPER_COLUMN):
            self.header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.Interactive
            )
            self.table.setColumnWidth(column, width)
        # The total column only has to hold "Total" and a percentage.
        total = self.table_model.total_column
        total_width = (
            max(
                metrics.horizontalAdvance(TOTAL_HEADER),
                metrics.horizontalAdvance("100.00"),
            )
            + BOUND_PADDING
        )
        self.header.setSectionResizeMode(total, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(total, total_width)

    def _refresh(self, *_args) -> None:
        """Rebuild the table for the current Hs and Tp steps and the period."""
        self.analysis = None
        self.table_model.set_table(None)
        if self.series is None or self.series.hs is None or self.series.tp is None:
            self.summary_label.setText(self._empty_hint)
            self._update_actions()
            return
        try:
            analysis = hs_tp_table(
                self.series,
                self.hs_step_spin.value(),
                self.tp_step_spin.value(),
                *self.period.month_day(),
            )
        except ValueError as exc:  # a quantity vanished from the series
            self.summary_label.setText(str(exc))
            self._update_actions()
            return

        self.analysis = analysis
        self.table_model.set_table(analysis)
        self._fit_columns()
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
        """Palette the grid and its legend are drawn with."""
        return self.table_model.heat_palette

    def set_heatmap_palette(self, palette: HeatPalette) -> None:
        """Recolour the grid and its legend - *Settings > Heatmap...* accepted.

        The numbers, the maximum and the scroll position stay as they are: only
        the hue of every background changes, so a palette can be tried without
        rebuilding the table.
        """
        self.table_model.set_heat_palette(palette)
        self.heat_scale.set_heat_palette(palette)

    def _update_actions(self) -> None:
        """Follow the table: the export button and the ramp need one."""
        has_table = self.analysis is not None
        self.export_button.setEnabled(has_table)
        self.heat_check.setEnabled(has_table)
        self.heat_scale.setVisible(has_table and self.heat_check.isChecked())

    # -- exporting ----------------------------------------------------------
    def set_export_dir(self, folder) -> None:
        """Export the next table into ``folder`` (the window's remembered one).

        Only the fallback changes: while the tabulated series has a source file,
        the export still lands beside it (``None`` or ``""`` restores the home
        folder this tab starts with).
        """
        self._export_dir = Path(folder) if folder else Path.home()

    def _default_export_path(self) -> Path:
        """``hs_tp_table_<period>.csv`` in the folder of the imported file.

        The dialog opens where the tabulated CSV was read from, so the export lands
        beside its source. A series without a file (built in memory) falls back to
        the folder of the last export - the one remembered from the previous run
        until this session exports something itself. The period is part of the name
        (``hs_tp_table_1Jan-31Dec.csv``), because the file itself carries no date and
        two periods would otherwise overwrite each other.
        """
        source = getattr(self.series, "source_path", None)
        folder = Path(source).parent if source is not None else self._export_dir
        period = period_slug(*self.period.month_day())
        return folder / f"hs_tp_table_{period}.csv"

    def _export_table(self) -> Path | None:
        """Ask for a file name and write the table on screen there.

        The file holds what the table shows - one row per Hs range with its two
        bounds, one column per Tp range and the total of the row - so it can be
        opened as-is in a spreadsheet; a period narrower than the year is named in
        the status bar, since the file itself carries no date. Returns the file
        written, or ``None`` when the user cancelled or nothing has been tabulated.
        """
        table = self.analysis
        if table is None:
            return None
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Export the Hs-Tp table",
            str(self._default_export_path()),
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return None  # cancelled
        target = Path(path)
        try:
            write_csv_frame(hstp_frame(table), target)
        except MetoceanFormatError as exc:
            self.statusMessage.emit("The table could not be exported.")
            QMessageBox.critical(self, "Cannot export the table", str(exc))
            return None
        self._export_dir = target.parent
        self.folderUsed.emit(target.parent)
        # A table of a few days says which ones: the file holds no date itself.
        period = "" if table.is_full_year else f" ({table.period_label})"
        self.statusMessage.emit(
            f"Exported {table.hs_count} {HS_LABEL} range(s) x {table.tp_count} "
            f"{TP_LABEL} range(s){period} to {target.name}."
        )
        return target
