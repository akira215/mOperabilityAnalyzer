"""Blue heat map shared by the two percentage tables of the analysis tabs.

Both tables print a few hundred percentages - tab 2 the share of every month
inside a value range, tab 3 the share of every Hs-Tp pair - and the numbers alone
do not say *where* the record is concentrated: a cell holding a third of the
samples looks exactly like one holding nothing. Tinting a cell by its value turns
that comparison into a glance and leaves the ranges a record never reached as
plain as they were.

The ramp is a single hue (``#1f77b4``, the January blue of the exceedance graph)
whose opacity grows with the **square root** of the value over the largest value
of the table, up to :data:`HEAT_MAXIMUM_ALPHA`. The square root is what makes a
real table readable: on a linear ramp a cell of 1 % in a table peaking at 50 %
would be invisible, while the square root already gives it a fifth of the
strongest shade. A cell at 0 %, a month without samples and a table without any
share stay **uncoloured** (``None``), so "no data" never looks like a colour.

The tint is a *background* brush only: the numbers keep the colour the palette
gives them, so a value is never printed on a shade that hides it. Only the
percentage cells are tinted - the two bound columns, and the *Total* column of
the Hs-Tp table, keep their normal background - so the ramp can never be read as
a comment on a bound or on a row total.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import QWidget

#: Hue of the ramp - the January blue of the exceedance graph, so the tables and
#: the graph speak the same colour language.
HEAT_COLOR = QColor("#1f77b4")

#: Opacity of the largest share of a table (0-255). Deep enough that the peak cell
#: cannot be missed, light enough that the number printed on it stays readable: on
#: the default light palette the tinted cell (``#589ac7``) keeps a contrast ratio of
#: 6.9:1 against black text, and on a dark palette (``#236492``) 6.4:1 against white
#: text - no table cell ever falls below 4:1 even for the dimmer greys a palette may
#: use.
HEAT_MAXIMUM_ALPHA = 190

#: Exponent of the ramp: ``0.5`` is the square root explained above.
HEAT_GAMMA = 0.5


def heat_alpha(value: Optional[float], maximum: Optional[float]) -> int:
    """Opacity ``value`` takes on the ramp, ``0`` when the cell stays uncoloured.

    ``maximum`` is the largest percentage of the table the cell belongs to, so a
    table whose strongest cell is 8 % is shaded as strongly as one peaking at
    80 %: the ramp describes a table, it does not compare two of them.
    """
    if value is None or maximum is None:
        return 0
    try:
        number = float(value)
        largest = float(maximum)
    except (TypeError, ValueError):  # a non-numeric cell is no share at all
        return 0
    if not math.isfinite(number) or number <= 0 or largest <= 0:
        return 0
    fraction = min(1.0, number / largest)
    return round(fraction**HEAT_GAMMA * HEAT_MAXIMUM_ALPHA)


def heat_colour(value: Optional[float], maximum: Optional[float]) -> Optional[QColor]:
    """Tint of ``value``, or ``None`` when the cell keeps its normal background."""
    alpha = heat_alpha(value, maximum)
    if alpha <= 0:
        return None
    colour = QColor(HEAT_COLOR)
    colour.setAlpha(alpha)
    return colour


def percentage_maximum(*arrays) -> float:
    """Largest finite percentage of ``arrays``, rounded to the two decimals shown.

    The rounding matters: the ramp has to peak on the number the table prints
    (``33.33``) and not on the float behind it (``33.333333``), otherwise the
    deepest cell of a table whose maximum is a repeating fraction would stop one
    step short of :data:`HEAT_MAXIMUM_ALPHA`. A NaN cell (a month without
    samples), a negative dirty value and a ``None`` array never set the maximum;
    a table without a single share returns ``0.0``, which tints nothing at all.
    """
    largest = 0.0
    for values in arrays:
        if values is None:
            continue
        numbers = np.atleast_1d(np.asarray(values, dtype=float))
        if not numbers.size:
            continue
        finite = numbers[np.isfinite(numbers)]
        if finite.size:
            largest = max(largest, float(finite.max()))
    return round(largest, 2)


class HeatTintMixin:
    """Colour-scale state shared by the two percentage table models.

    Mixed in *before* the ``QAbstractTableModel`` base, so both models answer the
    view the same way and neither can drift from the other's ramp. The two class
    attributes are the defaults a model starts on; the maximum is recomputed by
    each model's ``set_table()``, because only the model knows which arrays of its
    analysis the ramp describes (tab 3 leaves the row totals out).
    """

    #: Largest percentage of the table on screen (0.0 while there is none).
    _maximum: float = 0.0

    #: Whether the cells take the tint - the view's *Colour scale* check box.
    _heat_enabled: bool = True

    @property
    def heat_maximum(self) -> float:
        """Largest percentage the tint is scaled against."""
        return self._maximum

    @property
    def heat_enabled(self) -> bool:
        """Whether percentage cells are tinted at all."""
        return self._heat_enabled

    def set_heat_enabled(self, enabled: bool) -> None:
        """Turn the tint on or off for the table on screen.

        The percentages do not change, only their background, so every cell is
        asked to repaint rather than the model being reset - a reset would drop
        the scroll position and the selection of a long table.
        """
        enabled = bool(enabled)
        if enabled == self._heat_enabled:
            return
        self._heat_enabled = enabled
        rows, columns = self.rowCount(), self.columnCount()
        if rows and columns:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(rows - 1, columns - 1),
                [Qt.ItemDataRole.BackgroundRole],
            )

    def cell_background(self, value: Optional[float]) -> Optional[QColor]:
        """Tint of a percentage cell - ``None`` keeps the normal background."""
        if not self._heat_enabled:
            return None
        return heat_colour(value, self._maximum)


class HeatScale(QWidget):
    """Legend of the heat map: the ramp from 0 % to the largest share on screen.

    The bar is painted on the same ``Base`` colour a cell has, so the untinted end
    is literally the background of an empty cell in either palette, and the numbers
    are drawn in the palette's text colour underneath. It describes one table (the
    view hands it the model's ``heat_maximum``), which keeps the legend honest when
    a step change moves the maximum.
    """

    #: Height of the coloured bar; the two labels sit under it.
    BAR_HEIGHT = 10

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._maximum = 0.0

    @property
    def maximum(self) -> float:
        """Largest share the bar currently describes."""
        return self._maximum

    def set_maximum(self, maximum: Optional[float]) -> None:
        """Describe ``maximum`` - the largest percentage of the table on screen.

        A missing, non-numeric, negative or non-finite value leaves an empty ramp
        (``0.0``), so a bad number never paints an ``inf %`` label.
        """
        try:
            largest = float(maximum)
        except (TypeError, ValueError):
            largest = 0.0
        if not math.isfinite(largest) or largest < 0:
            largest = 0.0
        largest = round(largest, 2)
        if largest == self._maximum:
            return
        self._maximum = largest
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(240, self.BAR_HEIGHT + 18)

    def minimumSizeHint(self) -> QSize:
        return QSize(140, self.BAR_HEIGHT + 18)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        palette = self.palette()
        width = self.width()
        bar = QRect(0, 0, width, self.BAR_HEIGHT)
        # The untinted end of the ramp is the background of an empty cell...
        painter.fillRect(bar, palette.color(QPalette.ColorRole.Base))
        # ...and the tint is laid over it exactly as Qt lays it over a cell, so a
        # step of the bar can be compared with a cell of the table directly. The
        # alpha grows linearly here, which is what makes the *value* underneath it
        # quadratic (see heat_alpha).
        for offset in range(width):
            alpha = round(offset / max(width - 1, 1) * HEAT_MAXIMUM_ALPHA)
            if alpha <= 0:
                continue
            colour = QColor(HEAT_COLOR)
            colour.setAlpha(alpha)
            painter.fillRect(QRect(offset, 0, 1, self.BAR_HEIGHT), colour)
        painter.setPen(palette.color(QPalette.ColorRole.Mid))
        painter.drawRect(bar.adjusted(0, 0, -1, -1))
        painter.setPen(palette.color(QPalette.ColorRole.WindowText))
        labels = QRect(
            0, self.BAR_HEIGHT + 1, width, self.height() - self.BAR_HEIGHT - 1
        )
        painter.drawText(
            labels,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "0",
        )
        painter.drawText(
            labels,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"{self._maximum:.2f} %",
        )
        painter.end()
