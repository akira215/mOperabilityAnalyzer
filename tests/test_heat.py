import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from app.views.heat import (
    HEAT_COLOR,
    HEAT_GAMMA,
    HEAT_MAXIMUM_ALPHA,
    HeatScale,
    heat_alpha,
    heat_colour,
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
