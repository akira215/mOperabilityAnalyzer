"""Read-only Qt table model that exposes a whole metocean series.

A ``QTableWidget`` needs one item object per cell, which is why the preview used to
be truncated. Reading straight from the series arrays through a
:class:`QAbstractTableModel` costs memory per *visible* cell only, so a hindcast
with hundreds of thousands of samples opens instantly and scrolls to the end.
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from ..models.metocean import MetoceanSeries

#: Sample columns of the preview, in display order: (attribute, header).
PREVIEW_FIELDS: tuple[tuple[str, str], ...] = (
    ("hs", "Hs (m)"),
    ("tp", "Tp (s)"),
    ("wind_speed", "Wind (m/s)"),
    ("current_speed", "Current (m/s)"),
)

_ALIGN_RIGHT = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

#: Column that supplies the time axis, as recorded in ``series.column_names``.
TIMESTAMP_FIELD = "timestamp"


def _with_source(title: str, source: str | None) -> str:
    """``"Hs (m)"`` -> ``"Hs (m) [VWH$]"`` when the CSV column is known."""
    return f"{title} [{source}]" if source else title


class MetoceanTableModel(QAbstractTableModel):
    """All samples of ``series``: timestamp first, then the available variables."""

    def __init__(self, series: MetoceanSeries | None = None, parent=None) -> None:
        super().__init__(parent)
        self._series: MetoceanSeries | None = None
        self._fields: tuple[tuple[str, str], ...] = ()
        self._headers: list[str] = ["Timestamp"]
        self.set_series(series)

    # -- population ---------------------------------------------------------
    def set_series(self, series: MetoceanSeries | None) -> None:
        """Show ``series`` (or nothing when it is ``None``).

        Each header names the CSV column it was mapped from, so the user can see
        which source column a value came from without leaving the table.
        """
        self.beginResetModel()
        self._series = series
        self._fields = tuple(
            (name, title)
            for name, title in PREVIEW_FIELDS
            if series is not None and getattr(series, name) is not None
        )
        sources = dict(series.column_names) if series is not None else {}
        # The timestamp is always the first column, mirroring PREVIEW_FIELDS order.
        self._headers = [_with_source("Timestamp", sources.get(TIMESTAMP_FIELD))]
        self._headers += [
            _with_source(title, sources.get(name)) for name, title in self._fields
        ]
        self.endResetModel()

    @property
    def series(self) -> MetoceanSeries | None:
        return self._series

    @property
    def field_names(self) -> list[str]:
        """Series attributes that currently have a column, in display order."""
        return [name for name, _title in self._fields]

    @property
    def base_headers(self) -> list[str]:
        """Headers without the ``[source column]`` suffix.

        Used by the view as a stable key for user-adjusted column widths, which
        must not jump when only the source column of a mapping changes.
        """
        return ["Timestamp"] + [title for _name, title in self._fields]

    # -- QAbstractTableModel ------------------------------------------------
    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self._series is None or parent.isValid():
            return 0
        return len(self._series)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if self._series is None or parent.isValid():
            return 0
        return len(self._headers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self._series is None:
            return None
        row = index.row()
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return str(self._series.timestamps[row])
            values = getattr(self._series, self._fields[column - 1][0])
            return f"{values[row]:.2f}"
        if role == Qt.ItemDataRole.TextAlignmentRole and column > 0:
            return _ALIGN_RIGHT
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._headers[section]
        return section + 1
