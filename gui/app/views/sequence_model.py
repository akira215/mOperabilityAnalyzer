"""Table model of the task sequence - the *Table* half of the Activities tab.

The tab offers two views of **one** model: the Gantt of :mod:`.timeline_view` and this
table. Neither owns the data: both read the :class:`~app.models.sequence.TaskSequence`
the tab holds, which is what makes "edit in the table, see the bar move" true rather
than a promise.

The table edits what a table is good at - the name, the durations, the two limits -
and shows the rest: the mode, the relations (authored in the task panel below, or by
dragging one bar onto another) and the planned start and end of the row. A relation is
never typed into a cell: it is a choice between two tasks, and a combo box of one
hundred names is the worst possible way to offer it.

Suspend and resume hours keep their values on an uninterruptible task but are not
editable there: the mode is what decides whether they are charged at all
(:attr:`~app.models.activity.Activity.effective_suspend_hours`), so a greyed cell is
the honest picture of a number the plan does not use.
"""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtWidgets import QComboBox, QStyledItemDelegate

from ..analysis.schedule import PlannedTask, planned_schedule
from ..models.activity import Activity, ExecutionMode
from ..models.sequence import TaskSequence

#: Column index of every field the model shows.
NUMBER_COLUMN = 0
NAME_COLUMN = 1
MODE_COLUMN = 2
DURATION_COLUMN = 3
SUSPEND_COLUMN = 4
RESUME_COLUMN = 5
PREDECESSORS_COLUMN = 6
START_COLUMN = 7
END_COLUMN = 8
WIND_COLUMN = 9
CURRENT_COLUMN = 10
GRID_COLUMN = 11

HEADERS = (
    "#",
    "Task",
    "Mode",
    "Duration (h)",
    "Suspend (h)",
    "Resume (h)",
    "Predecessors",
    "Start (h)",
    "End (h)",
    "Max wind (m/s)",
    "Max current (m/s)",
    "Hs-Tp grid",
)

#: Columns the user may type into (the mode is chosen, the relations are linked).
EDITABLE = {
    NAME_COLUMN,
    MODE_COLUMN,
    DURATION_COLUMN,
    SUSPEND_COLUMN,
    RESUME_COLUMN,
    WIND_COLUMN,
    CURRENT_COLUMN,
}

#: Columns printed on the right: everything that is a number.
RIGHT_ALIGNED = {
    NUMBER_COLUMN,
    DURATION_COLUMN,
    SUSPEND_COLUMN,
    RESUME_COLUMN,
    START_COLUMN,
    END_COLUMN,
    WIND_COLUMN,
    CURRENT_COLUMN,
}


def predecessors_text(sequence: TaskSequence, task: Activity) -> str:
    """How the table and the panel print a task's relations in one line.

    The relation reads in planning's own words (``Survey - Finish to Start``) and is
    separated by a dash rather than bracketed: ``Finish to Start (Coupled)`` already
    carries parentheses of its own.
    """
    parts = []
    for link in task.links:
        parts.append(f"{sequence.name_of(link.predecessor)} - {link.kind.label}")
    return ", ".join(parts)


class ModeDelegate(QStyledItemDelegate):
    """Combo box of the two execution modes, so the cell cannot hold a third one."""

    def createEditor(self, parent, option, index):
        editor = QComboBox(parent)
        for mode in ExecutionMode:
            editor.addItem(mode.label, mode)
        return editor

    def setEditorData(self, editor, index):
        position = editor.findText(str(index.data(Qt.ItemDataRole.EditRole)))
        editor.setCurrentIndex(max(0, position))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)



def _mode_from(value) -> ExecutionMode:
    """Accept an :class:`ExecutionMode`, its value or the label the combo shows."""
    if isinstance(value, ExecutionMode):
        return value
    text = str(value).strip().lower()
    for mode in ExecutionMode:
        if text in (mode.value, mode.label.lower()):
            return mode
    raise ValueError(f"Unknown execution mode {value!r}.")


def _hours(value: float) -> str:
    """Hour mark as the table prints it (two decimals, so columns line up)."""
    return f"{value:.2f}"


class SequenceTableModel(QAbstractTableModel):
    """Adapter over a :class:`TaskSequence`, plus the plan the rows belong to."""

    #: Emitted after a cell edit changed the sequence (the views then redraw).
    sequenceChanged = Signal()

    #: Emitted with the reason a typed value was refused (the tab shows it).
    editRejected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.sequence = TaskSequence()
        self.plan: list[PlannedTask] = []

    # -- wiring ------------------------------------------------------------

    def set_sequence(self, sequence: TaskSequence | None) -> None:
        """Show ``sequence`` - the object the tab and the Gantt share."""
        self.beginResetModel()
        self.sequence = sequence if sequence is not None else TaskSequence()
        self.plan = self._plan_of(self.sequence)
        self.endResetModel()

    def refresh_plan(self) -> None:
        """Recompute the planned start and end of every row (keeps scroll and selection)."""
        self.plan = self._plan_of(self.sequence)
        if self.rowCount():
            self.dataChanged.emit(
                self.index(0, START_COLUMN),
                self.index(self.rowCount() - 1, END_COLUMN),
                [Qt.ItemDataRole.DisplayRole],
            )

    def notify_changed(self) -> None:
        """Repaint every row after an edit made outside the table (panel, Gantt)."""
        self.refresh_plan()
        if self.rowCount():
            self.dataChanged.emit(
                self.index(0, NAME_COLUMN),
                self.index(self.rowCount() - 1, len(HEADERS) - 1),
            )

    @staticmethod
    def _plan_of(sequence: TaskSequence) -> list[PlannedTask]:
        try:
            return planned_schedule(sequence)
        except ValueError:  # a cycle: the tab refuses to build one, a file could hold one
            return []

    def planned(self, uid: str) -> PlannedTask | None:
        """The planned row of ``uid``, if the plan holds it."""
        for item in self.plan:
            if item.uid == uid:
                return item
        return None

    def row_of(self, uid: str) -> int:
        """Row of a task, or ``-1`` when the model does not hold it."""
        for row, task in enumerate(self.sequence):
            if task.uid == uid:
                return row
        return -1

    def task_at(self, row: int) -> Activity | None:
        """The task of a row, or ``None`` for a row the sequence does not have."""
        if 0 <= row < len(self.sequence):
            return self.sequence[row]
        return None

    # -- QAbstractTableModel ----------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.sequence)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(HEADERS):
            return HEADERS[section]
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        task = self.task_at(index.row())
        column = index.column()
        if task is not None and column in EDITABLE:
            if column in (SUSPEND_COLUMN, RESUME_COLUMN) and task.is_uninterruptible:
                # The value is shown and kept, it is just not charged - so it is not
                # offered for editing either.
                return flags
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        task = self.task_at(index.row())
        if task is None:
            return None
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(task, column)
        if role == Qt.ItemDataRole.EditRole:
            return self._edit_value(task, column)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            alignment = (
                Qt.AlignmentFlag.AlignRight
                if column in RIGHT_ALIGNED
                else Qt.AlignmentFlag.AlignLeft
            )
            return int(alignment | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(task, column)
        return None

    def _display(self, task: Activity, column: int):
        planned = self.planned(task.uid)
        if column == NUMBER_COLUMN:
            return str(self.sequence.index_of(task.uid) + 1)
        if column == NAME_COLUMN:
            return task.name
        if column == MODE_COLUMN:
            return task.mode.label
        if column == DURATION_COLUMN:
            return f"{task.duration_hours:g}"
        if column in (SUSPEND_COLUMN, RESUME_COLUMN):
            value = task.suspend_hours if column == SUSPEND_COLUMN else task.resume_hours
            return "-" if task.is_uninterruptible else f"{value:g}"
        if column == PREDECESSORS_COLUMN:
            return predecessors_text(self.sequence, task) or "-"
        if column == START_COLUMN:
            return _hours(planned.start_hours) if planned else "-"
        if column == END_COLUMN:
            return _hours(planned.end_hours) if planned else "-"
        if column == WIND_COLUMN:
            return f"{task.max_wind:.2f}"
        if column == CURRENT_COLUMN:
            return f"{task.max_current:.2f}"
        if column == GRID_COLUMN:
            # ``shape`` is the model's (Tp, Hs) layout, while the grid - and the panel
            # above it - are read Hs first, so the cell prints it the other way round.
            tp_count, hs_count = task.hs_tp_table.shape
            return f"{hs_count} Hs x {tp_count} Tp"
        return None

    def _edit_value(self, task: Activity, column: int):
        """What the editor opens with (the plain number, not the formatted text)."""
        if column == NAME_COLUMN:
            return task.name
        if column == MODE_COLUMN:
            return task.mode.label
        if column == DURATION_COLUMN:
            return task.duration_hours
        if column == SUSPEND_COLUMN:
            return task.suspend_hours
        if column == RESUME_COLUMN:
            return task.resume_hours
        if column == WIND_COLUMN:
            return task.max_wind
        if column == CURRENT_COLUMN:
            return task.max_current
        return None

    @staticmethod
    def _tooltip(task: Activity, column: int):
        if column in (SUSPEND_COLUMN, RESUME_COLUMN) and task.is_uninterruptible:
            return (
                "Not charged while the task is uninterruptible: switch it to "
                "Continuous to spend suspend and resume hours on every stop."
            )
        if column == PREDECESSORS_COLUMN:
            return (
                "Authored in the task panel below, or by dragging one bar of the Gantt "
                "onto another."
            )
        if column in (START_COLUMN, END_COLUMN):
            return (
                "Planned elapsed hours: no weather downtime is included. The waiting "
                "time itself is what the Results tab estimates."
            )
        if column == MODE_COLUMN:
            return (
                "Uninterruptible: the duration must be met in one go. "
                "Continuous: the work hours may be collected over several attempts, "
                "each stop costing suspend + resume hours."
            )
        if column == GRID_COLUMN:
            return (
                "The Hs-Tp grid of this task - double click it to change which sea "
                "states are workable."
            )
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        """Commit one typed cell; a refused value leaves the sequence untouched."""
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        task = self.task_at(index.row())
        if task is None:
            return False
        column = index.column()
        try:
            if column == NAME_COLUMN:
                updated = replace(task, name=str(value).strip())
            elif column == MODE_COLUMN:
                updated = replace(task, mode=_mode_from(value))
            elif column == DURATION_COLUMN:
                updated = replace(task, duration_hours=float(value))
            elif column == SUSPEND_COLUMN:
                updated = replace(task, suspend_hours=float(value))
            elif column == RESUME_COLUMN:
                updated = replace(task, resume_hours=float(value))
            elif column == WIND_COLUMN:
                updated = replace(task, max_wind=float(value))
            elif column == CURRENT_COLUMN:
                updated = replace(task, max_current=float(value))
            else:
                return False
        except (TypeError, ValueError) as exc:
            self.editRejected.emit(str(exc))
            return False
        if updated == task:
            return True
        self.sequence.replace(task.uid, updated)
        self.refresh_plan()
        self.dataChanged.emit(
            self.index(index.row(), 0),
            self.index(index.row(), len(HEADERS) - 1),
        )
        self.sequenceChanged.emit()
        return True
