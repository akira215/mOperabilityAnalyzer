"""Editable Hs-Tp operability grid widget (checkbox matrix).

The rows are the Hs bands and the columns the Tp bands, which is the way the joint Hs-Tp
table of the analysis tab is read: Hs down, Tp across. A cell is a **band** of sea
states - one Hs band crossed with one Tp band - and its header names the two edges it
sits between (``0 - 1`` for the first row of a 1 m grid), so a tick says the same thing
twice: what the user entered and what the estimator applies.

The grid is built from three numbers per axis - lowest edge, highest edge, step - and
**every band is exactly one step wide**. The edges run ``lowest, lowest + step, ...`` and
the axis stops on the first edge at or above the highest value, so a range the step does
not divide is covered by its last band instead of by a band of another width: 0-4 m at
1 m gives 0-1, 1-2, 2-3, 3-4, and at 1.5 m it gives 0-1.5, 1.5-3, 3-4.5. The table stores
the **centre** of each band, which is what makes the band lookup of
:func:`app.analysis.operability.workable_mask` split the record exactly on the edges the
headers print.

There is nothing to apply: every control redraws the grid as it moves, and the ticks are
carried over - a sea state the grid already held keeps its answer, and a newly added one
takes the answer of the nearest band the grid had, so widening a range never silently
resets the limits the user has been entering. Double-clicking a row or column header
ticks the whole line, or clears it when it is already fully ticked.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..models.activity import HsTpTable, band_centres, band_edges

#: Caption above the matrix: which axis is which, what a tick means, and the shortcut.
GRID_HINT = (
    "Rows: Hs (m), columns: Tp (s). A ticked sea state is one the task can work in; "
    "changing a range or a step redraws the grid and keeps the ticks already set. "
    "Double-click a row or column header to tick that whole line, or to clear it."
)

#: Highest value the range controls offer (metres for Hs, seconds for Tp).
MAX_LIMIT = 60.0

#: Most bands the grid will build in one go; a finer setting is refused, not frozen.
MAX_CELLS = 2500


def _dspin(
    value: float, step: float, minimum: float = 0.0, maximum: float = MAX_LIMIT
) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(minimum, maximum)
    spin.setDecimals(2)
    spin.setSingleStep(step)
    spin.setValue(value)
    return spin


def _band_centres(low: float, high: float, step: float) -> list[float]:
    """The centre of every band those three numbers make, as plain floats.

    :func:`app.models.activity.band_edges` decides where the edges fall - every band
    one step wide, the axis ending on the first edge at or above ``high`` - and
    :func:`app.models.activity.band_centres` takes the middle of each, which is the
    value the table stores.
    """
    return [float(value) for value in band_centres(band_edges(low, high, step))]


def _step_of(values: list[float]) -> float:
    """Width of the bands, read back out of their centres (``1.0`` when there is one)."""
    if len(values) < 2:
        return 1.0
    return float(np.round(values[1] - values[0], 6))


def _edges_of(centres: list[float]) -> list[float]:
    """The edges around band centres: ``[0.5, 1.5]`` -> ``[0, 1, 2]``.

    A table keeps one value per band - its centre - because that is what the band lookup
    needs; half a step to either side gives the edges back, so loading a task and touching
    nothing leaves its grid exactly as it was saved.
    """
    if not centres:
        return []
    half = _step_of(centres) / 2.0
    edges = [max(0.0, round(centres[0] - half, 6))]
    edges.extend(round(value + half, 6) for value in centres)
    return edges


def _band_labels(edges: list[float]) -> list[str]:
    """Each band as the two edges it sits between: ``["0 - 1", "1 - 2"]``."""
    return [f"{low:g} - {high:g}" for low, high in zip(edges[:-1], edges[1:])]


def _axis_text(edges: list[float], unit: str) -> str:
    """``"0 - 4 m every 1 m"``: the span and the step an axis was built at.

    An axis on screen always has at least one band, hence two edges.
    """
    return f"{edges[0]:g} - {edges[-1]:g} {unit} every {_step_of(edges):g} {unit}"


def _carried(
    answers: dict[tuple[float, float], bool],
    old_hs: list[float],
    old_tp: list[float],
    hs: list[float],
    tp: list[float],
) -> list[list[bool]]:
    """Lay the ticks of the old grid over the new one (``True`` where it has none).

    Each new band takes the answer of the nearest band the grid had, which is itself
    whenever the range only grew: a widened grid therefore repeats the limit the user
    drew on its edge instead of forgetting it.
    """
    if not answers or not old_hs or not old_tp:
        return [[True] * len(tp) for _ in hs]
    rows = [min(range(len(old_hs)), key=lambda r: abs(old_hs[r] - value)) for value in hs]
    columns = [
        min(range(len(old_tp)), key=lambda c: abs(old_tp[c] - value)) for value in tp
    ]
    return [[answers[(old_hs[r], old_tp[c])] for c in columns] for r in rows]


class HsTpGrid(QWidget):
    """A checkbox grid: rows = Hs bands, columns = Tp bands."""

    def __init__(self, table: HsTpTable | None = None, parent=None) -> None:
        super().__init__(parent)
        # The centre of each band, i.e. exactly what the table stores (see ``_edges_of``).
        self._hs: list[float] = []
        self._tp: list[float] = []
        # Rows are Hs and columns are Tp on screen; the model keeps the transpose.
        self._workable: list[list[bool]] = []
        # Set while the controls are pointed at a loaded table, so they do not redraw.
        self._loading = False
        self._build()
        if table is not None:
            self.set_table(table)
        else:
            self.rebuild(0.0, 1.0, 4.0, 4.0, 2.0, 20.0)
            self._tie_bounds()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        controls = QVBoxLayout()
        hs_row = QHBoxLayout()
        hs_row.addWidget(QLabel("Hs min"))
        self.hs_min = _dspin(0.0, 0.5)
        hs_row.addWidget(self.hs_min)
        hs_row.addWidget(QLabel("Hs max"))
        self.hs_max = _dspin(4.0, 0.5)
        hs_row.addWidget(self.hs_max)
        hs_row.addWidget(QLabel("Hs step"))
        self.hs_step = _dspin(1.0, 0.5, minimum=0.1)
        hs_row.addWidget(self.hs_step)
        hs_row.addStretch(1)
        all_btn = QPushButton("All workable")
        all_btn.clicked.connect(lambda: self._set_all(True))
        hs_row.addWidget(all_btn)
        none_btn = QPushButton("None")
        none_btn.clicked.connect(lambda: self._set_all(False))
        hs_row.addWidget(none_btn)
        controls.addLayout(hs_row)

        tp_row = QHBoxLayout()
        tp_row.addWidget(QLabel("Tp min"))
        self.tp_min = _dspin(4.0, 1.0)
        tp_row.addWidget(self.tp_min)
        tp_row.addWidget(QLabel("Tp max"))
        self.tp_max = _dspin(20.0, 1.0)
        tp_row.addWidget(self.tp_max)
        tp_row.addWidget(QLabel("Tp step"))
        self.tp_step = _dspin(2.0, 1.0, minimum=0.1)
        tp_row.addWidget(self.tp_step)
        tp_row.addStretch(1)
        controls.addLayout(tp_row)
        layout.addLayout(controls)

        hint = QLabel(GRID_HINT)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # What the three numbers of each axis just made: the table in words, right above
        # it, so a step change is readable in digits as well as in the headers.
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 0)
        self.table.setCornerButtonEnabled(False)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.verticalHeader().setToolTip(
            "Double-click a row to tick the whole Hs range, or to clear it."
        )
        self.table.horizontalHeader().setToolTip(
            "Double-click a column to tick the whole Tp range, or to clear it."
        )
        # A whole line at a time: a band of Hs is often workable or not as a block.
        self.table.verticalHeader().sectionDoubleClicked.connect(self._toggle_row)
        self.table.horizontalHeader().sectionDoubleClicked.connect(self._toggle_column)
        layout.addWidget(self.table, 1)

        # There is no "Rebuild" button: the grid follows the controls on its own.
        for spin in (
            self.hs_min,
            self.hs_max,
            self.hs_step,
            self.tp_min,
            self.tp_max,
            self.tp_step,
        ):
            spin.valueChanged.connect(self._rebuild_from_controls)

    def _rebuild_from_controls(self, *_args) -> None:
        """A control moved: redraw the grid at once, keeping the ticks already set."""
        if self._loading:
            return
        self._loading = True
        try:
            self._tie_bounds()
            hs_min, hs_max = self.hs_min.value(), self.hs_max.value()
            tp_min, tp_max = self.tp_min.value(), self.tp_max.value()
            hs_step, tp_step = self.hs_step.value(), self.tp_step.value()
        finally:
            self._loading = False
        self.rebuild(hs_min, hs_step, hs_max, tp_min, tp_step, tp_max)

    def _tie_bounds(self) -> None:
        """Keep each lowest value at or below its highest, inside the same ceiling.

        Raising the lowest value lifts the highest with it, so a range can be moved up
        the axis without first having to type the new top; lowering the highest below
        the lowest is stopped by the spin itself. A table loaded from a plan may reach
        past the default ceiling, so the ceiling follows the values instead of clipping
        them to something the grid is not showing.
        """
        hs_limit = max(MAX_LIMIT, self.hs_min.value(), self.hs_max.value())
        self.hs_max.setMinimum(self.hs_min.value())
        self.hs_min.setMaximum(hs_limit)
        self.hs_max.setMaximum(hs_limit)
        tp_limit = max(MAX_LIMIT, self.tp_min.value(), self.tp_max.value())
        self.tp_max.setMinimum(self.tp_min.value())
        self.tp_min.setMaximum(tp_limit)
        self.tp_max.setMaximum(tp_limit)

    def rebuild(self, hs_min, hs_step, hs_max, tp_min, tp_step, tp_max) -> None:
        """Show the grid of these edges, carrying the ticks on screen over to it."""
        if hs_step <= 0 or tp_step <= 0:
            return
        hs = _band_centres(hs_min, hs_max, hs_step)
        tp = _band_centres(tp_min, tp_max, tp_step)
        if not hs or not tp:
            return
        if len(hs) * len(tp) > MAX_CELLS:
            self.summary.setText(
                f"{len(hs)} Hs x {len(tp)} Tp bands is more than the {MAX_CELLS} sea "
                "states the grid builds at once - use a coarser step."
            )
            return
        answers = self._answers()
        old_hs, old_tp = self._hs, self._tp
        self._hs, self._tp = hs, tp
        self._workable = _carried(answers, old_hs, old_tp, hs, tp)
        self._render()

    def _answers(self) -> dict[tuple[float, float], bool]:
        """The ticks currently on screen, by ``(Hs, Tp)``."""
        answers: dict[tuple[float, float], bool] = {}
        for row, hs in enumerate(self._hs):
            for column, tp in enumerate(self._tp):
                item = self.table.item(row, column)
                if item is not None:
                    answers[(hs, tp)] = item.checkState() == Qt.CheckState.Checked
        return answers

    def _render(self) -> None:
        """Draw ``self._workable`` (rows = Hs, columns = Tp) with both headers."""
        self.table.clear()
        self.table.setRowCount(len(self._hs))
        self.table.setColumnCount(len(self._tp))
        self.table.setVerticalHeaderLabels(_band_labels(_edges_of(self._hs)))
        self.table.setHorizontalHeaderLabels(_band_labels(_edges_of(self._tp)))
        for row in range(len(self._hs)):
            for column in range(len(self._tp)):
                item = QTableWidgetItem()
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                state = (
                    Qt.CheckState.Checked
                    if self._workable[row][column]
                    else Qt.CheckState.Unchecked
                )
                item.setCheckState(state)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
        self._update_summary()

    def _update_summary(self) -> None:
        """The grid in the numbers the controls are set to, so a step is readable."""
        hs_edges, tp_edges = _edges_of(self._hs), _edges_of(self._tp)
        cells = len(self._hs) * len(self._tp)
        self.summary.setText(
            f"{len(self._hs)} Hs rows x {len(self._tp)} Tp columns = {cells} sea states "
            f"({_axis_text(hs_edges, 'm')}, {_axis_text(tp_edges, 's')})"
        )

    def _set_all(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item is not None:
                    item.setCheckState(state)

    # -- a whole line at a time ----------------------------------------------

    def _toggle_line(self, items: list[QTableWidgetItem | None]) -> None:
        """Tick every box of a line, or clear the line when it is already all ticked."""
        boxes = [item for item in items if item is not None]
        if not boxes:
            return
        all_checked = all(box.checkState() == Qt.CheckState.Checked for box in boxes)
        state = Qt.CheckState.Unchecked if all_checked else Qt.CheckState.Checked
        for box in boxes:
            box.setCheckState(state)

    def _toggle_row(self, row: int) -> None:
        """A row header was double-clicked: the whole Hs band, or none of it."""
        self._toggle_line(
            [self.table.item(row, column) for column in range(self.table.columnCount())]
        )

    def _toggle_column(self, column: int) -> None:
        """A column header was double-clicked: the whole Tp band, or none of it."""
        self._toggle_line(
            [self.table.item(row, column) for row in range(self.table.rowCount())]
        )

    # -- the table of a task -------------------------------------------------

    def _sync_controls(self) -> None:
        """Point the controls at the bands on screen, without redrawing the grid.

        Opening an existing task must not leave the controls at the dialog's defaults:
        the first step taken on one of them would otherwise redraw the grid at ranges
        the task never had. The lowest edge matters as much as the highest - a task
        whose Hs starts at 0.5 m must not be re-based at 0 by its first step change.
        """
        hs_edges, tp_edges = _edges_of(self._hs), _edges_of(self._tp)
        self._loading = True
        try:
            # Open the spins wide enough for this table before setting the values: the
            # ceiling of the previous one (or the default) may be below them.
            hs_limit = max(MAX_LIMIT, hs_edges[-1])
            tp_limit = max(MAX_LIMIT, tp_edges[-1])
            for spin in (self.hs_min, self.hs_max):
                spin.setRange(0.0, hs_limit)
            for spin in (self.tp_min, self.tp_max):
                spin.setRange(0.0, tp_limit)
            self.hs_min.setValue(hs_edges[0])
            self.hs_max.setValue(hs_edges[-1])
            self.hs_step.setValue(_step_of(self._hs))
            self.tp_min.setValue(tp_edges[0])
            self.tp_max.setValue(tp_edges[-1])
            self.tp_step.setValue(_step_of(self._tp))
            self._tie_bounds()
        finally:
            self._loading = False

    def set_table(self, table: HsTpTable) -> None:
        """Show ``table``: its Hs band centres are the rows, its Tp ones the columns."""
        self._hs = [
            float(value) for value in np.asarray(table.hs_thresholds, dtype=float)
        ]
        self._tp = [
            float(value) for value in np.asarray(table.tp_thresholds, dtype=float)
        ]
        workable = np.asarray(table.workable, dtype=bool)  # the model's (Tp, Hs) layout
        self._workable = [
            [bool(workable[column][row]) for column in range(len(self._tp))]
            for row in range(len(self._hs))
        ]
        self._sync_controls()
        self._render()

    def to_table(self) -> HsTpTable:
        """The edited grid, in the model's layout: one row per Tp band, column per Hs.

        Each band is stored as its centre, which is what the band lookup of the analysis
        needs: half a step either side of a centre is exactly the band the header prints.
        """
        if not self._hs or not self._tp:
            raise ValueError("The Hs-Tp grid is empty.")
        workable = np.zeros((len(self._tp), len(self._hs)), dtype=bool)
        for row in range(len(self._hs)):
            for column in range(len(self._tp)):
                item = self.table.item(row, column)
                workable[column, row] = (
                    item is not None and item.checkState() == Qt.CheckState.Checked
                )
        return HsTpTable(np.array(self._hs), np.array(self._tp), workable)
