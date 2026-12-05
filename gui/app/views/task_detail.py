"""The panel under the Gantt: every field of the selected task, edited in place.

The Activities tab edits a task in one of two places - a cell of the table, or this
panel - and both write through the :class:`~app.models.sequence.TaskSequence` the tab
holds, so neither can drift from the other or from the bars above them.

The panel is where the fields a table row cannot carry live: the Hs-Tp grid (opened in
its own dialog, because a grid needs room) and the *predecessors*, which are a list of
other tasks with a relation each. Neither is a free-text field for a reason: a relation
is a choice between tasks that exist, and a Hs-Tp table is a grid.

The two execution modes decide the shape of the form. An uninterruptible task cannot be
stopped, so its suspend and resume fields are greyed out with the numbers still in
them - switching back to continuous restores what the author typed, which is what one
expects from a form that greys a field rather than one that forgets it.
"""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..models.activity import Activity, ExecutionMode, HsTpTable, LinkKind
from ..models.sequence import TaskSequence
from .hstp_grid import HsTpGrid

#: Longest duration the form accepts (a year), matching the validator in the model.
MAX_HOURS = 24 * 366

#: Text the panel shows when it has no task (nothing is selected above).
EMPTY_HINT = (
    "Select a task to edit it: click one of its bars in the Gantt, or a row in the "
    "table."
)


class HsTpDialog(QDialog):
    """The Hs-Tp grid of one task, in a dialog of its own (a grid needs room)."""

    def __init__(self, table: HsTpTable, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(640, 480)
        layout = QVBoxLayout(self)
        self.grid = HsTpGrid()
        self.grid.set_table(table)
        layout.addWidget(self.grid, 1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def table(self) -> HsTpTable:
        """The edited grid."""
        return self.grid.to_table()



class TaskDetailPanel(QWidget):
    """Form for one task of the sequence, written straight through to the sequence."""

    #: The sequence changed here (the tab refreshes the table, the Gantt and the state).
    changed = Signal()

    #: Something was refused, with the reason (the tab shows it in the state label).
    message = Signal(str)

    #: *Edit grid...* was pressed, with the uid of the task whose grid is wanted. The
    #: panel does not commit the grid itself: the tab owns that one path, so the button
    #: here and a double click on the table's *Hs-Tp grid* cell land in the same code.
    gridRequested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.sequence = TaskSequence()
        self._task: Activity | None = None
        self._loading = False
        self._build()
        self._apply_mode()
        self.setEnabled(False)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.hint = QLabel(EMPTY_HINT)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        columns = QHBoxLayout()

        fields = QGroupBox("Task")
        form = QFormLayout(fields)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Installation of jacket")
        self.name_edit.editingFinished.connect(self._commit_name)
        form.addRow("Name", self.name_edit)

        self.mode_combo = QComboBox()
        for mode in ExecutionMode:
            self.mode_combo.addItem(mode.label, mode)
        self.mode_combo.currentIndexChanged.connect(self._commit_mode)
        form.addRow("Mode", self.mode_combo)

        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(1.0, float(MAX_HOURS))
        self.duration_spin.setDecimals(1)
        self.duration_spin.setSuffix(" h")
        self.duration_spin.valueChanged.connect(self._commit_duration)
        form.addRow("Duration", self.duration_spin)

        self.suspend_spin = QDoubleSpinBox()
        self.suspend_spin.setRange(0.0, float(MAX_HOURS))
        self.suspend_spin.setDecimals(1)
        self.suspend_spin.setSuffix(" h")
        self.suspend_spin.setToolTip(
            "Time lost at every stop: demobilising, securing the site, waiting for the "
            "next vessel. Charged only when the task is continuous."
        )
        self.suspend_spin.valueChanged.connect(self._commit_suspend)
        form.addRow("Suspend", self.suspend_spin)

        self.resume_spin = QDoubleSpinBox()
        self.resume_spin.setRange(0.0, float(MAX_HOURS))
        self.resume_spin.setDecimals(1)
        self.resume_spin.setSuffix(" h")
        self.resume_spin.setToolTip(
            "Time lost at every restart, after the weather window reopens. Charged only "
            "when the task is continuous."
        )
        self.resume_spin.valueChanged.connect(self._commit_resume)
        form.addRow("Resume", self.resume_spin)

        self.wind_spin = QDoubleSpinBox()
        self.wind_spin.setRange(0.0, 100.0)
        self.wind_spin.setDecimals(2)
        self.wind_spin.valueChanged.connect(self._commit_limits)
        form.addRow("Max wind speed (m/s)", self.wind_spin)

        self.current_spin = QDoubleSpinBox()
        self.current_spin.setRange(0.0, 20.0)
        self.current_spin.setDecimals(2)
        self.current_spin.valueChanged.connect(self._commit_limits)
        form.addRow("Max current speed (m/s)", self.current_spin)

        grid_row = QHBoxLayout()
        self.grid_label = QLabel("-")
        self.grid_button = QPushButton("Edit grid...")
        self.grid_button.clicked.connect(self._edit_grid)
        grid_row.addWidget(self.grid_label, 1)
        grid_row.addWidget(self.grid_button)
        form.addRow("Hs-Tp table", grid_row)
        columns.addWidget(fields, 2)

        links = QGroupBox("Starts after")
        link_layout = QVBoxLayout(links)
        self.link_list = QListWidget()
        self.link_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.link_list.itemSelectionChanged.connect(self._sync_unlink_button)
        link_layout.addWidget(self.link_list, 1)

        row = QHBoxLayout()
        link_layout.addLayout(row)
        self.predecessor_combo = QComboBox()
        row.addWidget(self.predecessor_combo, 2)
        self.kind_combo = QComboBox()
        for kind in LinkKind:
            self.kind_combo.addItem(kind.label, kind)
        row.addWidget(self.kind_combo, 2)

        buttons = QHBoxLayout()
        self.link_button = QPushButton("Link")
        self.link_button.setToolTip(
            "Make the chosen task a predecessor of this one. Linking the same pair "
            "again replaces the relation rather than adding a second one."
        )
        self.link_button.clicked.connect(self._add_link)
        self.unlink_button = QPushButton("Unlink")
        self.unlink_button.clicked.connect(self._remove_link)
        self.unlink_button.setEnabled(False)
        buttons.addWidget(self.link_button)
        buttons.addWidget(self.unlink_button)
        buttons.addStretch(1)
        link_layout.addLayout(buttons)
        columns.addWidget(links, 3)

        layout.addLayout(columns)


    # -- content -----------------------------------------------------------

    @property
    def task(self) -> Activity | None:
        """The task being edited, if any."""
        return self._task

    def set_sequence(self, sequence: TaskSequence | None) -> None:
        """Point the panel at the sequence the tab edits."""
        self.sequence = sequence if sequence is not None else TaskSequence()

    def set_task(self, uid: str | None) -> None:
        """Load the task with ``uid`` into the form (``None`` empties the panel)."""
        self._task = None
        if uid:
            try:
                self._task = self.sequence.get(uid)
            except KeyError:
                self._task = None
        self._load_fields()
        self._reload_links()
        self._reload_predecessors()
        self._apply_mode()
        self.setEnabled(self._task is not None)
        self.hint.setVisible(self._task is None)

    def _load_fields(self) -> None:
        task = self._task
        self._loading = True
        try:
            if task is None:
                self.name_edit.clear()
                for spin in (
                    self.duration_spin,
                    self.suspend_spin,
                    self.resume_spin,
                    self.wind_spin,
                    self.current_spin,
                ):
                    spin.setValue(0.0)
                self.grid_label.setText("-")
                return
            self.name_edit.setText(task.name)
            self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(task.mode)))
            self.duration_spin.setValue(float(task.duration_hours))
            self.suspend_spin.setValue(float(task.suspend_hours))
            self.resume_spin.setValue(float(task.resume_hours))
            self.wind_spin.setValue(float(task.max_wind))
            self.current_spin.setValue(float(task.max_current))
            # The grid shows Hs down the rows and Tp across the columns; ``shape`` is
            # the model's (Tp, Hs) layout, so it is read back the other way round.
            tp_count, hs_count = task.hs_tp_table.shape
            self.grid_label.setText(f"{hs_count} Hs x {tp_count} Tp bands")
        finally:
            self._loading = False

    def _apply_mode(self) -> None:
        """Grey the stop costs on an uninterruptible task; they are not charged there."""
        continuous = self._task is not None and self._task.is_continuous
        for spin in (self.suspend_spin, self.resume_spin):
            spin.setEnabled(continuous)
            spin.setToolTip(
                "Time lost at every stop and every restart (demobilise, wait for the "
                "window, come back). Charged only when the task is continuous - an "
                "uninterruptible task runs through and has no stops."
            )

    def _reload_links(self) -> None:
        self.link_list.clear()
        if self._task is None:
            self._sync_unlink_button()
            return
        for link in self._task.links:
            known = link.predecessor in self.sequence.uids
            position = self.sequence.index_of(link.predecessor) + 1 if known else 0
            label = (
                f"{position}. {self.sequence.name_of(link.predecessor)} - "
                f"{link.kind.label}"
            )
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, link.predecessor)
            self.link_list.addItem(item)
        self._sync_unlink_button()

    def _reload_predecessors(self) -> None:
        self.predecessor_combo.clear()
        if self._task is None:
            return
        for position, candidate in enumerate(self.sequence, start=1):
            if candidate.uid == self._task.uid:
                continue
            self.predecessor_combo.addItem(f"{position}. {candidate.name}", candidate.uid)

    def _sync_unlink_button(self) -> None:
        self.unlink_button.setEnabled(
            self._task is not None and self.link_list.currentItem() is not None
        )


    # -- editing -----------------------------------------------------------

    def _commit(self, **fields) -> None:
        """Write one change through to the sequence, or put the old value back."""
        if self._loading or self._task is None:
            return
        try:
            updated = replace(self._task, **fields)
        except ValueError as exc:
            self.message.emit(str(exc))
            self._load_fields()
            return
        if updated == self._task:
            return
        self.sequence.replace(self._task.uid, updated)
        self._task = updated
        self._apply_mode()
        self.changed.emit()

    def _commit_name(self) -> None:
        if self._task is None:
            return
        name = self.name_edit.text().strip()
        if name == self._task.name:
            return
        self._commit(name=name)
        if self.name_edit.text().strip() != self._task.name:
            self._load_fields()

    def _commit_mode(self) -> None:
        mode = self.mode_combo.currentData()
        if mode is not None and self._task is not None:
            self._commit(mode=mode)

    def _commit_duration(self, value) -> None:
        self._commit(duration_hours=float(value))

    def _commit_suspend(self, value) -> None:
        self._commit(suspend_hours=float(value))

    def _commit_resume(self, value) -> None:
        self._commit(resume_hours=float(value))

    def _commit_limits(self, _value=None) -> None:
        self._commit(
            max_wind=float(self.wind_spin.value()),
            max_current=float(self.current_spin.value()),
        )

    def _edit_grid(self) -> None:
        """Ask the tab for the Hs-Tp grid of the task on screen.

        The dialog and the write belong to
        :meth:`~app.views.activity_view.ActivityView._edit_grid`, which the table's
        *Hs-Tp grid* cell - double click or ``Enter`` - uses as well: one commit path,
        so a validation or a refresh added to it serves both ways in.
        """
        if self._task is None:
            return
        self.gridRequested.emit(self._task.uid)

    # -- relations ---------------------------------------------------------

    def _add_link(self) -> None:
        if self._task is None:
            return
        predecessor = self.predecessor_combo.currentData()
        if not predecessor:
            self.message.emit("A relation needs two tasks: add another task first.")
            return
        kind = self.kind_combo.currentData() or LinkKind.FINISH_TO_START
        try:
            self.sequence.link(predecessor, self._task.uid, kind)
        except (KeyError, ValueError) as exc:
            self.message.emit(str(exc))
            return
        self._task = self.sequence.get(self._task.uid)
        self._reload_links()
        self._reload_predecessors()
        self.changed.emit()

    def _remove_link(self) -> None:
        item = self.link_list.currentItem()
        if self._task is None or item is None:
            return
        self.sequence.unlink(item.data(Qt.ItemDataRole.UserRole), self._task.uid)
        self._task = self.sequence.get(self._task.uid)
        self._reload_links()
        self.changed.emit()
