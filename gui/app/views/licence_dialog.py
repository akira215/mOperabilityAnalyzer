"""The Help menu's *Licence* box: the licence file, as it was shipped.

The licence is a document, not a label: a user checking what they may do with
this application wants the text itself, so the dialog shows the ``LICENSE`` file
that travels with the build - read from disk, never retyped here, so a release
cannot show a licence it does not carry.

Where the file lives depends on how the application was started, and
:func:`app.resources.licence_path` answers that: the root of a source checkout,
beside a packaged bundle (where the staging step copies it), or the path
``MARINE_LICENSE_FILE`` names. A copy that lost the file says so in the dialog
instead of showing an empty box, because silence would look like a licence with
no terms.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
)

from ..resources import APP_NAME, LICENCE_FILE, licence_path

_INTRO = (
    f"{APP_NAME} is free software under the GNU General Public License v3. "
    "The full text of the licence shipped with this copy follows."
)
_MISSING = (
    f"The {LICENCE_FILE} file was not found beside this copy of the "
    "application, so its text cannot be shown here. The licence ships at the "
    "root of the project folder - the repository has it in full."
)
_MISSING_WHERE = (
    f"Searched for {LICENCE_FILE} beside the application, at the root of the "
    "project and at MARINE_LICENSE_FILE."
)


def _read_licence(path: Path | None) -> str:
    """The text of ``path`` as UTF-8, or ``""`` when there is nothing to read."""
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # pragma: no cover - unreadable file / permissions
        return ""


class LicenceDialog(QDialog):
    """Show the licence the application is distributed under, in full."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Licence")
        self.setModal(True)
        self.source_path = licence_path()
        self.licence_text = _read_licence(self.source_path)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        self.intro_label = QLabel(_INTRO if self.licence_text else _MISSING)
        self.intro_label.setWordWrap(True)
        layout.addWidget(self.intro_label)

        # Where the words came from is not shown when they were read: the reader
        # wants the terms, not this machine's folders. The hint is kept for the
        # one case where it helps - the copy that lost the file.
        self.path_label = QLabel(_MISSING_WHERE)
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.path_label.setVisible(not self.licence_text)
        layout.addWidget(self.path_label)

        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        # The text is already wrapped at about 80 columns, so it is shown as it
        # was written - a second, visual wrap would move every line of a legal
        # document the reader may be comparing with another copy.
        self.viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.viewer.setFont(
            QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        )
        self.viewer.setPlainText(self.licence_text)
        self.viewer.setToolTip(
            f"The text of {LICENCE_FILE} as it travels with the application "
            "(read-only)."
        )
        layout.addWidget(self.viewer, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.resize(760, 560)
