"""The dialog a Run opens: how many simulations to compute per day.

A run simulates one year per sample, so one start date is cheap; the sweep turns
that into one run per start date of the whole year. This dialog only asks *how
many runs a day* to compute - 1 to 24, evenly spread from 00:00, so 1 is 00:00
alone and 2 is 00:00 and 12:00 - and says how many runs the choice costs before
the user agrees to it.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from ..analysis.linked import (
    DEFAULT_RUNS_PER_DAY,
    MAX_RUNS_PER_DAY,
    MIN_RUNS_PER_DAY,
    hours_label,
    sweep_hours,
    sweep_starts,
)


class RunsPerDayDialog(QDialog):
    """Ask how many runs a day to compute: 1 (00:00) ... 24 (one every hour)."""

    def __init__(
        self,
        parent=None,
        runs_per_day: int = DEFAULT_RUNS_PER_DAY,
        years: int = 0,
    ) -> None:
        """``runs_per_day`` preselects the last sweep, ``years`` only feeds the
        hint that says how many runs the choice costs."""
        super().__init__(parent)
        self._years = int(years)
        self.setWindowTitle("Downtime analysis")
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Compute the downtime of every day of the year, starting at "
                "these hours:"
            )
        )
        self.runs_spin = QSpinBox()
        self.runs_spin.setRange(MIN_RUNS_PER_DAY, MAX_RUNS_PER_DAY)
        self.runs_spin.setValue(int(runs_per_day))
        self.runs_spin.setSuffix(" run(s) a day")
        self.runs_spin.setToolTip(
            "Simulations a day, spread evenly from 00:00: 1 runs at 00:00 only, "
            "2 at 00:00 and 12:00, 3 at 00:00, 08:00 and 16:00, 24 one every hour."
        )
        self.runs_spin.valueChanged.connect(self._update_info)
        layout.addWidget(self.runs_spin)
        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setToolTip(
            "Each run is one simulated year per sample; the table and the graph "
            "then show the selected day and hour without running again."
        )
        layout.addWidget(self.info_label)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Compute")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_info()

    def runs_per_day(self) -> int:
        """The chosen number of runs a day, 1 ... 24."""
        return int(self.runs_spin.value())

    def _update_info(self, *_args) -> None:
        """Say how many runs the current choice costs, and at which hours."""
        runs_per_day = self.runs_per_day()
        runs = len(sweep_starts(runs_per_day))
        years = f", {self._years} simulated year(s) each" if self._years else ""
        self.info_label.setText(
            f"{runs} run(s): every day of the year at "
            f"{hours_label(sweep_hours(runs_per_day))}{years}."
        )
