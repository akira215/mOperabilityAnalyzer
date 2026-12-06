"""Tests of the daily curves of the downtime tab's graph.

The module under test answers one question - *what does a single day look like,
and how much does it differ from year to year?* - with two grids and one
percentile pass:

* a ``(day, year)`` grid, one row per day of the model's 365-day year (so 29
  February has no row), one column per year that supplied a value, and ``NaN``
  where a year supplied nothing;
* six percentiles taken across a day's years, so the spread of one day is visible
  as a band instead of being averaged away.

Every test below uses a record small enough to count by hand.
"""
import json

import numpy as np
import pandas as pd
import pytest

from app.analysis.daily import (
    DAILY_PERCENTILES,
    DAY_COUNT,
    DOWNTIME_METRIC,
    METRICS,
    MONTH_FIRST_DAYS,
    MONTH_LAST_DAYS,
    PROJECT_LABEL,
    RECORD_METRICS,
    UNITS,
    WAITING_METRIC,
    WORKABILITY_METRIC,
    DailyCurves,
    calendar_days,
    calendar_year_codes,
    daily_curves,
    day_number,
    month_points,
    month_ticks,
    monthly_points,
    percentile_label,
    points_of_year,
    record_grid,
    sweep_grid,
    waiting_steps,
)
from app.analysis.linked import (
    DEFAULT_POINTS_PER_MONTH,
    MAX_POINTS_PER_MONTH,
    MIN_POINTS_PER_MONTH,
    MONTH_NAMES,
)


def _two_year_record() -> tuple[pd.DatetimeIndex, np.ndarray]:
    """Three daily samples in January 2020 and the same three in January 2021.

    2020 works on its 1st of January, 2021 on its 2nd: no two days of the grid
    hold the same pair of values, so a mistake in the day or in the year column
    shows up as a wrong number rather than as a plausible one.
    """
    stamps = pd.date_range("2020-01-01", periods=3, freq="D").append(
        pd.date_range("2021-01-01", periods=3, freq="D")
    )
    mask = np.array([True, False, False, False, True, False])
    return stamps, mask


# -- the constants the graph is built from ----------------------------------
def test_the_six_percentiles_are_the_ones_the_summary_names():
    """P25 to P90, low to high: the order of the legend and of the colours."""
    assert DAILY_PERCENTILES == (25.0, 50.0, 60.0, 70.0, 80.0, 90.0)
    assert [percentile_label(level) for level in DAILY_PERCENTILES] == [
        "P25",
        "P50",
        "P60",
        "P70",
        "P80",
        "P90",
    ]
    # The three metrics each carry their unit, and two of them need the record.
    assert METRICS == (DOWNTIME_METRIC, WAITING_METRIC, WORKABILITY_METRIC)
    assert [UNITS[metric] for metric in METRICS] == ["h", "h", "%"]
    assert set(RECORD_METRICS) == {WAITING_METRIC, WORKABILITY_METRIC}
    assert DOWNTIME_METRIC not in RECORD_METRICS
    # The scope ahead of the tasks names the whole sequence.
    assert PROJECT_LABEL == "Full project"


def test_the_month_bands_end_on_the_last_day_of_each_month():
    """The x axis names twelve bands whose ends are 31, 59, 90 ... 365."""
    ticks = month_ticks()
    assert len(ticks) == 12
    assert [name for name, _last in ticks] == list(MONTH_NAMES)
    assert [last for _name, last in ticks] == list(MONTH_LAST_DAYS)
    assert ticks[-1] == ("December", DAY_COUNT)
    # A band ends where the next one starts, and the first one starts on day 1.
    for last, following in zip(MONTH_LAST_DAYS[:-1], MONTH_FIRST_DAYS[1:]):
        assert last + 1 == following


def test_a_month_is_cut_into_equal_parts_and_its_first_day_stands_for_one():
    """``points_per_month`` samples the 1st of each part, as a sweep does a day."""
    assert DEFAULT_POINTS_PER_MONTH == 3
    assert month_points(1) == tuple((1,) for _ in range(12))
    assert month_points(3)[0] == (1, 11, 21)  # 31 days in three parts
    assert month_points(3)[1] == (1, 10, 19)  # February has 28
    assert month_points(3)[3] == (1, 11, 21)  # April has 30: 1, 11, 21
    # Twenty a month is the finest the form offers, and always the same count.
    assert all(len(days) == MAX_POINTS_PER_MONTH for days in month_points(20))
    # Twenty points of a 31-day month end on the 30th, and of February the 27th.
    assert month_points(20)[0][-1] == 30
    assert month_points(20)[1][-1] == 27
    for count in range(MIN_POINTS_PER_MONTH, MAX_POINTS_PER_MONTH + 1):
        days = month_points(count)
        assert len(days) == 12
        assert all(len(row) == count for row in days)
        # A point never falls past the month it belongs to.
        assert days[1][-1] <= 28 and days[0][-1] <= 31
    with pytest.raises(ValueError):
        month_points(0)
    with pytest.raises(ValueError):
        month_points(MAX_POINTS_PER_MONTH + 1)


def test_the_points_of_a_year_are_the_days_of_the_months_in_order():
    """The sampled days counted as day 1 ... 365, one per point of every month."""
    year = points_of_year(1)
    assert year == MONTH_FIRST_DAYS  # one point a month is the 1st of each
    assert len(points_of_year(3)) == 36
    assert len(points_of_year(12)) == 144
    assert points_of_year(3)[:4] == (1, 11, 21, 32)
    assert all(1 <= day <= DAY_COUNT for day in points_of_year(20))
    # The days rise through the year and never repeat.
    year = points_of_year(20)
    assert list(year) == sorted(set(year))


# -- the calendar -----------------------------------------------------------
def test_day_number_counts_the_days_of_a_non_leap_year():
    assert DAY_COUNT == 365
    assert day_number(1, 1) == 1
    assert day_number(1, 31) == 31
    assert day_number(3, 1) == 60  # February has 28 days in the model's year
    assert day_number(12, 31) == DAY_COUNT
    # 29 February has no place on the axis: the core simulates a non-leap year.
    assert day_number(2, 29) == 0
    with pytest.raises(ValueError):
        day_number(0, 1)
    with pytest.raises(ValueError):
        day_number(13, 1)
    with pytest.raises(ValueError):
        day_number(4, 31)


def test_calendar_days_drops_29_february_rather_than_folding_it_in():
    stamps = pd.DatetimeIndex(
        ["2020-02-28 00:00", "2020-02-29 00:00", "2020-03-01 00:00", "2021-12-31 00:00"]
    )
    assert list(calendar_days(stamps)) == [59, 0, 60, DAY_COUNT]


def test_calendar_year_codes_number_the_years_the_record_holds():
    stamps = pd.DatetimeIndex(
        ["2019-06-01", "2019-07-01", "2021-06-01", "2023-06-01", "2023-07-01"]
    )
    codes, count = calendar_year_codes(stamps)
    assert count == 3  # 2019, 2021 and 2023 - 2020 and 2022 take no column
    assert list(codes) == [0, 0, 1, 2, 2]
    # A selection keeps only the samples it names, and numbers their own years.
    kept, kept_count = calendar_year_codes(stamps, np.array([1, 0, 1, 0, 0], bool))
    assert kept_count == 2
    assert list(kept) == [0, 1]


# -- the two grids ----------------------------------------------------------
def test_waiting_steps_count_the_run_of_unworkable_steps():
    """1, 2, 3 ... since the operation last could work, and 0 where it can."""
    assert list(waiting_steps([False, True, False, False, True])) == [1, 0, 1, 2, 0]
    assert list(waiting_steps([True, True])) == [0, 0]


def test_record_grid_keeps_a_column_per_year_of_the_record():
    """Each sample lands on its own day and its own year, and nothing is averaged."""
    stamps, mask = _two_year_record()
    grid = record_grid(mask, stamps, WORKABILITY_METRIC)
    assert grid.shape == (DAY_COUNT, 2)  # 2020 and 2021
    # 2020 works on 1 January only, 2021 on 2 January only: the two years keep
    # their own answer, which is what a percentile of the day needs.
    assert grid[0, 0] == pytest.approx(100.0)
    assert grid[0, 1] == pytest.approx(0.0)
    assert grid[1, 0] == pytest.approx(0.0)
    assert grid[1, 1] == pytest.approx(100.0)
    assert grid[2, 0] == pytest.approx(0.0)
    assert grid[2, 1] == pytest.approx(0.0)
    # A day neither year covered stays empty instead of becoming a zero.
    assert np.isnan(grid[3:]).all()
    # A one-year record has one column per day it covers, and nothing else.
    first_year = record_grid(mask[:3], stamps[:3], WORKABILITY_METRIC)
    assert first_year.shape == (DAY_COUNT, 1)


def test_record_grid_turns_a_days_steps_into_hours():
    """The waiting time of a day is the mean of its steps, counted in hours."""
    stamps = pd.date_range("2020-01-01", periods=3, freq="D")
    mask = np.array([True, False, False])  # a wait that starts on 2 January
    waiting = record_grid(mask, stamps, WAITING_METRIC)
    assert waiting[0, 0] == pytest.approx(0.0)
    assert waiting[1, 0] == pytest.approx(1.0)
    assert waiting[2, 0] == pytest.approx(2.0)
    # A 30-minute record counts its steps in half hours.
    half = record_grid(mask, stamps, WAITING_METRIC, step_hours=0.5)
    assert half[2, 0] == pytest.approx(1.0)


def test_record_grid_refuses_a_metric_of_the_model():
    stamps, mask = _two_year_record()
    with pytest.raises(ValueError):
        record_grid(mask, stamps, DOWNTIME_METRIC)
    with pytest.raises(ValueError):
        record_grid(mask[:-1], stamps, WORKABILITY_METRIC)  # one mask per sample


def test_sweep_grid_picks_one_hour_and_keeps_the_years_apart():
    """The runs of another hour are another graph, so they are left out."""
    runs = {
        (1, 1, 0): np.array([1.0, 2.0]),
        (1, 1, 12): np.array([9.0, 9.0]),
        (2, 1, 0): np.array([np.nan, 4.0]),  # a censored year stays censored
        (12, 31, 0): np.array([3.0]),
    }
    grid = sweep_grid(runs, 0, lambda result: result)
    assert grid.shape == (DAY_COUNT, 2)
    assert list(grid[0]) == [1.0, 2.0]  # 1 January, at 00:00
    assert np.isnan(grid[31, 0]) and grid[31, 1] == pytest.approx(4.0)  # 1 February
    assert grid[364, 0] == pytest.approx(3.0)  # 31 December
    assert np.isnan(grid[364, 1])  # the shorter run is padded, not stretched
    assert np.isnan(grid[1:31]).all()

    noon = sweep_grid(runs, 12, lambda result: result)
    assert list(noon[0]) == [9.0, 9.0]
    assert np.isnan(noon[1:]).all()


def test_sweep_grid_of_no_run_is_an_empty_grid():
    """A cancelled sweep draws nothing rather than a year of zeros."""
    grid = sweep_grid({}, 0, lambda result: result)
    assert grid.shape == (DAY_COUNT, 0)


# -- the curves -------------------------------------------------------------
def test_daily_curves_are_the_percentiles_of_each_days_years():
    grid = np.full((DAY_COUNT, 2), np.nan)
    grid[0] = [1.0, 3.0]
    curves = daily_curves(DOWNTIME_METRIC, "Full project", grid, "the test record")
    assert curves.metric == DOWNTIME_METRIC
    assert curves.label == "Full project"
    assert curves.source == "the test record"
    assert curves.levels == DAILY_PERCENTILES
    assert curves.unit == "h"
    assert list(curves.days) == list(np.arange(1.0, DAY_COUNT + 1.0))
    expected = np.percentile([1.0, 3.0], DAILY_PERCENTILES)
    np.testing.assert_allclose(curves.values[0], expected)
    assert curves.curve(50.0)[0] == pytest.approx(2.0)
    assert curves.maximum() == pytest.approx(2.8)
    # A day no year covered is left out of every curve, not drawn as a zero.
    assert np.isnan(curves.values[1:]).all()


def test_daily_curves_of_one_year_put_every_percentile_on_that_year():
    grid = np.full((DAY_COUNT, 1), np.nan)
    grid[0] = 5.0
    curves = daily_curves(WORKABILITY_METRIC, "Export cable", grid, "the record")
    assert curves.unit == "%"
    # One year gives one value per day: the six curves sit on top of each other.
    for level in DAILY_PERCENTILES:
        assert curves.curve(level)[0] == pytest.approx(5.0)


def test_daily_curves_refuse_a_grid_that_is_not_a_year():
    with pytest.raises(ValueError):
        daily_curves(DOWNTIME_METRIC, "x", np.zeros(DAY_COUNT), "y")
    with pytest.raises(ValueError):
        daily_curves(DOWNTIME_METRIC, "x", np.zeros((DAY_COUNT - 1, 2)), "y")


# -- the points a month -----------------------------------------------------
def test_monthly_points_percentiles_every_point_of_its_month():
    """A ``(12, n)`` grid of one percentile per sampled day, NaN where empty."""
    grid = np.full((DAY_COUNT, 2), np.nan)
    # The first day of January works in one year out of two, its 11th in both.
    day_one = month_points(3)[0][0]
    grid[day_one - 1] = [0.0, 100.0]
    grid[points_of_year(3)[1] - 1] = [40.0, 60.0]

    values = monthly_points(grid, 50.0, 3)
    assert values.shape == (12, 3)
    assert values[0, 0] == pytest.approx(50.0)  # the two years' median
    assert values[0, 1] == pytest.approx(50.0)
    # A point no year covered has no answer, and is not smoothed into a zero.
    assert np.isnan(values[0, 2])
    assert np.isnan(values[1:]).all()

    # Another percentile of the same point is another number, not another run.
    top = monthly_points(grid, 90.0, 3)
    assert top[0, 0] == pytest.approx(90.0)
    assert top[0, 0] > values[0, 0]

    # A coarser resolution reads fewer days, and the first of each month stays.
    assert monthly_points(grid, 50.0, 1).shape == (12, 1)
    assert monthly_points(grid, 50.0, 1)[0, 0] == pytest.approx(50.0)


def test_daily_curves_of_a_fixed_number_of_points_a_month_keep_only_those_days():
    """The graph and the monthly table describe the same days, and no others."""
    grid = np.ones((DAY_COUNT, 1))
    curves = daily_curves(
        DOWNTIME_METRIC, "Full project", grid, "the test record", points_per_month=3
    )
    assert curves.points_per_month == 3
    assert curves.points == points_of_year(3)
    assert len(curves.points) == 36
    # The x axis of the graph is those days, and every point carries a value.
    x, y = curves.drawn(50.0)
    np.testing.assert_allclose(x, np.asarray(points_of_year(3)) - 1.0)
    np.testing.assert_allclose(y, np.ones(36))
    # Every other day of the year has no point at all.
    assert np.isfinite(curves.curve(50.0)[0])  # 1 January is a point
    assert np.isnan(curves.curve(50.0)[1])  # 2 January is not

    # Without a resolution the graph draws every one of the 365 days.
    whole = daily_curves(DOWNTIME_METRIC, "Full project", grid, "the record")
    assert whole.points_per_month is None
    assert len(whole.points) == DAY_COUNT
    assert np.isfinite(whole.curve(50.0)).all()


# -- the curves in a project file -------------------------------------------
def test_the_curves_round_trip_through_their_own_json():
    """What a file keeps is the picture itself: the points and their six numbers."""
    grid = np.full((DAY_COUNT, 2), np.nan)
    grid[0] = [1.0, 3.0]  # 1 January: a band between two years
    grid[points_of_year(3)[1] - 1] = [2.0, 2.0]  # 11 January: one shared value
    curves = daily_curves(
        DOWNTIME_METRIC, "Full project", grid, "the test record", points_per_month=3
    )

    block = curves.to_dict()
    # Only the points are written, and a point no year answered is `null` - the
    # only spelling JSON has for a missing number.
    assert block["metric"] == DOWNTIME_METRIC
    assert block["label"] == PROJECT_LABEL
    assert block["levels"] == list(DAILY_PERCENTILES)
    assert block["points_per_month"] == 3
    assert block["source"] == "the test record"
    assert len(block["values"]) == len(points_of_year(3)) == 36
    january = np.percentile([1.0, 3.0], DAILY_PERCENTILES)
    assert block["values"][0] == pytest.approx(list(january))
    # A point only the two years agree on, and a point no year answered at all.
    assert block["values"][1] == [2.0] * len(DAILY_PERCENTILES)
    assert block["values"][2] == [None] * len(DAILY_PERCENTILES)
    assert "NaN" not in json.dumps(block)

    read = DailyCurves.from_dict(json.loads(json.dumps(block)))
    assert read.metric == curves.metric
    assert read.label == curves.label
    assert read.source == curves.source
    assert read.levels == curves.levels
    assert read.points_per_month == curves.points_per_month
    assert read.points == curves.points
    # Every point that had an answer comes back, digit for digit, and the days
    # between the points stay empty - the graph draws the same 36 points.
    drawn = np.asarray([day - 1 for day in curves.points])
    np.testing.assert_allclose(read.values[drawn], curves.values[drawn], equal_nan=True)
    assert np.isnan(read.values[1, 0])  # 2 January is not a point
    np.testing.assert_allclose(read.drawn(50.0)[1], curves.drawn(50.0)[1])
    assert read.maximum() == pytest.approx(curves.maximum())
    assert read.unit == curves.unit


def test_the_whole_year_round_trips_without_a_resolution():
    """``points_per_month = None`` is every day of the model's year, and no fewer."""
    curves = daily_curves(
        WORKABILITY_METRIC, "Export cable", np.full((DAY_COUNT, 1), 40.0), "the record"
    )
    block = curves.to_dict()
    assert block["points_per_month"] is None
    assert len(block["values"]) == DAY_COUNT
    read = DailyCurves.from_dict(block)
    assert read.points_per_month is None
    assert read.points == tuple(range(1, DAY_COUNT + 1))
    for level in DAILY_PERCENTILES:
        assert read.curve(level)[0] == pytest.approx(40.0)
        assert read.curve(level)[-1] == pytest.approx(40.0)


@pytest.mark.parametrize(
    "damage",
    [
        pytest.param(
            lambda block: block.update(metric="Pressure (hPa)"), id="unknown metric"
        ),
        pytest.param(
            lambda block: block.update(levels=[25.0, 50.0]), id="other levels"
        ),
        pytest.param(
            lambda block: block.update(points_per_month=0), id="no resolution"
        ),
        pytest.param(
            lambda block: block.update(points_per_month=99), id="wide resolution"
        ),
        pytest.param(lambda block: block["values"].pop(), id="a point short"),
        pytest.param(
            lambda block: block["values"][3].pop(), id="a level short on one point"
        ),
        pytest.param(
            lambda block: block["values"][3].__setitem__(0, "two"),
            id="a word for a number",
        ),
        pytest.param(lambda block: block.pop("values"), id="no values"),
    ],
)
def test_curves_that_are_not_drawable_are_refused(damage):
    """A file's curves are read whole or not at all: half a curve joins two months."""
    grid = np.ones((DAY_COUNT, 1))
    block = daily_curves(
        DOWNTIME_METRIC, "Full project", grid, "the record", points_per_month=3
    ).to_dict()
    damage(block)
    with pytest.raises(ValueError):
        DailyCurves.from_dict(block)


def test_curves_that_are_not_an_object_are_refused():
    for block in (None, [], "curves", 3):
        with pytest.raises(ValueError):
            DailyCurves.from_dict(block)
