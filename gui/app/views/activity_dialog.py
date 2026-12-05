"""Dialog used to create or edit a single :class:`Activity`.

The dialog holds every field of a task *except* its relations: those are a choice
between tasks that exist elsewhere in the sequence, so they are authored in the task
panel of the Activities tab (or by dragging one bar onto another), never here.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from ..models.activity import Activity, ExecutionMode
from .hstp_grid import HsTpGrid

#: Longest duration the form offers (a year), matching the model's validator.
MAX_HOURS = 24 * 366


class ActivityDialog(QDialog):
    """Form for one task, opened when a task is added to the sequence."""

    def __init__(self, activity: Activity | None = None, parent=None) -> None:
        super().__init__(parent)
        self.activity: Activity | None = None
        self._source = activity
        self.setWindowTitle("Edit activity" if activity else "Add activity")
        self.resize(760, 560)
        self._build()
        if activity is not None:
            self._load(activity)

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Installation of jacket")
        form.addRow("Name", self.name_edit)

        self.mode_combo = QComboBox()
        for mode in ExecutionMode:
            self.mode_combo.addItem(mode.label, mode)
        self.mode_combo.currentIndexChanged.connect(self._apply_mode)
        form.addRow("Mode", self.mode_combo)

        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(1.0, float(MAX_HOURS))
        self.duration_spin.setDecimals(1)
        self.duration_spin.setSuffix(" h")
        self.duration_spin.setValue(6.0)
        form.addRow("Duration", self.duration_spin)

        self.suspend_spin = QDoubleSpinBox()
        self.suspend_spin.setRange(0.0, float(MAX_HOURS))
        self.suspend_spin.setDecimals(1)
        self.suspend_spin.setSuffix(" h")
        form.addRow("Suspend", self.suspend_spin)

        self.resume_spin = QDoubleSpinBox()
        self.resume_spin.setRange(0.0, float(MAX_HOURS))
        self.resume_spin.setDecimals(1)
        self.resume_spin.setSuffix(" h")
        form.addRow("Resume", self.resume_spin)

        self.wind_spin = QDoubleSpinBox()
        self.wind_spin.setRange(0.0, 100.0)
        self.wind_spin.setDecimals(2)
        self.wind_spin.setValue(15.0)
        form.addRow("Max wind speed (m/s)", self.wind_spin)

        self.current_spin = QDoubleSpinBox()
        self.current_spin.setRange(0.0, 20.0)
        self.current_spin.setDecimals(2)
        self.current_spin.setValue(1.0)
        form.addRow("Max current speed (m/s)", self.current_spin)

        layout.addLayout(form)

        self.grid = HsTpGrid()
        layout.addWidget(self.grid, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._apply_mode()

    def _apply_mode(self) -> None:
        """An uninterruptible task has no stops, so its stop costs are greyed out."""
        continuous = self.mode_combo.currentData() is ExecutionMode.CONTINUOUS
        for spin in (self.suspend_spin, self.resume_spin):
            spin.setEnabled(continuous)

    def _load(self, activity: Activity) -> None:
        self.name_edit.setText(activity.name)
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(activity.mode)))
        self.duration_spin.setValue(float(activity.duration_hours))
        self.suspend_spin.setValue(float(activity.suspend_hours))
        self.resume_spin.setValue(float(activity.resume_hours))
        self.wind_spin.setValue(activity.max_wind)
        self.current_spin.setValue(activity.max_current)
        self.grid.set_table(activity.hs_tp_table)
        self._apply_mode()

    def _on_accept(self) -> None:
        try:
            self.activity = self.result_activity()
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid activity", str(exc))
            return
        self.accept()

    def result_activity(self) -> Activity:
        """The task the form describes.

        A task loaded into the dialog keeps its ``uid`` and its relations: editing a
        name must not quietly make the task a different one for every link that
        points at it.
        """
        fields = dict(
            name=self.name_edit.text().strip(),
            hs_tp_table=self.grid.to_table(),
            max_current=self.current_spin.value(),
            max_wind=self.wind_spin.value(),
            duration_hours=float(self.duration_spin.value()),
            mode=self.mode_combo.currentData() or ExecutionMode.UNINTERRUPTIBLE,
            suspend_hours=self.suspend_spin.value(),
            resume_hours=self.resume_spin.value(),
        )
        if self._source is not None:
            fields["uid"] = self._source.uid
            fields["links"] = list(self._source.links)
        return Activity(**fields)
