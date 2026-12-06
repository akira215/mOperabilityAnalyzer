"""Tab 4: the task sequence - a Gantt, a table and a panel over **one** sequence.

The three views of the tab are three windows onto a single
:class:`~app.models.sequence.TaskSequence`:

* the Gantt (:mod:`.timeline_view`) shows *when* the planned hours fall and carries the
  two gestures a plan needs - drag a row to reorder the sequence, drag the end dot of
  one bar onto another to state a relation; its axis zooms from the whole plan down to
  ten hours across the chart, and the hour ruler stays put while the rows scroll;
* the table (:mod:`.sequence_model`) is the fastest place to fix a name, a duration or
  a limit;
* the panel (:mod:`.task_detail`) holds what needs room or a choice: the Hs-Tp grid and
  the predecessors.

None of them owns the data, so an edit in one is visible in the other two at once -
which is the only way a plan stays believable while it is being shaped.

The plan drawn here is *elapsed planned hours*: no weather downtime is included. The
weather is what the Results tab estimates per task, and the gap between the two is the
point of the exercise.

The plan's own file verbs are in the **Activities** menu beside *File* and
*Metocean data* (*Open Sequence*, *Save Sequence*): the tab holds the tasks, the menu
holds what is done with the file, ``sequenceChanged`` tells the window whether there
is a plan to write, and ``sequenceOpened`` tells it a plan file was just read - which
is how the tab comes to the front when the user asks for a sequence from the menu.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..analysis.schedule import plan_span
from ..models.activity import Activity, LinkKind
from ..models.sequence import TaskSequence
from . import icons
from .activity_dialog import ActivityDialog
from .sequence_model import (
    GRID_COLUMN,
    HEADERS,
    MODE_COLUMN,
    NAME_COLUMN,
    PREDECESSORS_COLUMN,
    ModeDelegate,
    SequenceTableModel,
)
from .task_detail import HsTpDialog, TaskDetailPanel
from .timeline_view import GanttPanel

#: File dialog filter of the plan file (the sequence, not the metocean series).
PLAN_FILTER = "Task plans (*.json);;All files (*)"

#: Side of the small square a toolbar button is drawn in, in pixels.
TOOL_BUTTON_SIZE = 24

#: Size the glyph on a toolbar button is painted at.
TOOL_ICON_SIZE = 16

#: Hint shown when the sequence is empty and the tab has nothing to draw.
EMPTY_MESSAGE = (
    "No tasks yet: add one to start the sequence. Tasks are added after the last one, "
    "and you can reorder them by dragging a bar or with the up / down arrows."
)


class ActivityView(QWidget):
    """The Activities tab: shape a sequence, read its plan, hand the tasks to Results."""

    #: Emitted whenever the tab's sequence is rebuilt - a task added, duplicated,
    #: removed, moved or linked, a plan opened, a project restored or emptied - so
    #: the window's menu can follow "does the tab hold a plan".
    sequenceChanged = Signal(object)  # emits the TaskSequence now on the tab

    #: Emitted once a plan file has been read into the three views - ``_open_plan``
    #: only, because a task added by hand or a project restored is no file being
    #: opened - so the window can bring the tab that shows it to the front.
    sequenceOpened = Signal()

    #: Emitted with the folder a plan dialog ended in - where a plan was read from
    #: or written to - so the window can remember it for the next run
    #: (``app.preferences``). A cancelled dialog never emits.
    folderUsed = Signal(object)  # emits a Path

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.sequence = TaskSequence()
        #: Folder the next plan dialog opens in: the window hands over the one it
        #: remembers from the last run, and each dialog that ends in a file updates
        #: it.
        self._folder: Path | None = None
        self._build()
        self._reload_sequence()

    # -- what the rest of the application sees -----------------------------

    @property
    def activities(self) -> list[Activity]:
        """The tasks in reading order - what the Results tab studies one by one."""
        return self.sequence.tasks

    def set_sequence(self, sequence: TaskSequence | None, message: str | None = None) -> None:
        """Show ``sequence`` in all three views (used when a plan file is opened).

        A plan that is opened comes back *fitted*: the zoom is view state, not a
        property of the plan, so tomorrow's screenshot of the same file is the same
        picture and a plan opened on a small screen is not opened half off-screen.
        """
        self.sequence = sequence if sequence is not None else TaskSequence()
        self.timeline.fit_to_width()
        self._reload_sequence(message=message)

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        self.gantt = GanttPanel()
        self.timeline = self.gantt.timeline
        self.timeline.taskSelected.connect(self._select_uid)
        self.timeline.rowMoved.connect(self._move_row)
        self.timeline.linkDropped.connect(self._link_dropped)
        layout.addLayout(self._build_toolbar())
        self.timeline.viewChanged.connect(self._update_zoom)
        self._install_zoom_shortcuts()

        self.table_model = SequenceTableModel(self)
        self.table_model.sequenceChanged.connect(self._on_cell_edit)
        self.table_model.editRejected.connect(self._show_message)
        self.table = QTableView()
        self.table.setModel(self.table_model)
        self.table.setItemDelegateForColumn(MODE_COLUMN, ModeDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(len(HEADERS)):
            header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.Stretch
                if column in (NAME_COLUMN, PREDECESSORS_COLUMN)
                else QHeaderView.ResizeMode.ResizeToContents,
            )
        self.table.selectionModel().currentRowChanged.connect(self._on_row_changed)
        # Double clicking the *Hs-Tp grid* cell (or Enter on it) opens that task's grid;
        # the editable columns keep editing in place, so the handler ignores them.
        self.table.activated.connect(self._on_activated)

        self.detail = TaskDetailPanel()
        self.detail.changed.connect(self._on_panel_edit)
        self.detail.message.connect(self._show_message)
        self.detail.gridRequested.connect(self._edit_grid)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.gantt)
        splitter.addWidget(self.table)
        splitter.addWidget(self.detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 2)
        splitter.setSizes([260, 220, 280])
        layout.addWidget(splitter, 1)

        self.state = QLabel()
        self.state.setWordWrap(True)
        layout.addWidget(self.state)

    def _build_toolbar(self) -> QHBoxLayout:
        """Two titled frames of small buttons - the task verbs and the zoom.

        The task buttons carry a glyph instead of a word (see :mod:`.icons`): five of
        them spelled out would take the width of the Gantt they sit above. Nothing is
        lost by it - the tooltip says what a button does in a sentence, and its
        accessible name is what a screen reader (and a test) reads. The plan's file
        verbs are not here: *Open Sequence* / *Save Sequence* are in the Activities
        menu, so the strip stays about the plan rather than about a file.
        """
        tint = self.palette().color(QPalette.ColorRole.ButtonText)
        self.add_button = self._tool_button(
            "Add task",
            icons.add_icon(tint),
            self._add_task,
            "Add a task at the end of the sequence.",
        )
        self.duplicate_button = self._tool_button(
            "Duplicate",
            icons.duplicate_icon(tint),
            self._duplicate_task,
            "Copy the selected task (limits and grid, not its relations) below it.",
        )
        self.remove_button = self._tool_button(
            "Remove",
            icons.remove_icon(tint),
            self._remove_task,
            "Remove the selected task and the links that used it.",
        )
        self.up_button = self._tool_button(
            "Move up",
            icons.move_up_icon(tint),
            lambda: self._nudge(-1),
            "Move the selected task one row up.",
        )
        self.down_button = self._tool_button(
            "Move down",
            icons.move_down_icon(tint),
            lambda: self._nudge(1),
            "Move the selected task one row down.",
        )
        edit_group = self._group(
            "Task edit",
            (
                self.add_button,
                self.duplicate_button,
                self.remove_button,
                self.up_button,
                self.down_button,
            ),
        )

        self.zoom_out_button = self._button(
            "-",
            self.timeline.zoom_out,
            "Zoom out one step. It stops at the whole plan (Ctrl+-).",
        )
        self.zoom_in_button = self._button(
            "+",
            self.timeline.zoom_in,
            "Zoom in one step. It stops at 10 h across the chart (Ctrl++).",
        )
        for button in (self.zoom_out_button, self.zoom_in_button):
            button.setFixedSize(TOOL_BUTTON_SIZE, TOOL_BUTTON_SIZE)
        self.fit_button = self._tool_button(
            "Fit the whole plan",
            icons.fit_icon(tint),
            self.timeline.fit_to_width,
            "Fit the whole plan across the chart (Ctrl+0).",
        )
        zoom_group = self._group(
            "Zoom", (self.zoom_out_button, self.zoom_in_button, self.fit_button)
        )

        bar = QHBoxLayout()
        bar.addWidget(edit_group)
        bar.addWidget(zoom_group)
        bar.addStretch(1)
        return bar

    @staticmethod
    def _group(title: str, buttons: tuple[QPushButton, ...]) -> QGroupBox:
        """A titled frame around ``buttons``, tight enough to stay one toolbar row."""
        group = QGroupBox(title)
        row = QHBoxLayout(group)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(4)
        for button in buttons:
            row.addWidget(button)
        return group

    @staticmethod
    def _tool_button(name: str, icon: QIcon, slot, tip: str = "") -> QPushButton:
        """A small square button that shows ``icon`` and nothing else.

        The accessible name is what a screen reader announces and what a test asserts
        on, since the button itself carries no text; the tooltip spells the action out
        for a mouse. Fixed and small, so five of them stay a toolbar strip rather than
        a row of boxes.
        """
        button = QPushButton()
        button.setIcon(icon)
        button.setIconSize(QSize(TOOL_ICON_SIZE, TOOL_ICON_SIZE))
        button.setFixedSize(TOOL_BUTTON_SIZE, TOOL_BUTTON_SIZE)
        button.setAccessibleName(name)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def _install_zoom_shortcuts(self) -> None:
        """``Ctrl`` ``+`` / ``-`` / ``0`` zoom the axis from anywhere on the tab."""
        self._zoom_shortcuts = []
        for keys, slot in (
            ("Ctrl+=", self.timeline.zoom_in),
            ("Ctrl++", self.timeline.zoom_in),
            ("Ctrl+-", self.timeline.zoom_out),
            ("Ctrl+0", self.timeline.fit_to_width),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(slot)
            self._zoom_shortcuts.append(shortcut)

    def _update_zoom(self) -> None:
        """Say which way the axis can still go: a limit shows as a disabled button."""
        self.zoom_out_button.setEnabled(self.timeline.can_zoom_out())
        self.zoom_in_button.setEnabled(self.timeline.can_zoom_in())

    @staticmethod
    def _button(text: str, slot, tip: str = "") -> QPushButton:
        button = QPushButton(text)
        if tip:
            button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    # -- rebuilding the three views ----------------------------------------

    def _reload_sequence(self, select: str | None = None, message: str | None = None) -> None:
        """Rebuild all three views from ``self.sequence`` (after a structural change)."""
        self.table_model.set_sequence(self.sequence)
        self.timeline.set_sequence(self.sequence)
        self.detail.set_sequence(self.sequence)
        if select:
            self._select_uid(select)
            self._update_state(message)
        else:
            self.table.clearSelection()
            self.detail.set_task(None)
            self._update_state(message)
        # Every structural change passes through here, so this is the one place the
        # rest of the application hears about a plan that appeared or went away.
        self.sequenceChanged.emit(self.sequence)

    def _select_uid(self, uid: str | None) -> None:
        """Make ``uid`` the task the table, the Gantt and the panel all show."""
        if not uid:
            self.table.clearSelection()
            self.timeline.set_selected(None)
            self.detail.set_task(None)
            self._update_state()
            return
        row = self.table_model.row_of(uid)
        if row >= 0:
            # Selects the row and, through currentRowChanged, keeps the Gantt and the
            # panel in step; the calls below cover the case where the row was already
            # current and no signal was emitted.
            self.table.selectRow(row)
        self.timeline.set_selected(uid)
        self.detail.set_task(uid)
        self._update_state()

    def _on_row_changed(self, current, _previous=None) -> None:
        """The table's current row moved: follow it in the Gantt and the panel."""
        task = self.table_model.task_at(current.row()) if current.isValid() else None
        uid = task.uid if task is not None else None
        self.timeline.set_selected(uid)
        self.detail.set_task(uid)
        self._update_state()

    def _on_cell_edit(self) -> None:
        """A cell was edited: the plan and the panel show the new value."""
        self.timeline.set_sequence(self.sequence)
        self.detail.set_task(self._selected_uid())
        self._update_state()

    def _on_panel_edit(self) -> None:
        """The panel wrote to the sequence: repaint the table and the Gantt."""
        self.table_model.notify_changed()
        self.timeline.set_sequence(self.sequence)
        self._update_state()

    def _on_activated(self, index) -> None:
        """The *Hs-Tp grid* cell was activated: open the grid of its task.

        Qt emits ``activated`` for a double click **and** for ``Enter`` on the current
        cell, so one connection covers both (and ``doubleClicked`` alone would leave the
        cell dead for a keyboard user). Only that column: every other one either edits
        in place (the model's ``EDITABLE`` columns) or holds plain text, and a double
        click there must keep its own meaning instead of opening a dialog.
        """
        if index is None or not index.isValid() or index.column() != GRID_COLUMN:
            return
        task = self.table_model.task_at(index.row())
        if task is not None:
            self._edit_grid(task.uid)

    def _edit_grid(self, uid: str) -> None:
        """Open the Hs-Tp grid of ``uid`` in its dialog and write the result back.

        The grid had no way in of its own: the cell printed nothing but its shape, so a
        task's grid took two steps - select the row, then reach for the panel's *Edit
        grid...*. From the cell, from ``Enter`` and from that button the edit lands
        here, so there is one place that writes the table and one place that refreshes
        the views. Workability is not a planned duration, so the Gantt keeps its bars
        and only the cell (the shape may have changed) and the panel's summary move.
        """
        try:
            task = self.sequence.get(uid)
        except KeyError:
            return
        dialog = HsTpDialog(task.hs_tp_table.copy(), f"Hs-Tp table - {task.name}", self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            updated = replace(task, hs_tp_table=dialog.table())
            self.sequence.replace(uid, updated)
        except ValueError as exc:  # the model refused the grid: the task stands
            self._show_message(str(exc))
            return
        tp_count, hs_count = updated.hs_tp_table.shape
        self.table_model.notify_changed()
        self.detail.set_task(uid)
        self._update_state(
            f'Updated the Hs-Tp grid of "{updated.name}": '
            f"{hs_count} Hs x {tp_count} Tp bands."
        )

    # -- state -------------------------------------------------------------

    def _selected_uid(self) -> str | None:
        """The task the user is working on, if any (the table decides)."""
        index = self.table.currentIndex()
        task = self.table_model.task_at(index.row()) if index.isValid() else None
        if task is not None:
            return task.uid
        return self.timeline.selected_uid

    def _update_state(self, message: str | None = None) -> None:
        """Say what the sequence is worth right now, or what just happened."""
        problems = self.sequence.problems()
        if problems:
            text = " ".join(problems)
        elif not len(self.sequence):
            text = EMPTY_MESSAGE
        else:
            text = (
                f"{len(self.sequence)} task(s), {plan_span(self.sequence):.1f} h of planned "
                "elapsed time - no weather downtime in it. Drag a bar to reorder, drag its "
                "end dot onto another bar to link the two."
            )
        self.state.setText(f"{message} {text}" if message else text)
        self.state.setStyleSheet("color: #b00020;" if problems else "")

    def _show_message(self, text: str) -> None:
        """Print a refusal where the user is already looking, not in a modal box."""
        self.state.setText(str(text))
        self.state.setStyleSheet("color: #b00020;")

    # -- editing the sequence ----------------------------------------------

    def _add_task(self) -> None:
        """Author a task in the dialog and append it after the last one.

        A new task is linked after the current last task (finish to start): the tab
        edits a *sequence*, and a task appended with no relation would silently be
        planned in parallel with everything else. The arrow is drawn and the relation
        is listed in the panel, so it is one Unlink away from being undone.
        """
        dialog = ActivityDialog(parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.activity is None:
            return
        task = dialog.activity
        previous = self.sequence[-1].uid if len(self.sequence) else None
        self.sequence.add(task)
        if previous is not None:
            try:
                self.sequence.link(previous, task.uid)
            except (KeyError, ValueError):  # a new task cannot close a cycle
                pass
        message = f'Added "{task.name}"'
        message += " at the end of the sequence." if previous is not None else "."
        self._reload_sequence(select=task.uid, message=message)

    def _duplicate_task(self) -> None:
        uid = self._selected_uid()
        if uid is None:
            self._update_state("Select a task to duplicate.")
            return
        copy = self.sequence.duplicate(uid)
        self._reload_sequence(select=copy.uid, message=f'Copied "{copy.name}".')

    def _remove_task(self) -> None:
        uid = self._selected_uid()
        if uid is None:
            self._update_state("Select a task to remove.")
            return
        index = self.sequence.index_of(uid)
        name = self.sequence.name_of(uid)
        self.sequence.remove(uid)
        following = (
            self.sequence[min(index, len(self.sequence) - 1)].uid if len(self.sequence) else None
        )
        self._reload_sequence(select=following, message=f'Removed "{name}".')

    def _nudge(self, delta: int) -> None:
        """Move the selected task one row up or down (the keyboard way of dragging)."""
        uid = self._selected_uid()
        if uid is None:
            self._update_state("Select a task to move.")
            return
        origin = self.sequence.index_of(uid)
        target = origin + delta
        if not 0 <= target < len(self.sequence):
            return
        self.sequence.move(origin, target)
        self._reload_sequence(select=uid)

    def _move_row(self, origin: int, target: int) -> None:
        """A bar was dragged onto another row: reorder the sequence and redraw."""
        if not (0 <= origin < len(self.sequence)) or not (0 <= target < len(self.sequence)):
            return
        uid = self.sequence[origin].uid
        landed = self.sequence.move(origin, target)
        self._reload_sequence(
            select=uid,
            message=f'"{self.sequence.name_of(uid)}" is now row {landed + 1}.',
        )

    def _link_dropped(self, source: str, target: str, position) -> None:
        """The end dot of ``source`` was dropped on ``target``: ask which relation."""
        try:
            source_name = self.sequence.name_of(source)
            target_name = self.sequence.name_of(target)
        except KeyError:
            return
        menu = QMenu(self)
        menu.addSection(f'"{source_name}" before "{target_name}"')
        for kind in LinkKind:
            action = menu.addAction(kind.label)
            action.setData(kind)
        chosen = menu.exec(position)
        if chosen is None:
            return
        kind = chosen.data()
        try:
            self.sequence.link(source, target, kind)
        except (KeyError, ValueError) as exc:
            self._show_message(str(exc))
            return
        self._reload_sequence(
            select=target,
            message=f'"{source_name}" now comes before "{target_name}" - {kind.label}.',
        )

    # -- what the Activities menu does --------------------------------------

    def open_sequence(self) -> None:
        """*Open Sequence*: read a JSON plan into all three views.

        The tab carries no *Open plan...* button any more: the file dialog is the
        same one, reached from the menu bar beside *Metocean data*. A plan that is
        read comes to the front of the window as well (``sequenceOpened``): the tab
        is what the user asked the file for.
        """
        self._open_plan()

    def save_sequence(self) -> None:
        """*Save Sequence*: write the sequence to a chosen JSON plan file."""
        self._save_plan()

    def _open_plan(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open task plan",
            str(self._folder) if self._folder else "",
            PLAN_FILTER,
        )
        if not path:
            return
        try:
            sequence = TaskSequence.load(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Cannot open plan", str(exc))
            return
        self.set_sequence(sequence, message=f"Opened {Path(path).name}.")
        self._remember_folder(path)
        # The plan is on all three views by now, so the loaded file is announced -
        # the window brings this tab forward with it, since a user who opens a
        # sequence from the menu asked to look at one.
        self.sequenceOpened.emit()

    def _save_plan(self) -> None:
        suggested = (
            str(self._folder / "task-plan.json") if self._folder else "task-plan.json"
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Save task plan", suggested, PLAN_FILTER
        )
        if not path:
            return
        try:
            written = self.sequence.save(path)
        except OSError as exc:
            QMessageBox.warning(self, "Cannot save plan", str(exc))
            return
        self._remember_folder(written)
        self._update_state(f"Saved {len(self.sequence)} task(s) to {written.name}.")

    def set_folder(self, folder) -> None:
        """Open the next plan dialog in ``folder`` (the window's remembered one)."""
        self._folder = Path(folder) if folder else None

    def _remember_folder(self, path) -> None:
        """Open the next dialog beside ``path`` and tell the window about it."""
        self._folder = Path(path).parent
        self.folderUsed.emit(self._folder)
