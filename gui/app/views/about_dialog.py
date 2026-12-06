"""The Help menu's *About* box: which application this is, which build, and why.

A user who opens *Help > About* asks two things - what am I running, and what is
it for - so the dialog answers exactly those: the name and icon of the project,
the version this copy is running (the same one ``--version`` prints and the
release archives are tagged with), who publishes it, and a short account of the
work it does, told in the order the tabs are met.

The summary lives here as :data:`PURPOSE_PARAGRAPHS` - one string per paragraph,
shown with a blank line between them - so the wording can be edited in one place
and the dialog itself stays a plain layout.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
)

from .. import __version__
from ..resources import APP_NAME, app_icon

#: What the application is for, in the order a user meets the tabs. One string
#: per paragraph, so each one is set apart by a blank line in the dialog.
PURPOSE_PARAGRAPHS = (
    "Marine Operability Analysis answers a planning question a weather "
    "statistic cannot: how long does a sequence of offshore operations really "
    "take, once the sea has to be calm for each of them in turn? It works from "
    "a metocean hindcast - significant wave height, wave period, wind speed "
    "and, when the file carries it, current speed, one row per timestamp - and "
    "from an ordered, linked list of tasks with their own operational limits.",
    "The hindcast is imported with the layout the file really has: the user "
    "says which line holds the column names, where the data starts and which "
    "column carries which quantity. The record is checked before it is used - "
    "a constant interval, missing samples, negative or impossible values, "
    "ordering - and what was found is reported, so filling a gap or resampling "
    "a record stays a deliberate action instead of something done quietly.",
    "Two analyses describe the record on its own: monthly exceedance tables "
    "and curves for every quantity, and a joint Hs-Tp frequency table. They say "
    "how often the sea is workable at a given limit and in which month, which "
    "is what the operational limits of the tasks are compared with.",
    "The plan is one ordered, linked task list. Each task carries an Hs-Tp "
    "operability grid, a maximum current and a maximum wind, the hours it needs "
    "- in one go, or as work hours collected between stops - and its relation "
    "to the tasks before it. The Gantt chart, the table and the detail panel "
    "are three views of that one sequence, and a project file keeps it together "
    "with the record and the run.",
    "The computation is the linked Markov-chain model: one two-state chain per "
    "operation and month, the influence a finished operation has on the ones "
    "behind it, and one joint four-state chain per coupled pair, with the "
    "frequencies counted from the hindcast itself. One simulated year is one "
    "sample of the downtime distribution, and the answer is a table of downtime "
    "against cumulative probability with its 95 % DKW band - for a chosen start "
    "date of the year - beside the monthly diagnostics, the exports and the "
    "graphs.",
    "It is free software under the GNU General Public License v3, written in "
    "Python (PySide6) over a portable C++17 core, and it runs on Windows, macOS "
    "and Linux from one code base.",
)

#: Set between two paragraphs of :data:`PURPOSE_PARAGRAPHS`.
PARAGRAPH_SEPARATOR = "\n\n"

#: Who publishes the application, shown under the name and the version.
AUTHOR = "Akira Corp."


def purpose_summary() -> str:
    """The whole summary, one paragraph after another, as one string."""
    return PARAGRAPH_SEPARATOR.join(PURPOSE_PARAGRAPHS)


class AboutDialog(QDialog):
    """The name, the version, the author and what the application is for."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {APP_NAME}")
        self.setModal(True)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        # The icon stands beside the name, not above it: the two together are
        # the identity of what is running, and the version sits under the name.
        header = QHBoxLayout()
        self.icon_label = QLabel()
        pixmap = app_icon().pixmap(64, 64)
        if not pixmap.isNull():  # a checkout without res/ shows no icon at all
            self.icon_label.setPixmap(pixmap)
            self.icon_label.setFixedSize(pixmap.size())
        header.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignTop)

        identity = QVBoxLayout()
        self.name_label = QLabel(APP_NAME)
        # The name is the line the eye should land on, so it is the one line
        # with a size and a weight of its own; the version stays quiet.
        name_font = self.name_label.font()
        name_font.setBold(True)
        name_font.setPointSizeF(name_font.pointSizeF() * 1.5)
        self.name_label.setFont(name_font)
        self.name_label.setWordWrap(True)
        identity.addWidget(self.name_label)

        self.version_label = QLabel(f"Version {__version__}")
        self.version_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.version_label.setToolTip(
            "The version this copy runs - the one --version prints."
        )
        identity.addWidget(self.version_label)

        # Who publishes it, under the version and in the same quiet face: the
        # three lines together say what this copy is, and none of them is a
        # control.
        self.author_label = QLabel(f"Author: {AUTHOR}")
        self.author_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        identity.addWidget(self.author_label)
        identity.addStretch(1)
        header.addLayout(identity, 1)
        layout.addLayout(header)

        self.summary = QTextBrowser()
        self.summary.setPlainText(purpose_summary())
        self.summary.setReadOnly(True)
        self.summary.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.summary.setOpenExternalLinks(False)
        self.summary.setToolTip(
            "What the application does, from the imported hindcast to the "
            "downtime table."
        )
        layout.addWidget(self.summary, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.resize(620, 480)
