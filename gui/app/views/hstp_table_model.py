"""Read-only Qt table model for the Hs-Tp joint frequency table.

Same rationale as :mod:`metocean_table_model` and :mod:`exceedance_table_model`: the
cells are computed on demand from the numpy arrays of
:class:`~app.analysis.hstp.HsTpJointTable`, so changing a step stays instant even
when a hindcast spreads over thousands of bands.

The layout mirrors the exceedance table. A Hs band takes **two columns**, its lower
and upper bound, and carries no header of its own: the caption (``"Hs (m)"``) is
published under :data:`RANGE_HEADER_ROLE` so the view can draw it once, centred over
both. Then come **one column per Tp band** - the view draws their two bounds on two
header rows, handed out under :data:`TP_BOUNDS_ROLE`, under the :data:`TP_CAPTION_ROLE`
caption - and a last **Total** column with the share of the whole Hs band.

Every cell of the grid also carries a background tint scaled to its value
(:mod:`app.views.heat`), so the sea states the record is made of stand out. The
bound columns and the *Total* column never do: the ramp describes a cell of the
grid, not a bound and not a row total.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QFont

from ..analysis.hstp import (
    HS_LABEL,
    HS_UNIT,
    TOTAL_HEADER,
    TP_LABEL,
    TP_UNIT,
    HsTpJointTable,
)
from .exceedance_table_model import RANGE_HEADER_ROLE
from .heat import HeatTintMixin, percentage_maximum
from .range_table import format_bound

_ALIGN_CENTER = int(Qt.AlignmentFlag.AlignCenter)

#: Columns holding the lower and the upper bound of a Hs band (``0`` and ``0.25``).
LOWER_COLUMN = 0
UPPER_COLUMN = 1

#: First column holding a Tp band; the last column of the table is the total.
FIRST_TP_COLUMN = UPPER_COLUMN + 1

#: Role under which a Tp column hands out its caption (``"Tp (s)"``), drawn once
#: over the whole block of Tp columns.
TP_CAPTION_ROLE = RANGE_HEADER_ROLE + 1

#: Role under which a Tp column hands out ``(lower, upper)``: the two header rows
#: that describe its band.
TP_BOUNDS_ROLE = TP_CAPTION_ROLE + 1


def total_column(table: Optional[HsTpJointTable]) -> int:
    """Index of the *Total* column of ``table``, i.e. the last column."""
    tp_count = 0 if table is None else table.tp_count
    return FIRST_TP_COLUMN + tp_count


class HsTpTableModel(HeatTintMixin, QAbstractTableModel):
    """One row per Hs band: its two bounds, one column per Tp band, then the total."""

    def __init__(self, table: Optional[HsTpJointTable] = None, parent=None) -> None:
        super().__init__(parent)
        self._table: Optional[HsTpJointTable] = None
        # Built on first use: a QFont needs a QApplication that a bare model may not
        # have yet at construction time.
        self._bold_font: Optional[QFont] = None
        self.set_table(table)

    # -- population ---------------------------------------------------------
    def set_table(self, table: Optional[HsTpJointTable]) -> None:
        """Show ``table`` (or nothing when it is ``None``)."""
        self.beginResetModel()
        self._table = table
        # Only the grid takes the tint, so only the grid sets the maximum: a row
        # total is always larger than the cells of its row and would flatten them.
        self._maximum = (
            0.0 if table is None else percentage_maximum(table.percentages)
        )
        self.endResetModel()

    @property
    def table(self) -> Optional[HsTpJointTable]:
        return self._table

    @property
    def total_column(self) -> int:
        """Index of the *Total* column, i.e. the last one."""
        return total_column(self._table)

    def value_at(self, row: int, column: int) -> Optional[float]:
        """Number behind a cell, or ``None`` when the cell holds no percentage.

        The first two columns give the lower and the upper bound of the Hs band, the
        Tp columns give the share of the record in that Hs band *and* that Tp band,
        and the last column the share of the Hs band whatever the period.
        """
        table = self._table
        if table is None or not 0 <= row < table.hs_count:
            return None
        if column == LOWER_COLUMN:
            return float(table.hs_edges[row])
        if column == UPPER_COLUMN:
            return float(table.hs_edges[row + 1])
        if FIRST_TP_COLUMN <= column < self.total_column:
            value = table.percentages[row, column - FIRST_TP_COLUMN]
            return None if not np.isfinite(value) else float(value)
        if column == self.total_column:
            value = table.hs_totals[row]
            return None if not np.isfinite(value) else float(value)
        return None

    def _total_font(self) -> QFont:
        """Bold font of the total column, built once."""
        if self._bold_font is None:
            self._bold_font = QFont()
            self._bold_font.setBold(True)
        return self._bold_font

    # -- QAbstractTableModel ------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self._table is None or parent.isValid():
            return 0
        return self._table.hs_count

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self._table is None or parent.isValid():
            return 0
        return self.total_column + 1

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self._table is None:
            return None
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column in (LOWER_COLUMN, UPPER_COLUMN):
                return format_bound(self.value_at(index.row(), column))
            value = self.value_at(index.row(), column)
            return "" if value is None else f"{value:.2f}"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return _ALIGN_CENTER
        if role == Qt.ItemDataRole.FontRole and column == self.total_column:
            return self._total_font()
        if role == Qt.ItemDataRole.BackgroundRole:
            if column in (LOWER_COLUMN, UPPER_COLUMN) or column == self.total_column:
                return None  # a bound or a row total: no ramp
            return self.cell_background(self.value_at(index.row(), column))
        if role == Qt.ItemDataRole.ToolTipRole:
            if column in (LOWER_COLUMN, UPPER_COLUMN):
                return (
                    f"{HS_LABEL} between {self._table.hs_labels[index.row()]} "
                    f"{HS_UNIT}"
                )
            if column == self.total_column:
                return f"Share of every sample in this {HS_LABEL} range"
            tp_index = column - FIRST_TP_COLUMN
            if 0 <= tp_index < self._table.tp_count:
                return (
                    f"{HS_LABEL} {self._table.hs_labels[index.row()]} {HS_UNIT}, "
                    f"{TP_LABEL} {self._table.tp_labels[tp_index]} {TP_UNIT}"
                )
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if orientation == Qt.Orientation.Vertical:
            return section + 1 if role == Qt.ItemDataRole.DisplayRole else None
        if section in (LOWER_COLUMN, UPPER_COLUMN):
            if role == RANGE_HEADER_ROLE:
                return f"{HS_LABEL} ({HS_UNIT})"
            # The caption is drawn once over both columns by the view's header.
            return "" if role == Qt.ItemDataRole.DisplayRole else None
        if section == self.total_column:
            if role == Qt.ItemDataRole.DisplayRole:
                return TOTAL_HEADER
            return None
        tp_index = section - FIRST_TP_COLUMN
        if self._table is None or not 0 <= tp_index < self._table.tp_count:
            return None
        if role == TP_CAPTION_ROLE:
            return f"{TP_LABEL} ({TP_UNIT})"
        if role == TP_BOUNDS_ROLE:
            return (
                format_bound(self._table.tp_edges[tp_index]),
                format_bound(self._table.tp_edges[tp_index + 1]),
            )
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{TP_LABEL} between {self._table.tp_labels[tp_index]} {TP_UNIT}"
        # The two bounds are drawn on two header rows by the view, not as a label.
        return "" if role == Qt.ItemDataRole.DisplayRole else None
