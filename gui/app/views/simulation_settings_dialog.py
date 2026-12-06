"""The Simulation menu's settings: what a run simulates and how often it starts.

The four controls a run is made with used to sit on the Downtime tab, and *Run*
asked *how many runs a day* in a dialog of its own. They are one set of choices,
so they are edited in one place: this dialog holds the simulated years, the
timestep, the linked mode and the runs a day, and *Run Simulation* runs exactly
what it describes.

A run simulates one year per sample, so one start date is cheap; the sweep turns
that into one run per start date of the whole year. *Runs per day* is 1 to 24,
evenly spread from 00:00 - 1 is 00:00 alone and 2 is 00:00 and 12:00 - and the
line under it says how many runs the choice costs before the user agrees to it.

Every entry carries its help on hover, on the field and on its label: the labels
are what the eye lands on, and a tooltip on a spin box alone is invisible there.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from ..analysis.linked import (
    MAX_RUNS_PER_DAY,
    MIN_RUNS_PER_DAY,
    SimulationSettings,
    hours_label,
    sweep_hours,
    sweep_starts,
)

#: Longest simulation the form offers, and the shortest (one year is one sample).
MAX_YEARS = 100000
MIN_YEARS = 1

#: Years the spin steps by, so a thousand years is ten clicks away.
YEARS_STEP = 100

#: Timestep range of the form: one minute up to a whole day.
MAX_STEP_MINUTES = 24 * 60
MIN_STEP_MINUTES = 1

_HELP_DURATION = (
    "The simulated years per run, which is also the number of samples: 1000 puts "
    "the 95 % confidence band at about 6 %."
)
_HELP_STEP = (
    "Length of one timestep, in minutes. It has to be the interval of the "
    "imported metocean file: the model reads one sample as one step and does not "
    "resample, so another value would run the record's clock at the wrong speed."
)
_HELP_LINKED = (
    "On: the influence periods of the linked model (section 6.3). Off: the same "
    "operations without links, as an independent baseline."
)
_HELP_RUNS = (
    "Simulations a day, spread evenly from 00:00: 1 runs at 00:00 only, 2 at "
    "00:00 and 12:00, 3 at 00:00, 08:00 and 16:00, 24 one every hour."
)
_HELP_COST = (
    "Each run is one simulated year per sample; the table and the graph then "
    "show the selected day and hour without running again."
)


class SimulationSettingsDialog(QDialog):
    """Edit the four controls of a run, and say what the sweep would cost."""

    def __init__(
        self,
        parent=None,
        settings: SimulationSettings | None = None,
    ) -> None:
        """``settings`` is what the tab would run now; the defaults are a run of
        1000 years, hourly, linked, once a day."""
        super().__init__(parent)
        self._source = settings or SimulationSettings()
        self.setWindowTitle("Simulation Settings")
        self.setModal(True)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.form = form  # the rows, and their labels, for the tooltips below
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(MIN_YEARS, MAX_YEARS)
        self.duration_spin.setSingleStep(YEARS_STEP)
        self.duration_spin.setValue(int(self._source.years))
        self.duration_spin.valueChanged.connect(self._update_info)
        form.addRow("Simulation duration (years)", self.duration_spin)

        self.step_spin = QSpinBox()
        self.step_spin.setRange(MIN_STEP_MINUTES, MAX_STEP_MINUTES)
        self.step_spin.setSuffix(" min")
        self.step_spin.setValue(int(self._source.step_minutes))
        form.addRow("Simulation step", self.step_spin)

        self.linked_check = QCheckBox("Linked operations")
        self.linked_check.setChecked(bool(self._source.linked))
        form.addRow(self.linked_check)

        self.runs_spin = QSpinBox()
        self.runs_spin.setRange(MIN_RUNS_PER_DAY, MAX_RUNS_PER_DAY)
        self.runs_spin.setSuffix(" run(s) a day")
        self.runs_spin.setValue(int(self._source.runs_per_day))
        self.runs_spin.valueChanged.connect(self._update_info)
        form.addRow("Runs per day", self.runs_spin)

        for widget, help_text in (
            (self.duration_spin, _HELP_DURATION),
            (self.step_spin, _HELP_STEP),
            (self.linked_check, _HELP_LINKED),
            (self.runs_spin, _HELP_RUNS),
        ):
            widget.setToolTip(help_text)
            label = form.labelForField(widget)
            if label is not None:
                label.setToolTip(help_text)
        layout.addLayout(form)

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setToolTip(_HELP_COST)
        layout.addWidget(self.info_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_info()

    def settings(self) -> SimulationSettings:
        """The run the controls describe, ready for the tab to keep."""
        return SimulationSettings(
            years=int(self.duration_spin.value()),
            step_minutes=int(self.step_spin.value()),
            linked=bool(self.linked_check.isChecked()),
            runs_per_day=int(self.runs_spin.value()),
        )

    def _update_info(self, *_args) -> None:
        """Say how many runs the current choice costs, and at which hours."""
        runs_per_day = int(self.runs_spin.value())
        runs = len(sweep_starts(runs_per_day))
        years = int(self.duration_spin.value())
        self.info_label.setText(
            f"{runs} run(s): every day of the year at "
            f"{hours_label(sweep_hours(runs_per_day))}, "
            f"{years} simulated year(s) each."
        )
