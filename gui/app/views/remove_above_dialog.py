"""*Remove above*: which quantity, which value, and every row at or above it goes.

A hindcast writes a sentinel where it has no measurement - a 99 m wave, a 999 m/s
wind - and a study is often only about the sea states below a limit. Neither is a
fixed rule like *Remove Negatives*: which rows to drop depends on the quantity *and*
on the value, so this dialog asks for the two and answers under them how many rows
the answer would delete.

An accepted dialog therefore always describes a deletion: a value no sample reaches
is refused (there is nothing to remove) and so is a value every sample reaches (at
least one sample has to remain). The rule is the model's - ``remove_above_refusal``
- so the sentence, the greyed *OK* and what the tab is told cannot disagree.

The value starts at 0, the one value every sample is at or above, so the dialog opens
with *OK* greyed and a line saying why: a threshold is the user's decision, and a
guess of ours applied by a quick *OK* would delete measured rows.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from ..models.metocean import (
    FIELD_LABELS,
    MetoceanSeries,
    available_value_fields,
    remove_above_refusal,
    value_field_spec,
)

#: What the value may be: a bound quantity is never negative, and a thousand is above
#: any sentinel a hindcast writes.
MINIMUM_VALUE = 0.0
MAXIMUM_VALUE = 1000.0

#: Step of the value spin box: coarse enough to reach a sentinel, fine enough to sit
#: between two samples of a wave height.
VALUE_STEP = 0.5

#: Decimals shown, so the value can be typed as precisely as the record prints it.
VALUE_DECIMALS = 2

_HELP_FIELD = (
    "The quantity the value is compared with. Only the quantities this record "
    "carries are offered: a column the file does not have cannot be compared with "
    "anything."
)
_HELP_VALUE = (
    "Every row whose chosen quantity is at or above this value is deleted, the "
    "sample sitting exactly on it included. Raise it until the line below counts "
    "the rows to drop."
)


class RemoveAboveDialog(QDialog):
    """Ask which quantity and which value, and count what the answer would drop."""

    def __init__(self, series: MetoceanSeries, parent=None) -> None:
        """``series`` is the record on screen: the choice is about its rows."""
        super().__init__(parent)
        self._series = series
        self.setWindowTitle("Remove rows above a value")
        self.setModal(True)
        self._build()

    # -- construction -------------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)

        intro = QLabel(
            f"Delete every row of this record ({len(self._series)} sample(s)) whose "
            "chosen quantity is at or above the value below: a sentinel the "
            "hindcast wrote instead of a measurement, or a sea state outside the "
            "case. The rows leave the record on screen only - the file on disk is "
            "not modified, and the preview's right-click menu puts them back."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.form = form  # the rows, and their labels, for the tooltips below
        self.field_combo = QComboBox()
        for field_name in available_value_fields(self._series):
            self.field_combo.addItem(FIELD_LABELS[field_name], field_name)
        form.addRow("Quantity", self.field_combo)

        self.value_spin = QDoubleSpinBox()
        self.value_spin.setDecimals(VALUE_DECIMALS)
        self.value_spin.setRange(MINIMUM_VALUE, MAXIMUM_VALUE)
        self.value_spin.setSingleStep(VALUE_STEP)
        # Without keyboard tracking a typed "15" is not counted as "1" first: the
        # line below follows Enter, the arrows or losing focus.
        self.value_spin.setKeyboardTracking(False)
        form.addRow("Remove rows at or above", self.value_spin)
        layout.addLayout(form)

        for widget, help_text in (
            (self.field_combo, _HELP_FIELD),
            (self.value_spin, _HELP_VALUE),
        ):
            widget.setToolTip(help_text)
            label = form.labelForField(widget)
            if label is not None:
                label.setToolTip(help_text)
        self.field_combo.currentIndexChanged.connect(self._on_field_changed)
        self.value_spin.valueChanged.connect(self._refresh)

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        layout.addWidget(buttons)

        self._on_field_changed()

    # -- the choice ---------------------------------------------------------
    def field_name(self) -> str | None:
        """The quantity chosen, or ``None`` when the record offers none."""
        return self.field_combo.currentData()

    def threshold(self) -> float:
        """The value the deleted rows are at or above."""
        return float(self.value_spin.value())

    def choice(self) -> tuple[str, float] | None:
        """``(quantity, value)`` to delete at or above, or ``None`` when it cannot act.

        ``None`` covers the two choices the dialog refuses as well as a record with
        no quantity to compare, so a caller that only asks after *OK* never deletes
        by accident.
        """
        field_name = self.field_name()
        threshold = self.threshold()
        if field_name is None:
            return None
        if remove_above_refusal(self._series, field_name, threshold):
            return None
        return field_name, threshold

    # -- rendering ----------------------------------------------------------
    def _on_field_changed(self, *_args) -> None:
        """A new quantity brings its own unit, then the line under it follows."""
        field_name = self.field_name()
        if field_name is None:
            self.value_spin.setSuffix("")
            self.value_spin.setEnabled(False)
        else:
            _words, unit = value_field_spec(field_name)
            self.value_spin.setSuffix(f" {unit}")
            self.value_spin.setEnabled(True)
        self._refresh()

    def _refresh(self, *_args) -> None:
        """Say what the choice would delete, and grey *OK* while it would not.

        The rule is the model's (:func:`remove_above_refusal`), so the reason, the
        button and the count cannot disagree: the count is only what the same mask
        prints once the choice is a deletion.
        """
        field_name = self.field_name()
        threshold = self.threshold()
        refusal = remove_above_refusal(self._series, field_name, threshold)
        self.info_label.setText(
            refusal if refusal else self._count_text(field_name, threshold)
        )
        self.ok_button.setEnabled(not refusal)

    def _count_text(self, field_name: str, threshold: float) -> str:
        """One line: how many of the record's rows the choice would delete."""
        words, unit = value_field_spec(field_name)
        count = int(self._series.threshold_mask(field_name, threshold).sum())
        return (
            f"{count} of {len(self._series)} row(s) hold {words} at or above "
            f"{threshold:g} {unit} and would be deleted."
        )
