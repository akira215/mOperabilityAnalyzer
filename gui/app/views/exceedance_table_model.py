"""Read-only Qt table model for a monthly exceedance table.

Same rationale as :mod:`metocean_table_model`: a ``QTableWidget`` needs one item
object per cell, and dirty data can make the table long - a MEDS "missing" sentinel of
10 000 m/s on a 0.5 m/s grid is 20 000 rows x 15 columns. Exposing the numpy arrays
through a :class:`QAbstractTableModel` costs per *visible* cell only, so changing
variable or step stays instant whatever the file contains.

A range is split over two columns (``0`` then ``0.25``) for legibility. Those two
columns carry no header text of their own: the caption (``"Hs (m)"``) is published
under :data:`RANGE_HEADER_ROLE` so the view can draw it once, centred over both.

Every percentage cell - the twelve months and the year - also carries a background
tint scaled to its value (:mod:`app.views.heat`), so the ranges the record is made
of stand out. The two bound columns never do: they hold a value, not a share.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QFont

from ..analysis.exceedance import MONTH_NAMES, YEAR_HEADER, MonthlyExceedance
from .heat import HeatTintMixin, percentage_maximum
from .range_table import format_bound

_ALIGN_CENTER = int(Qt.AlignmentFlag.AlignCenter)

#: What a cell of a month without samples shows (0 % and "no data" differ).
NO_DATA_TEXT = "-"

#: Columns holding the lower and the upper bound of a range (``0`` and ``0.25``).
LOWER_COLUMN = 0
UPPER_COLUMN = 1

#: First and last month column; January is column 2, December column 13.
FIRST_MONTH_COLUMN = UPPER_COLUMN + 1
LAST_MONTH_COLUMN = FIRST_MONTH_COLUMN + len(MONTH_NAMES) - 1

#: Column holding the year total, right of the twelve months.
YEAR_COLUMN = LAST_MONTH_COLUMN + 1

#: Role under which the model hands out the caption shared by the two bound
#: columns (``"Hs (m)"``), for the header that spans them.
RANGE_HEADER_ROLE = int(Qt.ItemDataRole.UserRole) + 1


class ExceedanceTableModel(HeatTintMixin, QAbstractTableModel):
    """Range bounds, then one percentage column per month, then the year total."""

    def __init__(
        self, table: Optional[MonthlyExceedance] = None, parent=None
    ) -> None:
        super().__init__(parent)
        self._table: Optional[MonthlyExceedance] = None
        # Built on first use: a QFont needs a QApplication that a bare model may not
        # have yet at construction time.
        self._bold_font: Optional[QFont] = None
        self.set_table(table)

    # -- population ---------------------------------------------------------
    def set_table(self, table: Optional[MonthlyExceedance]) -> None:
        """Show ``table`` (or nothing when it is ``None``)."""
        self.beginResetModel()
        self._table = table
        # The ramp peaks on the strongest month *or* year cell: the year column is
        # tinted like the months, so its shares take part in the comparison.
        self._maximum = (
            0.0
            if table is None
            else percentage_maximum(table.percentages, table.year_percentages)
        )
        self.endResetModel()

    @property
    def table(self) -> Optional[MonthlyExceedance]:
        return self._table

    def value_at(self, row: int, column: int) -> Optional[float]:
        """Number behind a cell, or ``None`` when the cell holds no percentage.

        The first two columns give the lower and the upper bound of the range, the
        month columns give that month's percentage (``None`` when the month has no
        sample at all) and the last column gives the year percentage.
        """
        if self._table is None or not 0 <= row < self._table.band_count:
            return None
        if column == LOWER_COLUMN:
            return float(self._table.edges[row])
        if column == UPPER_COLUMN:
            return float(self._table.edges[row + 1])
        if FIRST_MONTH_COLUMN <= column <= LAST_MONTH_COLUMN:
            value = self._table.percentages[column - FIRST_MONTH_COLUMN, row]
            return None if not np.isfinite(value) else float(value)
        if column == YEAR_COLUMN:
            return float(self._table.year_percentages[row])
        return None

    def _year_font(self) -> QFont:
        """Bold font of the year column, built once."""
        if self._bold_font is None:
            self._bold_font = QFont()
            self._bold_font.setBold(True)
        return self._bold_font

    # -- QAbstractTableModel ------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self._table is None or parent.isValid():
            return 0
        return self._table.band_count

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self._table is None or parent.isValid():
            return 0
        return YEAR_COLUMN + 1

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self._table is None:
            return None
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column in (LOWER_COLUMN, UPPER_COLUMN):
                return format_bound(self.value_at(index.row(), column))
            value = self.value_at(index.row(), column)
            if value is None:
                return NO_DATA_TEXT
            return f"{value:.2f}"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return _ALIGN_CENTER
        if role == Qt.ItemDataRole.FontRole and column == YEAR_COLUMN:
            return self._year_font()
        if role == Qt.ItemDataRole.BackgroundRole:
            if column in (LOWER_COLUMN, UPPER_COLUMN):
                return None  # a bound is a value, not a share: no ramp
            return self.cell_background(self.value_at(index.row(), column))
        if role == Qt.ItemDataRole.ToolTipRole:
            if column in (LOWER_COLUMN, UPPER_COLUMN):
                return (
                    f"{self._table.label} between {self._table.labels[index.row()]} "
                    f"{self._table.unit}"
                )
            if column == YEAR_COLUMN:
                return "Share of every sample of the record"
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
                if self._table is None:
                    return "Range"
                return f"{self._table.label} ({self._table.unit})"
            # The caption is drawn once over both columns by the view's header.
            return "" if role == Qt.ItemDataRole.DisplayRole else None
        if section == YEAR_COLUMN:
            if role == Qt.ItemDataRole.DisplayRole:
                return YEAR_HEADER
            return None
        if not FIRST_MONTH_COLUMN <= section <= LAST_MONTH_COLUMN:
            return None
        name = MONTH_NAMES[section - FIRST_MONTH_COLUMN]
        if role == Qt.ItemDataRole.DisplayRole:
            return name[:3]
        if role == Qt.ItemDataRole.ToolTipRole:
            return name
        return None

