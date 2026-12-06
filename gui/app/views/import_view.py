"""Metocean import view: choose a CSV, bind its columns, load it, preview + validate."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QEvent, QModelIndex, QObject, QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
import numpy as np
import pandas as pd

from ..models.metocean import (
    BINDABLE_FIELDS,
    DEFAULT_LAYOUT,
    FIELD_LABELS,
    NOT_AVAILABLE,
    HOURLY,
    SMALL_GAP_HOURS,
    CsvLayout,
    MetoceanFormatError,
    MetoceanSeries,
    can_fill_gaps,
    can_resample_hourly,
    expected_interval,
    fill_gaps,
    find_gaps,
    gap_fill_refusal,
    interval_text,
    numeric_statistics,
    read_columns,
    remove_above_refusal,
    remove_negatives_refusal,
    read_csv_frame,
    read_head_lines,
    resample_hourly,
    save_series_csv,
    suggest_column_map,
)
from .csv_layout_dialog import CsvLayoutDialog
from .metocean_table_model import MetoceanTableModel
from .remove_above_dialog import RemoveAboveDialog

_STATUS_IDLE = "gray"
_STATUS_OK = "#1b5e20"
_STATUS_WARNING = "#ef6c00"
_STATUS_ERROR = "#b00020"


class ImportView(QWidget):
    seriesLoaded = Signal(object)  # emits a MetoceanSeries, or None on failure

    #: Emitted by the three menu wrappers only - once *Import Data* or *Headers &
    #: data rows* has a record on the tab, and once *Save Metocean data* wrote the
    #: table - so the window can bring tab 1 forward, since that is the only place
    #: the record is shown. A cancelled dialog, a refused file, a re-bound column, a
    #: filled gap, a resample or a restored project never announces it: none of
    #: those is the user asking the menu for a file.
    recordShown = Signal()

    #: Emitted with the folder a file dialog ended in - the one the file was read
    #: from or written to - so the window can remember it for the next run
    #: (``app.preferences``). A cancelled dialog never emits.
    folderUsed = Signal(object)  # emits a Path

    #: Label of the "this variable is not in the file" combo entry.
    NOT_AVAILABLE_LABEL = "Not available"
    #: Narrowest a preview column may become, whatever the pane width.
    _MIN_COLUMN_WIDTH = 70
    #: Widest a column is made when it is first sized to its content.
    _MAX_COLUMN_WIDTH = 320
    #: The resampling button offers the hourly grid while the record is coarser than
    #: one hour, and the measured record back once that grid is on screen.
    RESAMPLE_LABEL = "Resample to 1 h"
    ORIGINAL_LABEL = "Use original record"
    #: The gap button offers the inside of the gaps on the record's own grid, and the
    #: measured record back once that grid is on screen.
    FILL_LABEL = "Fill gaps"
    UNFILL_LABEL = "Undo gap filling"
    #: What the gap button does, for its tooltip; the reason it cannot act is put in
    #: front of it while the button is greyed out (see _update_series_actions).
    FILL_HINT = (
        "Show the record with its missing samples put back on its own interval: a "
        "hole of up to a day is interpolated from the samples either side, a wider "
        "one is taken from the record's other years at the same day of the year "
        "and hour. Press again for the measured record; the file on disk is not "
        "modified."
    )
    #: The cleaning button: a negative height, period or speed is not a
    #: measurement, so the whole row goes (in memory only, like a context-menu
    #: deletion).
    REMOVE_NEGATIVES_LABEL = "Remove Negatives"
    REMOVE_NEGATIVES_HINT = (
        "Delete every row that holds a negative value in any of the bound "
        "quantities (Hs, Tp, wind, current): a value below zero is not a "
        "measurement. The rows are dropped from the record on screen only - the "
        "file on disk is not modified, and the preview's right-click menu puts "
        "them back."
    )
    #: The sentinel button: a hindcast writes a value far above any measurement
    #: where it has none (a 99 m wave, a 999 m/s wind), and a study often only wants
    #: the sea states below a limit - so the quantity and the value are asked for.
    REMOVE_ABOVE_LABEL = "Remove above"
    REMOVE_ABOVE_HINT = (
        "Delete every row whose chosen quantity (Hs, Tp, wind speed or current "
        "speed) is at or above a value you type: a sentinel the hindcast wrote "
        "instead of a measurement, or a sea state outside your case. The rows are "
        "dropped from the record on screen only - the file on disk is not modified, "
        "and the preview's right-click menu puts them back."
    )
    #: The numbers the column panel prints under the name, in display order:
    #: (label key, caption). The key names the ``ColumnStatistics`` field read.
    _STAT_ROWS = (
        ("maximum", "Maximum"),
        ("minimum", "Minimum"),
        ("mean", "Average"),
        ("std", "Standard deviation"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.series: MetoceanSeries | None = None
        self.column_combos: dict[str, QComboBox] = {}
        self._prepared_path: str | None = None
        #: Folder the next file dialog opens in: the window hands over the one it
        #: remembers from the last run, and every dialog that ends in a file
        #: updates it (the table itself is written beside the file it came from).
        self._folder: Path | None = None
        # Parsed CSV kept in memory so rebinding a column does not re-read the file.
        self._frame: pd.DataFrame | None = None
        self._frame_path: str | None = None
        # (path, layout) the cached frame was parsed with: a file re-opened with a
        # different header / first data row must be read again.
        self._frame_key: tuple[str, CsvLayout] | None = None
        # Where the column names and the data start, as chosen for a given file.
        self._layout: CsvLayout | None = None
        self._layout_path: str | None = None
        # Rows the user deleted from the preview, as positions in the parsed frame.
        self._excluded_rows: set[int] = set()
        # Preview row -> position in the parsed frame, for turning a selection back
        # into deletions.
        self._row_positions: np.ndarray = np.arange(0, dtype=int)
        # User-adjusted column widths, keyed by header without the source suffix.
        self._column_widths: dict[str, int] = {}
        # Set while widths are applied programmatically, so the resize handler does
        # not treat our own changes as a user drag and re-balance them again.
        self._fitting_widths = False
        # The preview column whose statistics the side panel shows, or None before
        # there is a selection. Kept across a refresh so a re-bound column or a
        # deleted row updates the same column's numbers instead of clearing them.
        self._stats_column: int | None = None
        # True while the preview shows the series on an interpolated 1 h grid
        # (roadmap §4). A switch on the tab rather than a copy of the series, so a
        # re-bound column or a deleted row goes through the grid as well.
        self._hourly = False
        # True while the preview shows the record with its gaps interpolated
        # (roadmap §3), for the same reason: the filled samples are rebuilt from the
        # frame on every refresh instead of being kept as a second copy.
        self._fill_gaps = False
        # What the record went through besides being read, when it came from a
        # project file rather than from the CSV on screen (roadmap §5): the frame
        # carries the result, the notes carry the history.
        self._data_notes: list[str] = []
        # Which proposal the strip is showing ("gaps" / "grid"), so *Not now* can
        # answer the right one.
        self._proposal_kind = ""
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        row = QHBoxLayout()
        row.addWidget(QLabel("Metocean file:"))
        # Read-only: the file is chosen from the *Metocean data* menu, so the box
        # only ever names the record on screen - a typed path would look loaded
        # without being read.
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText(
            "No file imported yet - use Metocean data > Import Data"
        )
        self.path_edit.setToolTip(
            "The metocean file the record on screen was read from. Use "
            "*Metocean data > Import Data* to choose another one."
        )
        row.addWidget(self.path_edit, 1)
        layout.addLayout(row)

        # Everything that edits the record itself sits in one titled frame beside the
        # column mapping: the two switches (*Fill gaps*, *Resample to 1 h*) change
        # what the preview shows, *Remove Negatives* deletes the rows a hindcast
        # sometimes carries with a value below zero, and *Remove above* the rows at
        # or above a quantity and a value the user picks. All of them are rebuilt in
        # the one refresh path, so none of them can leave a stale copy of the record
        # behind. The buttons are stacked top down in the order a record is prepared
        # in, which also keeps the frame narrow enough to stand beside the mapping
        # form.
        self.edit_group = QGroupBox("Edit")
        edit_column = QVBoxLayout(self.edit_group)
        edit_column.setContentsMargins(8, 6, 8, 6)
        self.fill_button = QPushButton(self.FILL_LABEL)
        self.fill_button.setToolTip(self.FILL_HINT)
        self.fill_button.setEnabled(False)  # nothing to fill before a load
        self.fill_button.clicked.connect(self._on_fill_clicked)
        edit_column.addWidget(self.fill_button)
        self.resample_button = QPushButton(self.RESAMPLE_LABEL)
        self.resample_button.setToolTip(
            "Show the record on a 1 h grid, interpolated by cubic spline, so the "
            "model's timestep is the hour: an operation of a few hours then counts "
            "whole steps. Press again to go back to the measured samples."
        )
        self.resample_button.setEnabled(False)  # nothing to resample before a load
        self.resample_button.clicked.connect(self._on_resample_clicked)
        edit_column.addWidget(self.resample_button)
        self.remove_negatives_button = QPushButton(self.REMOVE_NEGATIVES_LABEL)
        self.remove_negatives_button.setToolTip(self.REMOVE_NEGATIVES_HINT)
        self.remove_negatives_button.setEnabled(False)  # nothing to clean before a load
        self.remove_negatives_button.clicked.connect(self._on_remove_negatives_clicked)
        edit_column.addWidget(self.remove_negatives_button)
        # Beside the negative rule sits the one the user sets: the same deletion,
        # against a quantity and a value a dialog asks for (a sentinel such as a
        # 99 m wave, or everything above the sea state of interest).
        self.remove_above_button = QPushButton(self.REMOVE_ABOVE_LABEL)
        self.remove_above_button.setToolTip(self.REMOVE_ABOVE_HINT)
        self.remove_above_button.setEnabled(False)  # nothing to cut before a load
        self.remove_above_button.clicked.connect(self._on_remove_above_clicked)
        edit_column.addWidget(self.remove_above_button)
        # The buttons take the height they ask for and the rest of the column is
        # left empty: the frame is as tall as the mapping form it stands beside.
        edit_column.addStretch(1)

        # Proposal strip: a record coarser than the model's 1 h timestep is offered
        # the hourly grid where the load's result appears, with a way to decline.
        self.proposal = QWidget()
        self.proposal.setObjectName("proposal")
        self.proposal.setStyleSheet(
            "QWidget#proposal { background: #fff4e5; border: 1px solid #f0b060; "
            "border-radius: 4px; }"
        )
        proposal_row = QHBoxLayout(self.proposal)
        proposal_row.setContentsMargins(8, 6, 8, 6)
        self.proposal_label = QLabel()
        self.proposal_label.setWordWrap(True)
        self.proposal_label.setStyleSheet("color: #7a3d00;")
        proposal_row.addWidget(self.proposal_label, 1)
        self.dismiss_button = QPushButton("Not now")
        self.dismiss_button.setToolTip(
            "Keep the record as it is: the proposal is not applied to it."
        )
        self.dismiss_button.clicked.connect(self._dismiss_proposal)
        proposal_row.addWidget(self.dismiss_button)
        self.proposal.setVisible(False)
        layout.addWidget(self.proposal)

        # A short title: a QGroupBox cannot wrap its caption, and the sentence that
        # used to be in it would push the whole window wider now that the *Edit* frame
        # stands beside it - the hint it carried is in the frame's tooltip and in each
        # combo's own.
        self.mapping_group = QGroupBox("Column mapping - one file column per quantity")
        self.mapping_group.setToolTip(
            "Bind each quantity to the file column that holds it, and pick "
            "'Not available' for a quantity the file does not have: its operational "
            "limit is then not applied."
        )
        form = QFormLayout(self.mapping_group)
        for field_name in BINDABLE_FIELDS:
            combo = QComboBox()
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            if field_name == "timestamp":
                combo.setToolTip("Required: the time axis of the series.")
            else:
                combo.setToolTip(
                    "Choose the matching column, or 'Not available' to ignore this "
                    "quantity (its operational limit is then not applied)."
                )
            # Rebinding takes effect immediately once a file has been loaded.
            combo.currentTextChanged.connect(self._on_mapping_changed)
            form.addRow(FIELD_LABELS[field_name], combo)
            self.column_combos[field_name] = combo

        # The mapping and the edits are one row: the form keeps the width (five rows
        # against three buttons), and the *Edit* frame stands at its right, so what a
        # column is bound to and what is then done to the record read side by side.
        input_row = QHBoxLayout()
        input_row.addWidget(self.mapping_group, 1)
        input_row.addWidget(self.edit_group)
        layout.addLayout(input_row)

        splitter = QSplitter()
        self.preview = QTableView()
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.setAlternatingRowColors(True)
        # One line per sample: a timestamp that does not fit is elided, not wrapped.
        self.preview.setWordWrap(False)
        self.preview.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.preview.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        header = self.preview.horizontalHeader()
        # Interactive sections: dragging a boundary resizes that column; the change
        # is shared with the other columns (see _on_section_resized) so the table
        # always spans exactly the visible width, whether it is dragged or resized.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(self._MIN_COLUMN_WIDTH)
        header.sectionResized.connect(self._on_section_resized)
        # Re-fit the columns when the pane (splitter, window) changes size.
        self.preview.viewport().installEventFilter(self)
        self.preview.setToolTip(
            "Ctrl/Shift-click to select several rows, then right-click a cell or a row "
            "number to delete them from the analysis (the CSV file is not modified)."
        )
        self.preview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview.customContextMenuRequested.connect(self._on_preview_menu)
        # The row numbers are a separate widget and consume their context-menu
        # events before customContextMenuRequested can be emitted, so a right-click
        # there is handled in the event filter instead (see eventFilter).
        row_header = self.preview.verticalHeader()
        row_header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        row_header.customContextMenuRequested.connect(self._on_row_menu)
        row_header.installEventFilter(self)
        self.preview_model = MetoceanTableModel()
        self.preview.setModel(self.preview_model)
        # A left-click on a cell or on a column heading summarises that column in
        # the panel beside the table. Row selection is untouched: a click still
        # picks the row(s) to delete, and the panel just reads the column clicked.
        self.preview.clicked.connect(self._on_preview_cell_clicked)
        header.sectionClicked.connect(self._on_column_selected)
        splitter.addWidget(self.preview)
        # The issue list: what the validation found, beside the preview it is about.
        # Acting on it - filling the gaps, resampling, cleaning - is what the *Edit*
        # frame beside the column mapping is for.
        issue_panel = QWidget()
        issue_panel.setMaximumWidth(380)
        issue_layout = QVBoxLayout(issue_panel)
        issue_layout.setContentsMargins(0, 0, 0, 0)
        # What the selected column holds, above the validation findings: they are
        # both about the record on screen, and both read best beside the preview.
        self.stats_group = self._build_statistics_group()
        issue_layout.addWidget(self.stats_group)
        self.summary = QTextEdit()
        self.summary.setReadOnly(True)
        issue_layout.addWidget(self.summary, 1)
        splitter.addWidget(issue_panel)
        splitter.setStretchFactor(0, 1)
        layout.addWidget(splitter, 1)

        self.status_label = QLabel("No data loaded.")
        self.status_label.setStyleSheet(f"color: {_STATUS_IDLE};")
        layout.addWidget(self.status_label)

    def _build_statistics_group(self) -> QGroupBox:
        """The panel that summarises the selected column, hidden until one is clicked.

        Every number is read from the series arrays by ``_show_column_statistics``
        when the column is picked, so it cannot drift from the table: there is no
        second copy of the record to keep in step.
        """
        group = QGroupBox("Column statistics")
        group.setToolTip(
            "Click a cell or a column heading to read that column's name and unit, "
            "maximum, minimum, average and standard deviation over the record on "
            "screen."
        )
        form = QFormLayout(group)
        self.stats_name_label = QLabel()
        name_font = self.stats_name_label.font()
        name_font.setBold(True)
        self.stats_name_label.setFont(name_font)
        self.stats_name_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        form.addRow("Column", self.stats_name_label)
        self.stats_value_labels: dict[str, QLabel] = {}
        for key, caption in self._STAT_ROWS:
            label = QLabel()
            label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(caption, label)
            self.stats_value_labels[key] = label
        group.setVisible(False)
        return group

    # -- what the Metocean data menu does -----------------------------------
    def import_data(self) -> None:
        """*Import Data*: ask for a CSV, place its header, then load it.

        The tab carries no *Browse...* button any more: the file dialog and the
        layout question are the same ones, reached from the menu bar (roadmap §5
        keeps the tab for what was read, the menu for what is done with the file).
        A record that came out of it is announced on ``recordShown``, because tab 1
        is the only place it is shown; a cancelled dialog loads nothing and says
        nothing, so the page the user was on stays put.
        """
        if self._browse():
            self.recordShown.emit()

    def choose_layout(self) -> None:
        """*Headers & data rows*: re-place the header of the chosen file, reload it.

        A layout that reloads the record is announced like an import
        (``recordShown``); a cancelled head window leaves the tab and its page alone.
        """
        if self._on_choose_layout():
            self.recordShown.emit()

    def save_table(self) -> Path | None:
        """*Save Metocean data*: write the edited table to a chosen CSV.

        What was written is the table on tab 1, so a file that reached the disk is
        announced like a record that was read (``recordShown``). Returns the file
        written, or ``None`` when the user cancelled or nothing is loaded.
        """
        written = self._save_table()
        if written is not None:
            self.recordShown.emit()
        return written

    def set_folder(self, folder) -> None:
        """Open the next file dialog in ``folder``.

        The window calls this once at start-up with the folder it remembers from
        the last run, so *Import Data* and *Save Metocean data* both come back to
        where the previous file came from (``None`` or ``""`` means Qt's choice).
        """
        self._folder = Path(folder) if folder else None

    def _remember_folder(self, path) -> None:
        """Open the next dialog beside ``path`` and tell the window about it."""
        self._folder = Path(path).parent
        self.folderUsed.emit(self._folder)

    def _browse(self) -> bool:
        """Ask for a CSV and load it; ``True`` when a record reached the tab."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open metocean data",
            str(self._folder) if self._folder else "",
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return False
        self.path_edit.setText(path)
        self._prepared_path = None
        self._forget_resampling()  # a file opened afresh starts as measured
        # Opening a file always shows its first lines: hindcast exports start with a
        # preamble, so the header and the first data row have to be placed by hand.
        if not self._choose_layout():
            return False
        if not self._prepare_mapping():
            return False
        if not self._load():
            return False
        self._remember_folder(path)
        return True

    def _on_choose_layout(self) -> bool:
        """*Headers & data rows*: re-choose the layout of the file, reload it.

        Returns ``True`` when a record was loaded, so the menu wrapper can announce
        it: a cancelled head window reloads nothing and keeps the record on screen.
        """
        if not self.path_edit.text().strip():
            QMessageBox.warning(self, "No file", "Choose a metocean CSV file first.")
            return False
        if not self._choose_layout():
            return False
        return self._load()

    def _choose_layout(self) -> bool:
        """Show the first lines of the selected file and remember its layout.

        Returns ``False`` when the file cannot be read or the user cancels; nothing
        is loaded then. The choice is kept for that path, so re-binding a column
        does not ask again; *Headers & data rows* is the way to change it.
        """
        text = self.path_edit.text().strip()
        if not text:
            return False
        try:
            lines = read_head_lines(text)
        except MetoceanFormatError as exc:
            QMessageBox.critical(self, "Invalid metocean file", str(exc))
            return False
        previous = self._layout if self._layout_path == text else None
        dialog = CsvLayoutDialog(text, lines, previous, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        choice = dialog.layout_choice() if accepted else None
        dialog.deleteLater()
        if choice is None:
            message = (
                "Layout unchanged."
                if self.series is not None
                else "Nothing loaded: the header and the first data row were "
                "not chosen."
            )
            self._show_status(message, _STATUS_IDLE)
            return False
        self._layout = choice
        self._layout_path = text
        self._prepared_path = None  # the column list may have changed
        self._forget_resampling()  # re-read the file as measured
        return True

    def _layout_for(self, text: str) -> CsvLayout:
        """Layout chosen for ``text``, or the default one (names on line 1)."""
        if self._layout is not None and self._layout_path == text:
            return self._layout
        return DEFAULT_LAYOUT

    def _prepare_mapping(self) -> bool:
        """Read the CSV headers and (re)populate the column-binding combos.

        Existing columns are matched with the alias table; quantities that are not
        detected default to "Not available". Returns False when the file cannot be
        read (an error dialog is shown).
        """
        text = self.path_edit.text().strip()
        try:
            columns = read_columns(text, self._layout_for(text))
        except MetoceanFormatError as exc:
            QMessageBox.critical(self, "Invalid metocean file", str(exc))
            return False

        suggestions = suggest_column_map(columns)
        for field_name, combo in self.column_combos.items():
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(columns)
            if field_name != "timestamp":
                combo.addItem(self.NOT_AVAILABLE_LABEL)

            suggested = suggestions.get(field_name)
            if suggested is not None:
                combo.setCurrentText(suggested)
            elif field_name != "timestamp":
                combo.setCurrentText(self.NOT_AVAILABLE_LABEL)
            else:
                combo.setCurrentIndex(-1)
            combo.blockSignals(False)

        self._prepared_path = text
        return True

    def _selected_column_map(self) -> dict[str, str]:
        """Build a ``column_map`` from the current combo selections."""
        mapping: dict[str, str] = {}
        for field_name, combo in self.column_combos.items():
            text = combo.currentText().strip()
            if not text:
                continue
            if field_name != "timestamp" and text == self.NOT_AVAILABLE_LABEL:
                mapping[field_name] = NOT_AVAILABLE
            else:
                mapping[field_name] = text
        return mapping

    # -- a project's record (roadmap §5) ------------------------------------

    def data_notes(self) -> list[str]:
        """What the record on screen went through besides being read.

        The project file keeps these beside the frame so a reopened session can
        still say the rows were deleted or the record was interpolated: the series
        itself only holds the samples that came out of it.
        """
        notes = list(self._data_notes)
        deleted = len(self._excluded_rows)
        if deleted:
            notes.append(f"{deleted} row(s) deleted from the preview")
        if self._fill_gaps:
            notes.append("gaps interpolated from the neighbouring samples")
        if self._hourly:
            notes.append("interpolated to the 1 h grid")
        return notes

    def set_series(
        self, series: MetoceanSeries | None, notes: list[str] | None = None
    ) -> None:
        """Show the record a project file carries, as if it had just been imported.

        The project's frame is what was on screen when it was saved - deleted rows
        gone, gaps filled, the 1 h grid already applied - so it is shown as it
        stands and the two switches start off, with ``notes`` saying what the
        record went through (roadmap §5). Its column map and issues came with it,
        so the summary reads as it did.

        Nothing is read from disk: the path box only names where the record came
        from, and *Metocean data > Import Data* is what goes back to a file.
        """
        self._forget_resampling()  # the frame already is the record on screen
        self._frame = None
        self._frame_key = None
        self._frame_path = None
        self._prepared_path = None
        self._excluded_rows.clear()
        self._row_positions = np.arange(0, dtype=int)
        self._data_notes = [note for note in (notes or []) if note]
        self.series = series
        source = series.source_path if series is not None else None
        self.path_edit.setText(str(source) if source else "")
        if series is None:
            self.preview_model.set_series(None)
            self.summary.clear()
            self._clear_statistics()
            self._update_series_actions()
            self._show_status(
                "Project loaded: it holds no metocean record.", _STATUS_IDLE
            )
            self.seriesLoaded.emit(None)
            return
        self._populate_preview(series)
        self.summary.setPlainText(series.summary())
        self._update_series_actions()
        filled = f" ({'; '.join(self._data_notes)})" if self._data_notes else ""
        self._show_status(
            f"Project record: {len(series)} samples "
            f"(step {interval_text(series.sampling_interval)}){filled}.",
            _STATUS_OK,
        )
        self.seriesLoaded.emit(series)

    def _load(self) -> bool:
        """Load the selected file with the chosen mapping and refresh the view.

        Returns ``True`` when a record was built - the menu wrappers announce it to
        the window only then (see ``recordShown``) - and ``False`` when there was no
        file to read or the chosen mapping could not build a series.
        """
        text = self.path_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "No file", "Choose a metocean CSV file first.")
            return False
        if text != self._prepared_path and not self._prepare_mapping():
            return False
        self._apply_mapping(show_dialog=True)
        return self.series is not None

    def _on_mapping_changed(self, *_args) -> None:
        """Re-apply the mapping as soon as a combo is changed after a load."""
        if self._frame is None:
            return  # nothing loaded yet; wait for an import
        if self.path_edit.text().strip() != self._frame_path:
            return  # a different file was typed but not loaded yet
        self._apply_mapping()

    def _apply_mapping(self, show_dialog: bool = False) -> None:
        """Build the series from the cached frame, then refresh preview + summary."""
        text = self.path_edit.text().strip()
        layout = self._layout_for(text)
        # A record built again from the file's own columns is not the one a project
        # file described: what that one went through goes with it.
        self._data_notes = []
        # A file that has to be parsed again is being *opened*: its deletions and
        # its fill / grid switches start from scratch. A re-bound column or a
        # deleted row re-reads the frame the tab already holds.
        opened = self._frame is None or self._frame_key != (text, layout)
        try:
            if opened:
                if self._frame_path != text:
                    self._forget_resampling()  # a different file starts as measured
                self._frame = read_csv_frame(text, layout)
                self._frame_key = (text, layout)
                self._frame_path = text
                # Row positions belong to the previous file: drop stale deletions.
                self._excluded_rows.clear()
            frame, self._row_positions = self._frame_without_deleted_rows()
            series = MetoceanSeries.from_frame(
                frame, self._selected_column_map(), source_path=text or None
            )
        except MetoceanFormatError as exc:
            self.series = None
            self.preview_model.set_series(None)
            self.summary.clear()
            self._clear_statistics()
            self._forget_resampling()
            self._update_series_actions()
            self._show_status(f"Cannot load the data: {exc}", _STATUS_ERROR)
            self.seriesLoaded.emit(None)
            if show_dialog:
                QMessageBox.critical(self, "Invalid metocean file", str(exc))
            return

        series, gap_report = self._with_gap_fill(series)
        series, resample_error = self._with_resample(series)
        self.series = series
        self._populate_preview(series)
        self.summary.setPlainText(series.summary())
        self._update_series_actions(propose=show_dialog)

        deleted = len(self._excluded_rows)
        note = f" ({deleted} row(s) deleted)" if deleted else ""
        grid = " - interpolated to a 1 h grid" if self._hourly else ""
        filled = f" {gap_report}" if gap_report else ""
        if resample_error:
            self._show_status(
                f"Showing the record as measured{note}: {resample_error}",
                _STATUS_WARNING,
            )
        elif series.has_errors:
            self._show_status(
                f"Loaded with ERRORS{note} - fix the data before running.{filled}",
                _STATUS_ERROR,
            )
        elif series.has_warnings:
            self._show_status(
                f"Loaded {len(series)} samples{note} with warnings "
                f"(step {interval_text(series.sampling_interval)}){grid}.{filled}",
                _STATUS_WARNING,
            )
        else:
            self._show_status(
                f"Loaded {len(series)} samples{note} "
                f"(step {interval_text(series.sampling_interval)}){grid}.{filled}",
                _STATUS_OK,
            )
        self.seriesLoaded.emit(series)

    # -- resampling to the model's 1 h grid ----------------------------------
    def _forget_resampling(self) -> None:
        """Back to the measured record: a new file or layout starts as measured."""
        self._hourly = False
        self._fill_gaps = False

    def _with_gap_fill(
        self, series: MetoceanSeries
    ) -> tuple[MetoceanSeries, str]:
        """``series`` with its gaps filled while the tab shows them filled.

        Like the hourly grid this is a switch on the tab, not a copy: the filled
        samples are rebuilt from the frame on every refresh, so a re-bound column or
        a deleted row goes through the fill as well. The fill needs no limit - the
        method is decided by the width of each hole - so a record either comes back
        clean or keeps its measured samples with the reason for the status line.
        """
        if not self._fill_gaps:
            return series, ""
        try:
            filled, report = fill_gaps(series)
        except MetoceanFormatError as exc:
            self._fill_gaps = False
            return series, str(exc)
        if filled is series:
            self._fill_gaps = False  # nothing to fill after all
            return series, ""
        return filled, report

    def _with_resample(self, series: MetoceanSeries) -> tuple[MetoceanSeries, str]:
        """``series`` on the hourly grid while the tab shows one, plus a reason.

        The grid is rebuilt from the frame on every refresh - a re-bound column or a
        deleted row has to go through it too - so ``_hourly`` is a switch on the tab
        rather than a one-off copy of the series. A record that no longer allows it
        (deleting one sample leaves a gap, which is an error) keeps its measured
        samples, and the reason comes back for the status line.
        """
        if not self._hourly:
            return series, ""
        try:
            hourly = resample_hourly(series)
        except MetoceanFormatError as exc:
            self._hourly = False
            return series, str(exc)
        if hourly is series:
            self._hourly = False  # already hourly or finer: nothing to interpolate
            return series, ""
        return hourly, ""

    def _update_series_actions(self, propose: bool = False) -> None:
        """Button states for the series on screen; offer what it needs on a load.

        Both switches act on what the preview shows: *Fill gaps* offers the
        interpolated record while the record has gaps and the measured one back
        afterwards, *Resample to 1 h* offers the model's timestep while the record is
        coarser than an hour. The proposal strip appears on an explicit load only -
        binding a column again or deleting a row is not the moment to propose
        anything - and the gaps come first, because a record with an error cannot be
        resampled at all: filling them is what makes the hourly grid possible.
        """
        series = self.series
        self.fill_button.setText(
            self.UNFILL_LABEL if self._fill_gaps else self.FILL_LABEL
        )
        # A greyed button explains itself in its tooltip: the record's own reason
        # (a time axis that cannot carry a grid, or nothing missing) instead of the
        # generic blurb, which would read as if there were nothing to do.
        refusal = "" if self._fill_gaps else gap_fill_refusal(series)
        self.fill_button.setToolTip(
            self.FILL_HINT if not refusal else f"{refusal}\n\n{self.FILL_HINT}"
        )
        if self._fill_gaps:
            self.fill_button.setEnabled(series is not None)
        else:
            self.fill_button.setEnabled(can_fill_gaps(series))
        if self._hourly:
            self.resample_button.setText(self.ORIGINAL_LABEL)
            self.resample_button.setEnabled(series is not None)
        else:
            self.resample_button.setText(self.RESAMPLE_LABEL)
            self.resample_button.setEnabled(can_resample_hourly(series))
        # *Remove Negatives* deletes measured rows, so it goes with the same rule as
        # a context-menu deletion: while the tab shows a filled or an hourly record
        # there is no row of the file to drop, and the button is greyed with that
        # reason ahead of what it does. A record with nothing below zero has nothing
        # to clean either, so the refusal says so and the button waits.
        reason = self._interpolated_view_reason() or remove_negatives_refusal(series)
        self.remove_negatives_button.setEnabled(not reason)
        self.remove_negatives_button.setToolTip(
            self.REMOVE_NEGATIVES_HINT
            if not reason
            else f"{reason}\n\n{self.REMOVE_NEGATIVES_HINT}"
        )
        # *Remove above* deletes measured rows the same way, so it goes with the same
        # rule: no deletion while a filled or an hourly record is on screen, and
        # nothing to cut when the record carries no quantity a value can be compared
        # with. Which quantity and which value is the user's decision, so it is asked
        # for in a dialog after the press.
        above_reason = self._interpolated_view_reason() or remove_above_refusal(series)
        self.remove_above_button.setEnabled(not above_reason)
        self.remove_above_button.setToolTip(
            self.REMOVE_ABOVE_HINT
            if not above_reason
            else f"{above_reason}\n\n{self.REMOVE_ABOVE_HINT}"
        )

        self.proposal.setVisible(False)
        self._proposal_kind = ""
        if not propose or series is None:
            return
        if not self._fill_gaps and can_fill_gaps(series):
            self._proposal_kind = "gaps"
            self.proposal_label.setText(self._gap_proposal_text(series))
            self.proposal.setVisible(True)
            return
        if self._hourly:
            return
        average = series.average_interval
        if average is None or average <= HOURLY or not can_resample_hourly(series):
            return
        self._proposal_kind = "grid"
        self.proposal_label.setText(self._resample_proposal_text(series))
        self.proposal.setVisible(True)

    def _gap_proposal_text(self, series: MetoceanSeries) -> str:
        """What the strip says about a record with missing samples.

        The record's own interval comes first - it is the grid the fill lands on,
        and the promise the strip makes with "keeps that interval exactly" - then
        what each class of hole is filled with: the small ones interpolated from
        their neighbours, the wide ones taken from the record's other years at the
        same day of the year. One press does both, so there is no limit to raise.
        """
        gaps = find_gaps(series)
        small = [gap for gap in gaps if not gap.is_wide]
        wide = [gap for gap in gaps if gap.is_wide]
        # The record's own step is the grid the fill lands on; can_fill_gaps has
        # already established that there is one to read (``unknown`` otherwise).
        step = interval_text(expected_interval(series))
        head = (
            f"The record is {step} apart and has {len(gaps)} gap(s) - about "
            f"{sum(gap.missing for gap in gaps)} missing sample(s), the longest "
            f"{interval_text(max(gap.duration for gap in gaps))} - so the analysis "
            "is refused while they are an error. "
        )
        methods = []
        if small:
            methods.append(
                f"the {len(small)} gap(s) of up to {SMALL_GAP_HOURS} h "
                f"({sum(gap.missing for gap in small)} sample(s)) are interpolated "
                "by cubic spline"
            )
        if wide:
            methods.append(
                f"the {len(wide)} wider one(s) ({sum(gap.missing for gap in wide)} "
                "sample(s)) are taken from the record's other years at the same day "
                "of the year and the same hour"
            )
        return (
            head
            + "Filling them keeps that interval exactly: "
            + " and ".join(methods)
            + ". The added samples are not measured, and the file on disk is not "
            "changed."
        )

    def _resample_proposal_text(self, series: MetoceanSeries) -> str:
        """What the strip says about a record coarser than the model's timestep."""
        average = series.average_interval
        hours = average.total_seconds() / 3600.0
        # A 4 h operation is the unit of the case study: at a 6 h step it needs one
        # sample of 6 h, which is the error resampling to the hour removes.
        steps = math.ceil(4.0 / hours)
        plural = "" if steps == 1 else "s"
        return (
            f"The samples are {interval_text(average)} apart on average, so a 4 h "
            f"operation would count as {steps} step{plural} of "
            f"{interval_text(series.sampling_interval)} ({steps * hours:g} h of work). "
            "Resample the record to a 1 h grid by cubic spline? The added samples are "
            "interpolated, not measured, and the file on disk is not changed."
        )

    def _on_resample_clicked(self) -> None:
        """*Resample to 1 h* / *Use original record*: switch the grid on screen."""
        if self.series is None:
            self._show_status(
                "Load a metocean file before resampling it.", _STATUS_ERROR
            )
            return
        if self._hourly:
            self._hourly = False
            self._apply_mapping()
            return
        if not can_resample_hourly(self.series):
            self._show_status(
                "This record cannot be put on a 1 h grid: it is already hourly or "
                "finer, or it has validation errors to fix first.",
                _STATUS_ERROR,
            )
            return
        self._hourly = True
        self._apply_mapping()

    def _on_fill_clicked(self) -> None:
        """*Fill gaps* / *Undo gap filling*: switch the record on screen."""
        if self.series is None:
            self._show_status(
                "Load a metocean file before filling its gaps.", _STATUS_ERROR
            )
            return
        if self._fill_gaps:
            self._fill_gaps = False
            self._apply_mapping()
            return
        if not can_fill_gaps(self.series):
            # The record's own reason, never a guess: an outage-free record and a
            # record whose axis cannot carry a grid are both "no fill", and the
            # second one has gaps the message must not deny.
            self._show_status(gap_fill_refusal(self.series), _STATUS_ERROR)
            return
        # One press fills what the record has: small holes from their neighbours,
        # wide ones from the record's other years. Nothing is left above a limit, so
        # there is nothing to ask about.
        self._fill_gaps = True
        self._apply_mapping()
        # A filled record that is still coarser than an hour is offered the hourly
        # grid in turn: filling the gaps is what made it resampleable at all.
        self._update_series_actions(propose=True)

    def _dismiss_proposal(self) -> None:
        """*Not now*: hide the proposal and keep the record as it is."""
        kind = self._proposal_kind
        self.proposal.setVisible(False)
        self._proposal_kind = ""
        if kind == "gaps":
            self._show_status(
                "The gaps are kept: the record stays an error until they are "
                "filled with *Fill gaps*.",
                _STATUS_WARNING,
            )
            return
        self._show_status(
            "The record is kept as measured: the model runs at its own interval.",
            _STATUS_OK,
        )

    def _frame_without_deleted_rows(self) -> tuple[pd.DataFrame, np.ndarray]:
        """Cached frame minus the rows the user deleted, plus the positions kept.

        ``_row_positions[i]`` is the position in the CSV of preview row ``i``, which
        is what turns a table selection into deletions.
        """
        frame = self._frame if self._frame is not None else pd.DataFrame()
        total = len(frame)
        if not self._excluded_rows:
            return frame, np.arange(total, dtype=int)
        mask = np.ones(total, dtype=bool)
        mask[[row for row in self._excluded_rows if 0 <= row < total]] = False
        return frame.loc[mask], np.flatnonzero(mask)

    # -- saving the edited table --------------------------------------------
    def _default_save_path(self) -> Path | None:
        """``<imported file>_rd.csv`` next to the imported file.

        Pre-filled in the save dialog so the edited table lands beside the hindcast
        it came from, under a name marking what it is: a reduced (``rd``) copy, or
        the record as it is on screen when that has invented samples - ``_h`` for the
        hourly grid of roadmap §4 and ``_filled`` for the gap filling of §3, both in
        one name (``_filled_h``) when both are on. That name is the only place a CSV
        can carry the note, since a comment line would make the file unreadable to
        the importer. ``None`` when no file has been chosen. The loaded file wins
        over whatever is typed in the path box, so the name always matches the data
        on screen.
        """
        text = (self._frame_path or self.path_edit.text()).strip()
        if not text:
            return None
        source = Path(text)
        marks = []
        if self._fill_gaps:
            marks.append("filled")
        if self._hourly:
            marks.append("h")
        suffix = "_".join(marks) if marks else "rd"
        return source.with_name(f"{source.stem}_{suffix}.csv")

    def _save_table(self) -> Path | None:
        """Ask for a file name and write the edited series there.

        The written file holds the columns the analysis uses, renamed to
        ``timestamp`` / ``Hs`` / ``Tp`` / ``Windspeed`` / ``Current`` (only those
        that are available) and excludes the rows deleted from the preview. The
        imported CSV is never modified. Returns the file written, or ``None`` when
        the user cancelled or nothing is loaded.
        """
        series = self.series
        if series is None:
            self._show_status("Load a metocean file before saving it.", _STATUS_ERROR)
            return None
        suggested = self._default_save_path()
        start = (
            str(suggested)
            if suggested
            else (str(self._folder) if self._folder else "")
        )
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Save the edited metocean table",
            start,
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return None  # cancelled
        target = Path(path)
        try:
            save_series_csv(series, target)
        except MetoceanFormatError as exc:
            self._show_status("The table could not be saved.", _STATUS_ERROR)
            QMessageBox.critical(self, "Cannot save the table", str(exc))
            return None
        self._show_status(
            f"Saved {len(series)} row(s) to {target.name}.", _STATUS_OK
        )
        self._remember_folder(target)
        return target

    def _show_status(self, message: str, color: str) -> None:
        self.status_label.setText(message)
        self.status_label.setStyleSheet(f"color: {color};")

    def _populate_preview(self, series: MetoceanSeries) -> None:
        """Show every sample of ``series``; the model formats cells on demand."""
        # Guarded: resetting the model re-lays the sections, which must not be taken
        # for a user drag.
        self._fitting_widths = True
        try:
            self.preview_model.set_series(series)
        finally:
            self._fitting_widths = False
        self._apply_column_widths()
        # The panel reads the series, not the table, so a re-bound column or a
        # deleted row has to be read again for the column that is on show.
        self._refresh_statistics()

    # -- column statistics --------------------------------------------------
    def _on_preview_cell_clicked(self, index: QModelIndex) -> None:
        """A clicked cell picks the column whose statistics are shown."""
        if index.isValid():
            self._on_column_selected(index.column())

    def _on_column_selected(self, column: int) -> None:
        """Remember ``column``, so a refresh keeps showing it, then fill the panel."""
        self._stats_column = column
        self._refresh_statistics()

    def _refresh_statistics(self) -> None:
        """Re-read the remembered column, or hide the panel when there is none."""
        column = self._stats_column
        if (
            column is None
            or self.series is None
            or not 0 <= column < self.preview_model.columnCount()
        ):
            self._stats_column = None
            self._show_column_statistics(None)
            return
        self._show_column_statistics(column)

    def _show_column_statistics(self, column: int | None) -> None:
        """Fill the panel with ``column``'s name, unit and four numbers.

        The time axis only names itself: a date is not a measured quantity, so its
        four numbers read ``-`` rather than a range of clock ticks. An empty or
        all-NaN column does the same, for the same reason - there is no value to
        summarise.
        """
        self.stats_name_label.clear()
        for label in self.stats_value_labels.values():
            label.clear()
        self.stats_name_label.setToolTip("")
        if (
            column is None
            or self.series is None
            or not 0 <= column < self.preview_model.columnCount()
        ):
            self.stats_group.setVisible(False)
            return
        self.stats_name_label.setText(self.preview_model.base_headers[column])
        self.stats_name_label.setToolTip(
            self.preview_model.headerData(column, Qt.Orientation.Horizontal) or ""
        )
        statistics = numeric_statistics(self._column_values(column))
        for key, _caption in self._STAT_ROWS:
            value = getattr(statistics, key) if column > 0 else None
            self.stats_value_labels[key].setText(
                "-" if value is None else f"{value:.2f}"
            )
        self.stats_group.setVisible(True)

    def _column_values(self, column: int):
        """Samples of a preview column; ``None`` for the time axis or no record."""
        if self.series is None or column == 0:
            return None
        fields = self.preview_model.field_names
        if not 0 <= column - 1 < len(fields):
            return None
        return getattr(self.series, fields[column - 1], None)

    def _clear_statistics(self) -> None:
        """Forget the selected column and hide the panel (no record on show)."""
        self._stats_column = None
        self._show_column_statistics(None)

    # -- column widths ------------------------------------------------------
    def _apply_column_widths(self) -> None:
        """Size each column to its content (first time) or reuse the kept width.

        The widths are then fitted to the visible width, so the table spans the whole
        pane whatever the distribution of the columns.
        """
        count = self.preview_model.columnCount()
        if count == 0:
            return
        header = self.preview.horizontalHeader()
        titles = self.preview_model.base_headers
        widths: list[int] = []
        self._fitting_widths = True
        try:
            for column in range(count):
                width = self._column_widths.get(titles[column])
                if width is None:
                    self.preview.resizeColumnToContents(column)
                    width = min(
                        max(self.preview.columnWidth(column) + 12, 110),
                        self._MAX_COLUMN_WIDTH,
                    )
                widths.append(width)
            for column, width in enumerate(widths):
                header.resizeSection(column, width)
        finally:
            self._fitting_widths = False
        self._fill_preview_width()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Keep the columns as wide as the visible table after a pane resize."""
        if watched is self.preview.viewport() and event.type() == QEvent.Type.Resize:
            self._fill_preview_width()
        elif (
            watched is self.preview.verticalHeader()
            and event.type() == QEvent.Type.ContextMenu
        ):
            # Right-click on a row number: same menu as right-clicking a cell.
            self._on_row_menu(event.pos())
            return True
        return super().eventFilter(watched, event)

    def _fill_preview_width(self) -> None:
        """Scale the columns so their widths add up to the visible table width.

        Used when a series is bound and whenever the pane changes size: the table
        never shows dead space on the right nor a horizontal scrollbar, while the
        relative widths (content sized, or dragged by the user) are preserved.
        """
        count = self.preview_model.columnCount()
        available = self.preview.viewport().width()
        if count == 0 or available <= 0 or self._fitting_widths:
            return
        if available <= count * self._MIN_COLUMN_WIDTH:
            return  # narrower than the minimum widths: scrolling is unavoidable
        header = self.preview.horizontalHeader()
        widths = [max(1, header.sectionSize(column)) for column in range(count)]
        total = sum(widths)
        scaled = [
            max(self._MIN_COLUMN_WIDTH, int(round(width * available / total)))
            for width in widths
        ]
        # Rounding must not leave a gap: the widest column takes the remainder.
        widest = max(range(count), key=scaled.__getitem__)
        scaled[widest] = max(
            self._MIN_COLUMN_WIDTH, scaled[widest] + available - sum(scaled)
        )
        self._resize_sections(scaled)

    def _resize_sections(self, widths: list[int]) -> None:
        """Apply ``widths`` and remember the sizes the header actually used."""
        header = self.preview.horizontalHeader()
        titles = self.preview_model.base_headers
        self._fitting_widths = True
        try:
            for column, width in enumerate(widths):
                header.resizeSection(column, width)
            for column in range(min(len(widths), len(titles))):
                self._column_widths[titles[column]] = header.sectionSize(column)
        finally:
            self._fitting_widths = False

    def _on_section_resized(self, section: int, old_size: int, new_size: int) -> None:
        """Share a user's drag with the columns on the right, keeping the total width.

        The dragged column keeps exactly the width the user gives it and the columns
        to its right give up (or take back) the same space in proportion to their own
        widths, so the columns on the left of the boundary do not move and the table
        always spans exactly the visible area.
        """
        if self._fitting_widths or not old_size or new_size == old_size:
            return
        titles = self.preview_model.base_headers
        if section < len(titles):
            self._column_widths[titles[section]] = new_size
        if self.preview_model.columnCount() < 2:
            # Nothing to trade the space with: keep the only column table-wide.
            self._fill_preview_width()
            return
        self._rebalance_widths(section, old_size, new_size)

    def _rebalance_widths(self, changed: int, old_size: int, new_size: int) -> None:
        """Move the drag delta to the columns right of ``changed``.

        Only the columns after the dragged boundary are touched, so the columns on
        the left keep their width (a drag shifts the layout to the right, as in a
        spreadsheet's "fill right"). The dragged column keeps the width it was given
        while its right neighbours shrink or grow by the same total; they may not go
        below the minimum width, so an over-wide drag stops growing once they are
        used up. Dragging the last column has no right neighbour, so it borrows from
        the other columns instead.
        """
        count = self.preview_model.columnCount()
        delta = new_size - old_size
        if count < 2 or delta == 0:
            return
        header = self.preview.horizontalHeader()
        # Start from the current layout with the dragged column put back: if nothing
        # can be traded (no room left) it simply snaps back instead of overflowing.
        targets = [header.sectionSize(column) for column in range(count)]
        targets[changed] = old_size
        right = list(range(changed + 1, count)) or [
            column for column in range(count) if column != changed
        ]
        widths = {column: header.sectionSize(column) for column in right}
        total = sum(widths.values())
        if total > 0 and delta:
            # ``_spread_drag`` also stops at the minimum width, so the dragged column
            # only keeps the pixels its neighbours could actually give up.
            steps = self._spread_drag(widths, delta)
            targets[changed] = old_size - sum(steps.values())
            for column in right:
                targets[column] = max(
                    self._MIN_COLUMN_WIDTH, widths[column] + steps[column]
                )
        # Absorb the residue left by the minimum-width clamps, so the columns still
        # fill the view exactly instead of leaving a gap.
        residue = self.preview.viewport().width() - sum(targets)
        for column in sorted(right, key=lambda item: targets[item], reverse=True):
            if residue == 0:
                break
            if residue > 0:
                targets[column] += residue
                residue = 0
            else:
                give = min(-residue, targets[column] - self._MIN_COLUMN_WIDTH)
                targets[column] -= give
                residue += give
        self._resize_sections(targets)

    def _spread_drag(self, widths: dict[int, int], amount: int) -> dict[int, int]:
        """Split ``amount`` pixels over ``widths`` in proportion to the widths.

        Positive ``amount`` means the columns must give that many pixels up (the
        dragged column grew), negative means they take them back. A column never
        gives more than its head-room above the minimum width: what it cannot give is
        shared by the others, so the steps add up to ``amount`` whenever that many
        pixels are available at all. Returns the signed step of every column.
        """
        steps = dict.fromkeys(widths, 0)
        active = [column for column in widths if widths[column] > 0]
        total = sum(widths[column] for column in active)
        if total <= 0:
            return steps
        if amount < 0:  # widening: unlimited, only the rounding needs settling
            for column in active:
                steps[column] = -int(round(-amount * widths[column] / total))
            widest = max(active, key=lambda column: widths[column])
            steps[widest] += -amount - sum(steps.values())
            return steps
        remaining = amount
        while remaining > 0 and active:
            total = sum(widths[column] + steps[column] for column in active)
            if total <= 0:
                break
            shares = {
                column: remaining * (widths[column] + steps[column]) / total
                for column in active
            }
            headroom = {
                column: widths[column] + steps[column] - self._MIN_COLUMN_WIDTH
                for column in active
            }
            # Columns that would drop below the minimum give everything they can.
            tight = [column for column in active if headroom[column] <= shares[column]]
            if tight:
                for column in tight:
                    steps[column] -= headroom[column]
                    remaining -= headroom[column]
                    active.remove(column)
                continue
            parts = {column: int(shares[column]) for column in active}
            for column in active:
                steps[column] -= parts[column]
            widest = max(active, key=lambda column: widths[column] + steps[column])
            steps[widest] -= remaining - sum(parts.values())
            remaining = 0
        return steps

    # -- row deletion -------------------------------------------------------
    def _selected_preview_rows(self) -> list[int]:
        """Rows (preview positions) currently selected, ascending."""
        selection = self.preview.selectionModel()
        if selection is None:
            return []
        return sorted({index.row() for index in selection.selectedRows()})

    def _preview_menu(self) -> QMenu:
        """Context menu of the preview: delete the selected rows, or restore them."""
        menu = QMenu(self)
        selected = self._selected_preview_rows()
        delete = menu.addAction(
            f"Delete {len(selected)} selected row(s)"
            if selected
            else "Delete selected row(s)"
        )
        delete.setEnabled(bool(selected) and self.preview_model.rowCount() > 0)
        delete.triggered.connect(self._delete_selected_rows)
        restore = menu.addAction(f"Restore {len(self._excluded_rows)} deleted row(s)")
        restore.setEnabled(bool(self._excluded_rows) and self._frame is not None)
        restore.triggered.connect(self._restore_deleted_rows)
        return menu

    def _on_preview_menu(self, pos: QPoint) -> None:
        """Right-click in the cells: keep the selection when it is hit, else select."""
        index = self.preview.indexAt(pos)
        if index.isValid():
            self._select_row_for_menu(index.row())
        self._preview_menu().exec(self.preview.viewport().mapToGlobal(pos))

    def _on_row_menu(self, pos: QPoint) -> None:
        """Right-click on the row numbers: same menu, same selection rule.

        ``pos`` is in the vertical header's own coordinates, so the row is looked up
        with ``logicalIndexAt``; clicking the empty space below the last row keeps
        the current selection and just opens the menu.
        """
        header = self.preview.verticalHeader()
        row = header.logicalIndexAt(pos)
        if row >= 0:
            self._select_row_for_menu(row)
        self._preview_menu().exec(header.mapToGlobal(pos))

    def _select_row_for_menu(self, row: int) -> None:
        """Select ``row`` unless it is already part of the selection.

        Keeping the selection when the clicked row is part of it is what makes
        ``Ctrl``/``Shift``-clicking several rows and then right-clicking one of them
        delete all of them.
        """
        selection = self.preview.selectionModel()
        if selection is None:
            return
        if not selection.isRowSelected(row, QModelIndex()):
            self.preview.selectRow(row)

    def _delete_selected_rows(self) -> None:
        """Drop the selected rows from the series; the CSV file is not modified."""
        reason = self._interpolated_view_reason()
        if reason:
            self._show_status(reason, _STATUS_WARNING)
            return
        rows = self._selected_preview_rows()
        if self._frame is None or self.preview_model.series is None or not rows:
            return
        if len(self._excluded_rows) + len(rows) >= len(self._frame):
            self._show_status(
                "At least one sample must remain - nothing was deleted.", _STATUS_ERROR
            )
            return
        for row in rows:
            self._excluded_rows.add(int(self._row_positions[row]))
        self.preview.clearSelection()
        self._apply_mapping()

    def _restore_deleted_rows(self) -> None:
        """Bring every deleted row back into the series."""
        if not self._excluded_rows:
            return
        self._excluded_rows.clear()
        self.preview.clearSelection()
        self._apply_mapping()

    def _interpolated_view_reason(self) -> str:
        """Why no row can be deleted while an interpolated record is shown.

        The 1 h grid has hours the file does not and a filled gap has invented
        samples, so a deletion there is not a deletion of a measured sample - and
        dropping a measured one would leave the record irregular. The reason names
        the switch that puts the file's own samples back; empty while the preview
        already shows them.
        """
        if self._hourly:
            return (
                "The 1 h grid is interpolated: press *Use original record* to "
                "delete samples of the file itself."
            )
        if self._fill_gaps:
            return (
                "The filled gaps are interpolated: press *Undo gap filling* to "
                "delete samples of the file itself."
            )
        return ""

    def _on_remove_negatives_clicked(self) -> None:
        """*Remove Negatives*: delete every row that holds a value below zero.

        A negative Hs, Tp, wind speed or current is not a measurement (the NOAA
        hindcast carries a handful of negative waves), so the whole row goes - in
        memory only, exactly like a context-menu deletion, which is what makes the
        preview menu's *Restore ... deleted row(s)* the way back. The rows are found
        in the record on screen and turned into positions in the parsed file
        (:attr:`_row_positions`), so one press deletes them all and the CSV on disk
        is never touched. The button is greyed out when there is nothing to drop
        (:func:`remove_negatives_refusal`), so the guards below are what a disabled
        button cannot deliver.
        """
        reason = self._interpolated_view_reason()
        if reason:
            self._show_status(reason, _STATUS_WARNING)
            return
        series = self.series
        if series is None or self._frame is None:
            self._show_status(
                "Load a metocean file before cleaning it.", _STATUS_ERROR
            )
            return
        rows = np.flatnonzero(series.negative_mask())
        if rows.size == 0:
            self._show_status(
                "No sample holds a negative value: nothing was deleted.", _STATUS_OK
            )
            return
        if len(self._excluded_rows) + int(rows.size) >= len(self._frame):
            self._show_status(
                "Every row holds a negative value - at least one sample must "
                "remain, so nothing was deleted.",
                _STATUS_ERROR,
            )
            return
        for row in rows:
            self._excluded_rows.add(int(self._row_positions[row]))
        self.preview.clearSelection()
        self._apply_mapping()

    def _on_remove_above_clicked(self) -> None:
        """*Remove above*: delete every row at or above a chosen value.

        The rule below zero is fixed; the one *Remove above* applies is the user's,
        so a dialog asks which bound quantity to read and which value to compare with
        (:class:`RemoveAboveDialog`), and says how many rows the answer would drop
        before it accepts - it refuses a value no sample reaches and a value every
        sample reaches, so *OK* always describes a deletion.

        The deletion itself is the one *Remove Negatives* makes: the rows are found
        in the record on screen and turned into positions in the parsed file
        (:attr:`_row_positions`), so the CSV on disk is never touched and the preview
        menu's *Restore ... deleted row(s)* is the way back. The button is greyed out
        while an interpolated record is on screen or nothing can be compared with a
        value (:func:`remove_above_refusal`), so the guards below are what a disabled
        button cannot deliver.
        """
        reason = self._interpolated_view_reason() or remove_above_refusal(self.series)
        if reason:
            self._show_status(reason, _STATUS_WARNING)
            return
        series = self.series
        if series is None or self._frame is None:
            self._show_status(
                "Load a metocean file before removing its rows.", _STATUS_ERROR
            )
            return
        dialog = RemoveAboveDialog(series, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        choice = dialog.choice() if accepted else None
        dialog.deleteLater()
        if choice is None:  # an accepted dialog always describes a deletion
            return
        field_name, threshold = choice
        rows = np.flatnonzero(series.threshold_mask(field_name, threshold))
        if len(self._excluded_rows) + int(rows.size) >= len(self._frame):
            self._show_status(
                "Every row left would be deleted - at least one sample must "
                "remain, so nothing was deleted.",
                _STATUS_ERROR,
            )
            return
        for row in rows:
            self._excluded_rows.add(int(self._row_positions[row]))
        self.preview.clearSelection()
        self._apply_mapping()

