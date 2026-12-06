"""Heat map shared by the tables of the application that print shares.

Four of them do - the share of every month inside a value range and the share of
every Hs-Tp pair on the two analysis tabs, the cumulative probability of the
downtime table and the three columns of its monthly analysis - and the numbers
alone do not say *where* the record is concentrated: a cell holding a
third of the samples looks exactly like one holding nothing. Tinting a cell by its
value turns that comparison into a glance and leaves the ranges a record never
reached as plain as they were.

The ramp takes its hues from a selectable :class:`HeatPalette` - a *sequential*
gradient or a *diverging* one, chosen in **Settings > Heatmap...** - while its
opacity always grows with the **square root** of the value over the largest value
of the table, up to :data:`HEAT_MAXIMUM_ALPHA`. The square root is what makes a
real table readable: on a linear ramp a cell of 1 % in a table peaking at 50 %
would be invisible, while the square root already gives it a fifth of the
strongest shade. The default palette is the single blue of the exceedance graph
(``#1f77b4``), so an untouched session looks exactly as it always did. A cell at
0 %, a month without samples and a table without any share stay **uncoloured**
(``None``), so "no data" never looks like a colour.

The tint is a *background* brush only: the numbers keep the colour the palette
gives them, so a value is never printed on a shade that hides it. A cell is
tinted against the ramp of the quantity it holds, and a value that is not a share
of its table keeps its normal background - the two bound columns of the
exceedance table, the *Total* column of the Hs-Tp table and the downtime column of
the downtime table - so a shade can never be read as a comment on a bound, on a
row total or on an hour count. A table whose columns hold *different* quantities
takes one ramp per column instead of one for the whole table: the monthly
analysis reports hours twice and a share once, and a maximum shared by the three
would let whichever column happens to hold the larger number flatten the other
two. Each of those ramps peaks on its own column and carries its own legend,
labelled with the column and the unit it is written in.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import QWidget

#: Default hue of the ramp - the January blue of the exceedance graph, so the
#: tables, the graph and the untouched heat map speak the same colour language.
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

#: Kinds of palette the dialog offers: one hue family growing stronger, or two
#: contrasting families meeting on a neutral middle.
SEQUENTIAL = "sequential"
DIVERGING = "diverging"


@dataclass(frozen=True)
class HeatPalette:
    """A named gradient the heat maps can be drawn with.

    ``stops`` are the colours of the ramp from the lightest / lowest end to the
    strongest / highest end, written as ``#rrggbb`` strings so a palette can be
    described in one line and compared by value. A single stop is a flat hue:
    :data:`DEFAULT_PALETTE` keeps the original blue of the application.
    """

    key: str
    name: str
    kind: str
    stops: tuple[str, ...]


#: Palettes whose strength grows along one hue family.
SEQUENTIAL_PALETTES: tuple[HeatPalette, ...] = (
    # The default: the January blue of the exceedance graph, one stop so the
    # ramp is the flat hue plus the alpha ramp the tests pin down.
    HeatPalette("ocean", "Ocean (blue)", SEQUENTIAL, ("#1f77b4",)),
    HeatPalette("sky", "Sky", SEQUENTIAL, ("#c6dbef", "#2171b5")),
    HeatPalette(
        "viridis",
        "Viridis",
        SEQUENTIAL,
        ("#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"),
    ),
    HeatPalette("grays", "Grays", SEQUENTIAL, ("#d9d9d9", "#000000")),
    HeatPalette("greens", "Greens", SEQUENTIAL, ("#c7e9c0", "#00441b")),
    HeatPalette("oranges", "Oranges", SEQUENTIAL, ("#fee6ce", "#a63603")),
    HeatPalette(
        "magma",
        "Magma",
        SEQUENTIAL,
        ("#000004", "#51127c", "#b73779", "#fc8961", "#fcfdbf"),
    ),
)

#: Palettes that run from one contrast colour through a neutral middle to another.
DIVERGING_PALETTES: tuple[HeatPalette, ...] = (
    HeatPalette("rdbu", "Red-Blue", DIVERGING, ("#b2182b", "#f7f7f7", "#2166ac")),
    HeatPalette(
        "rdylbu", "Red-Yellow-Blue", DIVERGING, ("#d73027", "#ffffbf", "#4575b4")
    ),
    HeatPalette("piyg", "Pink-Green", DIVERGING, ("#c51b7d", "#f7f7f7", "#4d9221")),
    HeatPalette("brbg", "Brown-Teal", DIVERGING, ("#8c510a", "#f5f5f5", "#01665e")),
    HeatPalette("puor", "Purple-Orange", DIVERGING, ("#b35806", "#f7f7f7", "#542788")),
    HeatPalette("coolwarm", "Cool-Warm", DIVERGING, ("#3b4cc0", "#dddddd", "#b40426")),
)

#: Every palette, in the order the dialog lists them.
HEAT_PALETTES: tuple[HeatPalette, ...] = SEQUENTIAL_PALETTES + DIVERGING_PALETTES

#: What an untouched session draws with: the blue of the exceedance graph.
DEFAULT_PALETTE = SEQUENTIAL_PALETTES[0]


def palettes_for(kind: str) -> tuple[HeatPalette, ...]:
    """The palettes of ``kind`` (``SEQUENTIAL`` or ``DIVERGING``)."""
    return DIVERGING_PALETTES if kind == DIVERGING else SEQUENTIAL_PALETTES


def find_palette(key: str) -> Optional[HeatPalette]:
    """The palette named ``key``, or ``None`` when no palette carries it."""
    for palette in HEAT_PALETTES:
        if palette.key == key:
            return palette
    return None


def palette_colour(palette: Optional[HeatPalette], fraction: float) -> QColor:
    """Colour of ``palette`` at ``fraction`` of its ramp (``0`` to ``1``).

    ``fraction`` is clamped, so a dirty number can never index outside the stops;
    the stops are interpolated linearly in RGB, which is all a discrete list of
    colours needs. A one-stop palette is that colour everywhere - the original
    single-hue blue is one of them, so the default ramp is unchanged.
    """
    chosen = palette or DEFAULT_PALETTE
    stops = chosen.stops or DEFAULT_PALETTE.stops
    if len(stops) == 1:
        return QColor(stops[0])
    try:
        position = float(fraction)
    except (TypeError, ValueError):
        position = 0.0
    if not math.isfinite(position):
        position = 0.0
    position = min(1.0, max(0.0, position))
    scaled = position * (len(stops) - 1)
    index = min(int(scaled), len(stops) - 2)
    between = scaled - index
    low, high = QColor(stops[index]), QColor(stops[index + 1])
    return QColor(
        round(low.red() + (high.red() - low.red()) * between),
        round(low.green() + (high.green() - low.green()) * between),
        round(low.blue() + (high.blue() - low.blue()) * between),
    )


def heat_fraction(value: Optional[float], maximum: Optional[float]) -> Optional[float]:
    """Position of ``value`` on the ramp, or ``None`` for an uncoloured cell.

    ``maximum`` is the largest percentage of the table the cell belongs to, so a
    table whose strongest cell is 8 % is shaded as strongly as one peaking at
    80 %: the ramp describes a table, it does not compare two of them.
    """
    if value is None or maximum is None:
        return None
    try:
        number = float(value)
        largest = float(maximum)
    except (TypeError, ValueError):  # a non-numeric cell is no share at all
        return None
    if not math.isfinite(number) or number <= 0 or largest <= 0:
        return None
    return min(1.0, number / largest)


def heat_alpha(value: Optional[float], maximum: Optional[float]) -> int:
    """Opacity ``value`` takes on the ramp, ``0`` when the cell stays uncoloured."""
    fraction = heat_fraction(value, maximum)
    if fraction is None:
        return 0
    return round(fraction**HEAT_GAMMA * HEAT_MAXIMUM_ALPHA)


def heat_colour(
    value: Optional[float],
    maximum: Optional[float],
    palette: Optional[HeatPalette] = None,
) -> Optional[QColor]:
    """Tint of ``value`` in ``palette``, or ``None`` when the cell stays plain.

    The hue comes from the palette and the opacity from the square-root ramp, so
    another palette recolours the table without changing which cells stand out.
    """
    fraction = heat_fraction(value, maximum)
    if fraction is None:
        return None
    alpha = round(fraction**HEAT_GAMMA * HEAT_MAXIMUM_ALPHA)
    if alpha <= 0:
        return None
    colour = palette_colour(palette, fraction)
    colour.setAlpha(alpha)
    return colour


def percentage_maximum(*arrays) -> float:
    """Largest finite value of ``arrays``, rounded to the two decimals shown.

    The name is the percentage it was written for; a column of hours uses it just
    as well, because all it does is find the value a ramp of one column peaks on.
    The rounding matters: the ramp has to peak on the number the table prints
    (``33.33``) and not on the float behind it (``33.333333``), otherwise the
    deepest cell of a table whose maximum is a repeating fraction would stop one
    step short of :data:`HEAT_MAXIMUM_ALPHA`. A NaN cell (a month without
    samples), a negative dirty value and a ``None`` array never set the maximum;
    an array without a single number returns ``0.0``, which tints nothing at all.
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
    view the same way and neither can drift from the other's ramp. The class
    attributes are the defaults a model starts on; the maximum is recomputed by
    each model's ``set_table()``, because only the model knows which arrays of its
    analysis the ramp describes (tab 3 leaves the row totals out), and the palette
    is handed in by the window when *Settings > Heatmap...* is accepted.
    """

    #: Largest percentage of the table on screen (0.0 while there is none).
    _maximum: float = 0.0

    #: Whether the cells take the tint - the view's *Colour scale* check box.
    _heat_enabled: bool = True

    #: Palette the ramp takes its hues from - chosen in *Settings > Heatmap...*.
    _palette: HeatPalette = DEFAULT_PALETTE

    @property
    def heat_maximum(self) -> float:
        """Largest percentage the tint is scaled against."""
        return self._maximum

    @property
    def heat_palette(self) -> HeatPalette:
        """Palette the percentage cells are tinted with."""
        return self._palette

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
        return heat_colour(value, self._maximum, self._palette)

    def set_heat_palette(self, palette: Optional[HeatPalette]) -> None:
        """Recolour the table on screen with ``palette``.

        Only the background changes, so the cells are asked to repaint instead of
        the model being reset - a reset would drop the scroll position and the
        selection of a long table, as it would for the check box.
        """
        chosen = palette or DEFAULT_PALETTE
        if chosen == self._palette:
            return
        self._palette = chosen
        rows, columns = self.rowCount(), self.columnCount()
        if rows and columns:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(rows - 1, columns - 1),
                [Qt.ItemDataRole.BackgroundRole],
            )


class HeatScale(QWidget):
    """Legend of one ramp: from 0 to the largest value of the column it describes.

    The bar is painted on the same ``Base`` colour a cell has, so the untinted end
    is literally the background of an empty cell in either palette, and the numbers
    are drawn in the palette's text colour underneath. Its colours are the palette
    the cells use (``set_heat_palette``), so the legend always matches the table. It
    describes one table - or one column of a table whose columns hold different
    quantities - which keeps the legend honest when a step change moves the maximum;
    ``unit`` is what the right-hand label is written in (``%`` unless told
    otherwise), so a legend of hours never claims to end on a percentage.
    """

    #: Height of the coloured bar; the two labels sit under it.
    BAR_HEIGHT = 10

    def __init__(self, parent=None, unit: str = "%") -> None:
        super().__init__(parent)
        self._maximum = 0.0
        self._palette = DEFAULT_PALETTE
        self._unit = "%" if unit is None else str(unit)

    @property
    def maximum(self) -> float:
        """Largest value of the column the bar currently describes."""
        return self._maximum

    @property
    def unit(self) -> str:
        """Unit the right-hand label is written in (``%`` for a share of a table)."""
        return self._unit

    @property
    def heat_palette(self) -> HeatPalette:
        """Palette the legend is painted with."""
        return self._palette

    def set_heat_palette(self, palette: Optional[HeatPalette]) -> None:
        """Paint the legend with ``palette`` - the colours the cells now take."""
        chosen = palette or DEFAULT_PALETTE
        if chosen == self._palette:
            return
        self._palette = chosen
        self.update()

    def set_maximum(self, maximum: Optional[float]) -> None:
        """Describe ``maximum`` - the largest value of the column on screen.

        A missing, non-numeric, negative or non-finite value leaves an empty ramp
        (``0.0``), so a bad number never paints an ``inf h`` label.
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
            fraction = offset / max(width - 1, 1)
            alpha = round(fraction * HEAT_MAXIMUM_ALPHA)
            if alpha <= 0:
                continue
            colour = palette_colour(self._palette, fraction)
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
            self._maximum_label(),
        )
        painter.end()

    def _maximum_label(self) -> str:
        """The right-hand end of the ramp, in the unit of its column.

        ``12.40 h`` beside ``0`` for a column of hours, ``100.00 %`` for a share of
        a table - the unit is the column's own, never the ramp's.
        """
        label = f"{self._maximum:.2f}"
        return f"{label} {self._unit}" if self._unit else label
