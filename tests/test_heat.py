import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from app.views.heat import (
    DEFAULT_PALETTE,
    DIVERGING,
    DIVERGING_PALETTES,
    HEAT_COLOR,
    HEAT_GAMMA,
    HEAT_MAXIMUM_ALPHA,
    HEAT_PALETTES,
    SEQUENTIAL,
    SEQUENTIAL_PALETTES,
    HeatPalette,
    HeatScale,
    HeatTintMixin,
    find_palette,
    heat_alpha,
    heat_colour,
    heat_fraction,
    palette_colour,
    palettes_for,
    percentage_maximum,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_the_ramp_runs_from_no_colour_to_the_held_blue():
    """0 % keeps the background; the largest share of the table is the full blue."""
    assert (HEAT_MAXIMUM_ALPHA, HEAT_GAMMA) == (190, 0.5)
    assert heat_alpha(0.0, 50.0) == 0
    assert heat_colour(0.0, 50.0) is None

    peak = heat_colour(50.0, 50.0)
    assert peak.alpha() == HEAT_MAXIMUM_ALPHA
    assert peak.name() == HEAT_COLOR.name() == "#1f77b4"
    # Nothing goes beyond the held colour, not even a value above the maximum.
    assert heat_alpha(80.0, 50.0) == HEAT_MAXIMUM_ALPHA

    # In between, a larger share is a deeper shade - and no two of them match.
    alphas = [heat_alpha(value, 50.0) for value in (0.5, 1, 2, 5, 10, 20, 40)]
    assert alphas == sorted(alphas)
    assert len(set(alphas)) == len(alphas)


@pytest.mark.parametrize(
    "value, maximum",
    [
        (0.0, 50.0),  # nothing of the record fell in this range
        (-1.0, 50.0),  # a dirty negative share
        (float("nan"), 50.0),  # a month without samples
        (float("inf"), 50.0),
        (None, 50.0),  # no number behind the cell at all
        (10.0, 0.0),  # a table without a single share
        (10.0, None),
        (0.0, -5.0),
        ("abc", 50.0),  # not a number, so not a share
    ],
)
def test_a_cell_without_a_share_stays_uncoloured(value, maximum):
    """The ramp never paints "no data" or 0 % - only a share is a colour."""
    assert heat_alpha(value, maximum) == 0
    assert heat_colour(value, maximum) is None


def test_the_ramp_is_a_square_root():
    """A quarter of the maximum takes half of the opacity, not a quarter of it."""
    assert heat_alpha(10.0, 40.0) == pytest.approx(HEAT_MAXIMUM_ALPHA / 2, abs=1)
    assert heat_alpha(2.5, 40.0) == pytest.approx(HEAT_MAXIMUM_ALPHA / 4, abs=1)
    # A linear ramp would have left those two at a quarter and a sixteenth.
    assert heat_alpha(10.0, 40.0) > 0.25 * HEAT_MAXIMUM_ALPHA
    assert heat_alpha(2.5, 40.0) > HEAT_MAXIMUM_ALPHA / 16
    # 1 % of a table peaking at 8 % is still a tenth of the strongest shade.
    assert heat_alpha(0.08, 8.0) == round(0.1 * HEAT_MAXIMUM_ALPHA)


def test_the_maximum_is_the_largest_share_the_table_prints():
    """Both arrays take part, NaN cells never win, and the peak is the printed one."""
    percentages = np.array([[50.0, 0.0, np.nan], [12.5, 0.0, np.nan]])
    year = np.array([25.0, 0.0, np.nan])
    # The year column is tinted like the months, so it can set the peak too.
    assert percentage_maximum(percentages, year) == 50.0
    # A None array, an empty one and an all-NaN one are ignored.
    assert percentage_maximum(percentages, None, np.array([]), year) == 50.0
    assert percentage_maximum(np.array([np.nan, np.nan])) == 0.0
    assert percentage_maximum() == 0.0
    assert percentage_maximum(np.array([])) == 0.0

    # Rounded to the two decimals the table prints: a repeating peak of 33.33 %
    # must reach the full opacity instead of stopping one step short of it.
    repeating = np.array([100.0 / 3.0])
    assert percentage_maximum(repeating) == 33.33
    assert heat_alpha(33.33, percentage_maximum(repeating)) == HEAT_MAXIMUM_ALPHA
    # A plain list is as good as an array (the models hand out numpy arrays).
    assert percentage_maximum([1.0, 4.0, 2.0]) == 4.0


def test_the_legend_draws_the_ramp_it_describes(qapp):
    """The bar starts on the cell background and ends on the full blue."""
    scale = HeatScale()
    assert scale.maximum == 0.0
    scale.set_maximum(25.284)  # what the table prints, two decimals at most
    assert scale.maximum == 25.28
    scale.set_maximum(-3)  # nothing to shade
    assert scale.maximum == 0.0
    scale.set_maximum(None)
    assert scale.maximum == 0.0
    scale.set_maximum("abc")
    assert scale.maximum == 0.0

    scale.set_maximum(25.28)
    scale.resize(scale.sizeHint())
    image = scale.grab().toImage()
    row = HeatScale.BAR_HEIGHT // 2
    left = image.pixelColor(1, row)
    right = image.pixelColor(image.width() - 2, row)
    # The untinted end is the background of an empty cell (up to the first step of
    # the ramp, which is 1/255 of the tint)...
    base = scale.palette().color(QPalette.ColorRole.Base)
    assert all(
        abs(getattr(left, channel)() - getattr(base, channel)()) <= 2
        for channel in ("red", "green", "blue")
    )
    # ...and the other end is much bluer, in either palette (a light one lightens
    # the blue, a dark one darkens it, so the *distance* between the channels is
    # what is compared, not the channels themselves).
    assert right.blue() - right.red() > left.blue() - left.red() + 60

    # The legend is a strip of the row under the table, not a column of it.
    assert scale.sizeHint().height() == scale.minimumSizeHint().height() < 40
    assert scale.sizeHint().width() > scale.minimumSizeHint().width()
    scale.deleteLater()
    qapp.processEvents()


def test_the_legend_is_written_in_the_unit_of_its_column(qapp):
    """A ramp of hours ends on hours; only a share of a table ends on a percentage."""
    share = HeatScale()
    assert share.unit == "%"
    share.set_maximum(100.0)
    assert share._maximum_label() == "100.00 %"
    # A widget asked for no unit at all keeps the one of a share of a table.
    assert HeatScale(unit=None).unit == "%"

    hours = HeatScale(unit="h")
    assert hours.unit == "h"
    hours.set_maximum(12.3)
    assert hours._maximum_label() == "12.30 h"
    hours.set_maximum(0)
    assert hours._maximum_label() == "0.00 h"
    # The unit is the column's, so a column of plain numbers can ask for none.
    assert HeatScale(unit="")._maximum_label() == "0.00"
    qapp.processEvents()



    """Every palette is well formed, and the two kinds can be told apart."""
    assert len(SEQUENTIAL_PALETTES) >= 5
    assert len(DIVERGING_PALETTES) >= 5
    assert HEAT_PALETTES == SEQUENTIAL_PALETTES + DIVERGING_PALETTES
    assert palettes_for(SEQUENTIAL) is SEQUENTIAL_PALETTES
    assert palettes_for(DIVERGING) is DIVERGING_PALETTES
    # An unknown kind falls back to the scales that suit any table.
    assert palettes_for("no-such-kind") is SEQUENTIAL_PALETTES

    keys = [palette.key for palette in HEAT_PALETTES]
    names = [palette.name for palette in HEAT_PALETTES]
    assert len(set(keys)) == len(keys)  # the dialog stores the key, so it is unique
    assert len(set(names)) == len(names)
    assert {palette.kind for palette in SEQUENTIAL_PALETTES} == {SEQUENTIAL}
    assert {palette.kind for palette in DIVERGING_PALETTES} == {DIVERGING}
    for palette in HEAT_PALETTES:
        assert palette.stops  # a palette without a colour paints nothing
        # A stop is a colour the ramp can be painted with, not a typo.
        assert all(QColor(stop).isValid() for stop in palette.stops)
        assert find_palette(palette.key) is palette
    assert find_palette("no-such-palette") is None

    # The default is the held blue as a single stop, so the default ramp is flat.
    assert DEFAULT_PALETTE.kind == SEQUENTIAL
    assert DEFAULT_PALETTE.stops == ("#1f77b4",)
    assert HEAT_COLOR.name() == DEFAULT_PALETTE.stops[0]


def test_a_palette_is_interpolated_between_its_stops():
    """The ends are the stops themselves, the middle lies between them."""
    palette = find_palette("greens")
    first, last = palette.stops[0], palette.stops[-1]
    assert palette_colour(palette, 0.0).name() == first
    assert palette_colour(palette, 1.0).name() == last
    # Anything outside 0-1 is clamped: a dirty number never leaves the ramp.
    assert palette_colour(palette, -3).name() == first
    assert palette_colour(palette, 7).name() == last
    assert palette_colour(palette, float("nan")).name() == first
    assert palette_colour(palette, "abc").name() == first

    # Halfway along a two-colour ramp is the average of the two ends.
    low, high = QColor(first), QColor(last)
    middle = palette_colour(palette, 0.5)
    for channel in ("red", "green", "blue"):
        average = (getattr(low, channel)() + getattr(high, channel)()) / 2
        assert getattr(middle, channel)() == pytest.approx(average, abs=1)

    # A three-stop diverging palette meets exactly on its neutral middle.
    diverging = find_palette("rdbu")
    assert palette_colour(diverging, 0.5).name() == diverging.stops[1]
    assert palette_colour(diverging, 0.0).name() == diverging.stops[0]
    assert palette_colour(diverging, 1.0).name() == diverging.stops[-1]

    # A one-stop palette is that colour everywhere; ``None`` means the default.
    assert palette_colour(DEFAULT_PALETTE, 0.0).name() == "#1f77b4"
    assert palette_colour(DEFAULT_PALETTE, 1.0).name() == "#1f77b4"
    assert palette_colour(None, 1.0).name() == HEAT_COLOR.name()
    empty = HeatPalette("empty", "Empty", SEQUENTIAL, ())
    assert palette_colour(empty, 0.5).name() == HEAT_COLOR.name()


def test_the_palette_changes_the_hue_and_never_the_ramp():
    """Every palette shares the square-root opacity; only the colour laid differs."""
    assert heat_fraction(0.0, 50.0) is None
    assert heat_fraction(None, 50.0) is None
    assert heat_fraction("abc", 50.0) is None
    assert heat_fraction(80.0, 50.0) == 1.0  # clamped like the opacity
    assert heat_fraction(12.5, 50.0) == 0.25

    expected = round(0.5**0.5 * HEAT_MAXIMUM_ALPHA)
    for palette in HEAT_PALETTES:
        assert heat_colour(25.0, 50.0, palette).alpha() == expected
    assert heat_alpha(25.0, 50.0) == expected  # the opacity ignores the palette

    # The default is the held blue, byte for byte, with and without the argument.
    plain = heat_colour(50.0, 50.0)
    explicit = heat_colour(50.0, 50.0, DEFAULT_PALETTE)
    assert plain.name() == explicit.name() == HEAT_COLOR.name()
    assert plain.alpha() == explicit.alpha() == HEAT_MAXIMUM_ALPHA
    # Another palette keeps the place on the ramp but not the colour.
    greens = heat_colour(50.0, 50.0, find_palette("greens"))
    assert greens.name() == find_palette("greens").stops[-1]
    assert greens.alpha() == plain.alpha()


class _OneCellModel(HeatTintMixin, QAbstractTableModel):
    """A one-cell model: enough to see what the mixin asks the view to repaint."""

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else 1

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.BackgroundRole:
            return self.cell_background(0.5 * self.heat_maximum)
        return None


def test_a_model_recolours_without_resetting_the_table(qapp):
    """A palette change repaints the backgrounds; the model is never reset."""
    model = _OneCellModel()
    assert model.heat_palette is DEFAULT_PALETTE
    assert model.cell_background(1.0) is None  # no maximum yet, so no tint
    model._maximum = 10.0
    assert model.cell_background(10.0).name() == HEAT_COLOR.name()

    repainted = []
    model.dataChanged.connect(lambda first, last, roles: repainted.append(roles))
    model.set_heat_palette(find_palette("magma"))
    assert model.heat_palette.key == "magma"
    assert repainted == [[Qt.ItemDataRole.BackgroundRole]]
    assert model.cell_background(10.0).name() == find_palette("magma").stops[-1]

    # The same palette again is not a repaint, and ``None`` restores the default.
    model.set_heat_palette(find_palette("magma"))
    assert len(repainted) == 1
    model.set_heat_palette(None)
    assert model.heat_palette is DEFAULT_PALETTE
    assert len(repainted) == 2
    assert model.cell_background(10.0).name() == HEAT_COLOR.name()


def test_the_legend_follows_the_palette(qapp):
    """The bar is the ramp of the palette, not only its length."""
    scale = HeatScale()
    scale.set_maximum(50.0)
    scale.resize(scale.sizeHint())

    def right_end() -> QColor:
        image = scale.grab().toImage()
        return image.pixelColor(image.width() - 2, HeatScale.BAR_HEIGHT // 2)

    cold = right_end()
    assert cold.blue() > cold.red()  # the held blue, painted over the base colour

    scale.set_heat_palette(find_palette("oranges"))
    assert scale.heat_palette.key == "oranges"
    warm = right_end()
    assert warm.red() > warm.blue()

    # Repainting in the same palette changes nothing, and ``None`` goes back home.
    scale.set_heat_palette(find_palette("oranges"))
    assert scale.heat_palette.key == "oranges"
    scale.set_heat_palette(None)
    assert scale.heat_palette is DEFAULT_PALETTE
    back = right_end()
    assert back.blue() > back.red()
    scale.deleteLater()
    qapp.processEvents()

