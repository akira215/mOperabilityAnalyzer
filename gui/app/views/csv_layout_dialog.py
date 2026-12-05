"""Dialog showing the first lines of a CSV so the user can place its header row.

Hindcast exports usually open with a preamble (site, position, export date) and a
units line, so neither the first line nor the second holds the column names. The
dialog shows the file's opening lines verbatim and asks two questions - which line
holds the column names and where the data starts - highlighting both answers in
the text so the choice can be checked without loading the file.
"""
from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPlainTextEdit,
    QTextEdit,
    QVBoxLayout,
)

from ..models.metocean import CsvLayout, column_names

#: Characters of a line kept in a combo entry, so the entries stay distinguishable.
_HINT_LENGTH = 64

#: Backgrounds of the two chosen lines in the text preview.
_HEADER_COLOR = QColor("#cfe3ff")
_DATA_COLOR = QColor("#d8f5d8")


class CsvLayoutDialog(QDialog):
    """Pick the header line and the first data line of an opened CSV file."""

    #: Combo entry meaning "this file has no line with the column names".
    NO_HEADER_LABEL = "No header row"

    def __init__(self, path, lines, layout=None, parent=None) -> None:
        super().__init__(parent)
        self.path = Path(path)
        self.lines = list(lines)
        self.setWindowTitle(f"CSV layout - {self.path.name}")
        self.resize(760, 420)
        self._build(layout or CsvLayout())

    # -- construction -------------------------------------------------------
    def _build(self, layout: CsvLayout) -> None:
        column = QVBoxLayout(self)

        intro = QLabel(
            f"First {len(self.lines)} line(s) of <b>{self.path.name}</b>.<br>"
            "Choose the line that holds the column names and the line where the "
            "data starts."
        )
        intro.setWordWrap(True)
        column.addWidget(intro)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self.text.setFont(font)
        self.text.setPlainText("\n".join(self.lines))
        column.addWidget(self.text, 1)

        form = QFormLayout()
        self.header_combo = QComboBox()
        for index, line in enumerate(self.lines):
            self.header_combo.addItem(self._entry(index, line), index)
        self.header_combo.addItem(self.NO_HEADER_LABEL, None)
        form.addRow("Column names on:", self.header_combo)
        self.data_combo = QComboBox()
        form.addRow("First data row:", self.data_combo)
        column.addLayout(form)

        self.columns_label = QLabel()
        self.columns_label.setWordWrap(True)
        column.addWidget(self.columns_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        column.addWidget(buttons)

        header_row = layout.header_row
        if header_row is None or not 0 <= header_row < len(self.lines):
            header_row = 0
        self.header_combo.setCurrentIndex(self.header_combo.findData(header_row))
        self._fill_data_combo(header_row, layout.first_data_row)
        self.header_combo.currentIndexChanged.connect(self._on_header_changed)
        self.data_combo.currentIndexChanged.connect(self._refresh)
        self._refresh()

    # -- choices ------------------------------------------------------------
    def header_row(self) -> int | None:
        """0-based line holding the column names, or ``None`` for a headerless file."""
        return self.header_combo.currentData()

    def data_row(self) -> int | None:
        """0-based line where the data starts."""
        return self.data_combo.currentData()

    def layout_choice(self) -> CsvLayout:
        """The layout described by the current selection."""
        data_row = self.data_row()
        if data_row is None:
            raise ValueError("Choose the line where the data starts.")
        return CsvLayout(header_row=self.header_row(), first_data_row=data_row)

    def preview_column_names(self) -> list[str]:
        """The names the chosen lines give the columns.

        The header line supplies the names and the first data line its width (they
        may differ: a trailing comma adds a field the header does not have), so the
        label tells the truth before the file is read. Numbering and de-duplication
        come from the loader itself.
        """
        header_row = self.header_row()
        data_row = self.data_row()
        values = self._fields(header_row) if header_row is not None else []
        width = len(values)
        if data_row is not None:
            width = max(width, len(self._fields(data_row)))
        if width == 0:
            return []
        return column_names(values, width)

    def _fields(self, row: int | None) -> list[str]:
        """Fields of one line, without the blanks a trailing comma adds."""
        if row is None or not 0 <= row < len(self.lines):
            return []
        values = self._split(self.lines[row])
        while values and not values[-1].strip():
            values.pop()
        return values

    # -- behaviour ----------------------------------------------------------
    def _on_header_changed(self, *_args) -> None:
        """Offer only the lines below the header as the first data row."""
        self._fill_data_combo(self.header_row(), self.data_row())
        self._refresh()

    def _fill_data_combo(self, header_row: int | None, keep: int | None) -> None:
        """List the lines that can start the data, keeping ``keep`` when possible."""
        first = 0 if header_row is None else header_row + 1
        self.data_combo.blockSignals(True)
        try:
            self.data_combo.clear()
            for index in range(first, len(self.lines)):
                self.data_combo.addItem(self._entry(index, self.lines[index]), index)
            position = self.data_combo.findData(keep)
            self.data_combo.setCurrentIndex(position if position >= 0 else 0)
        finally:
            self.data_combo.blockSignals(False)

    def _refresh(self, *_args) -> None:
        """Update the column label, the highlights and the OK button."""
        names = self.preview_column_names()
        if names:
            shown = ", ".join(names[:8]) + (" ..." if len(names) > 8 else "")
            self.columns_label.setText(f"{len(names)} column(s): {shown}")
        else:
            self.columns_label.setText("No column could be read from the chosen line.")
        self.ok_button.setEnabled(self.data_row() is not None and bool(names))
        self._highlight()

    def _highlight(self) -> None:
        """Mark the header line and the first data line in the text preview."""
        selections = []
        for row, color in (
            (self.header_row(), _HEADER_COLOR),
            (self.data_row(), _DATA_COLOR),
        ):
            if row is None or not 0 <= row < len(self.lines):
                continue
            block = self.text.document().findBlockByNumber(row)
            if not block.isValid():
                continue
            cursor = QTextCursor(block)
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.movePosition(
                QTextCursor.MoveOperation.EndOfBlock,
                QTextCursor.MoveMode.KeepAnchor,
            )
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = QTextCharFormat()
            selection.format.setBackground(color)
            selections.append(selection)
        self.text.setExtraSelections(selections)

    @staticmethod
    def _split(line: str) -> list[str]:
        """Fields of one CSV line (quoted fields are honoured)."""
        try:
            return next(csv.reader([line]))
        except (csv.Error, StopIteration):  # pragma: no cover - malformed quoting
            return line.split(",")

    @classmethod
    def _entry(cls, index: int, line: str) -> str:
        """Combo entry for a line: its number plus the start of its content."""
        hint = line.strip()
        if len(hint) > _HINT_LENGTH:
            hint = hint[: _HINT_LENGTH - 3] + "..."
        return f"Line {index + 1}: {hint}" if hint else f"Line {index + 1}: (empty)"
