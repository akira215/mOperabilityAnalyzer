"""Daily curves of the downtime tab: one value per point, six percentiles.

The monthly analysis of the downtime tab reports one number per point of a month.
This module answers the finer question those numbers raise - *what does a single
day look like, and how much does it differ from year to year?* - for the three
quantities the tab reports, and always as the P25, P50, P60, P70, P80 and P90 of
the values one day collected:

* **Downtime (h)** is the model's own answer, so it comes from the runs of the
  tab's sweep (:func:`sweep_grid`): the run of one hour is picked out of every
  day of the year, and a day's percentiles are those of its simulated years. A
  censored year is ``NaN`` and is left out, exactly as the table leaves it out.
* **Window waiting (h)** and **Workability (%)** are the record's own answer
  (:func:`record_grid`): for every calendar day the hindcast holds, the mean
  number of hours the operation had to wait for a workable window, or the share
  of that day's samples on which it could work, and a day's percentiles are
  those of the years of the record. They are the daily form of the monthly
  analysis' two hindcast columns, measured on the hindcast rather than on a
  simulated year, because the model reports no daily resolution.

The days themselves are chosen by :func:`month_points`: every month is cut into
equal parts and the first day of each part stands for it, so the graph and the
table above it describe the same points - three a month are thirty-six a year,
and ``None`` draws all 365.

Both grids are ``(day, year)`` arrays: one row per day of the model's year - the
365 the core simulates, so 29 February is left out - and one column per year that
supplied a value, ``NaN`` where a year supplied nothing. Keeping the years apart
is the whole point: a percentile of a day needs more than one number, and
averaging a day over the years first would leave the six curves on top of each
other.

The curves themselves travel in a project file (:meth:`DailyCurves.to_dict`), as
the points they are drawn on and one row of six numbers per point, so a reopened
project draws the picture it was saved with while the grids stay behind.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .linked import (
    MAX_POINTS_PER_MONTH,
    MIN_POINTS_PER_MONTH,
    MONTH_LENGTHS,
    MONTH_NAMES,
)

#: The percentiles the daily graph draws, in the order it lists them.
DAILY_PERCENTILES: tuple[float, ...] = (25.0, 50.0, 60.0, 70.0, 80.0, 90.0)

#: What the graph can describe: the model's downtime, or the record's own two
#: diagnostics - the same two the monthly analysis' last columns report.
DOWNTIME_METRIC = "Downtime (h)"
WAITING_METRIC = "Window waiting (h)"
WORKABILITY_METRIC = "Workability (%)"

#: The metrics in the order the graph offers them, each with its unit.
METRICS: tuple[str, ...] = (DOWNTIME_METRIC, WAITING_METRIC, WORKABILITY_METRIC)
UNITS: dict[str, str] = {
    DOWNTIME_METRIC: "h",
    WAITING_METRIC: "h",
    WORKABILITY_METRIC: "%",
}

#: The two metrics measured on the hindcast; the third one needs a run.
RECORD_METRICS: tuple[str, ...] = (WAITING_METRIC, WORKABILITY_METRIC)

#: The scope that covers every task at once, ahead of the tasks in the picker.
PROJECT_LABEL = "Full project"

#: Days of the model's year: the 365 the core simulates (no 29 February).
DAY_COUNT = 365

#: Day of the year (1 = 1 January) of the first day of each month.
MONTH_FIRST_DAYS: tuple[int, ...] = tuple(
    1 + sum(MONTH_LENGTHS[:number]) for number in range(len(MONTH_LENGTHS))
)

#: Day of the year (1 = 1 January) of the last day of each month.
MONTH_LAST_DAYS: tuple[int, ...] = tuple(
    sum(MONTH_LENGTHS[: number + 1]) for number in range(len(MONTH_LENGTHS))
)


def percentile_label(level: float) -> str:
    """``50.0`` -> ``"P50"``: a percentile the way the tab's summary names it."""
    return f"P{level:g}"


def month_points(points_per_month: int) -> tuple[tuple[int, ...], ...]:
    """``((1, 11, 21), (1, 10, 19), ...)``: the days each month is sampled on.

    The month is cut into ``points_per_month`` equal parts and the **first day of
    each part** is the point that stands for it - the rule the start-date sweep
    follows for the hours of a day (:func:`~app.analysis.linked.sweep_hours`), so
    three points a month are the 1st, 11th and 21st of a 31-day month and the
    1st, 10th and 19th of February. Twelve tuples, January first, each of
    ``points_per_month`` days. Raises :class:`ValueError` outside
    :data:`~app.analysis.linked.MIN_POINTS_PER_MONTH` ... its ``MAX``.
    """
    count = int(points_per_month)
    if not MIN_POINTS_PER_MONTH <= count <= MAX_POINTS_PER_MONTH:
        raise ValueError(
            f"points_per_month must be {MIN_POINTS_PER_MONTH} ... "
            f"{MAX_POINTS_PER_MONTH}, got {points_per_month}"
        )
    return tuple(
        tuple(1 + part * length // count for part in range(count))
        for length in MONTH_LENGTHS
    )


def points_of_year(points_per_month: int) -> tuple[int, ...]:
    """The days of the model's year (1 ... 365) a monthly analysis samples.

    The twelve tuples of :func:`month_points` counted as days of the year, in
    calendar order: three points a month are 36 days, two are 24, and the first
    day of the year is always one of them.
    """
    return tuple(
        MONTH_FIRST_DAYS[number - 1] + day - 1
        for number, days in enumerate(month_points(points_per_month), start=1)
        for day in days
    )


def month_ticks() -> tuple[tuple[str, int], ...]:
    """``(("January", 31), ("February", 59), ...)``: each month and its last day.

    What the daily graph's x axis is built from: one band per month, so the axis
    names the twelve months instead of printing 365 day numbers, and the grid
    line between two bands is where a month ends.
    """
    return tuple(zip(MONTH_NAMES, MONTH_LAST_DAYS))


def day_number(month: int, day: int) -> int:
    """The day of the model's year (1 ... 365) of a ``(month, day)``.

    ``0`` for 29 February: the core simulates a non-leap year, so that day has no
    answer and no place on the axis.
    """
    month, day = int(month), int(day)
    if not 1 <= month <= len(MONTH_LENGTHS):
        raise ValueError(f"month must be 1 ... 12, got {month}")
    if month == 2 and day == 29:
        return 0
    if not 1 <= day <= MONTH_LENGTHS[month - 1]:
        raise ValueError(
            f"day must be 1 ... {MONTH_LENGTHS[month - 1]} for month {month}, "
            f"got {day}"
        )
    return MONTH_FIRST_DAYS[month - 1] + day - 1


def calendar_days(timestamps) -> np.ndarray:
    """The day of the model's year (1 ... 365) of each timestamp, ``0`` on 29 February.

    The hindcast can span several years, and 29 February is dropped rather than
    folded into 28 February: the model's year has no leap day, so the percentile
    of a day must not mix the two.
    """
    stamps = pd.DatetimeIndex(timestamps)
    months = np.asarray(stamps.month, dtype=np.int64)
    days = np.asarray(stamps.day, dtype=np.int64)
    first_days = np.asarray(MONTH_FIRST_DAYS, dtype=np.int64)
    numbers = first_days[months - 1] + days - 1
    return np.where((months == 2) & (days == 29), 0, numbers)


def calendar_year_codes(timestamps, keep=None) -> tuple[np.ndarray, int]:
    """``(code per sample, number of years)``: which year of the record a sample is in.

    ``keep`` selects the samples to code (a boolean per timestamp). The codes
    count the distinct calendar years in order - 0 for the oldest - so the grid's
    columns are the years the record actually holds, and a year the file never
    covered takes no column.
    """
    years = np.asarray(pd.DatetimeIndex(timestamps).year, dtype=np.int64)
    if keep is not None:
        years = years[np.asarray(keep, dtype=bool)]
    if years.size == 0:
        return np.zeros(0, dtype=np.int64), 0
    distinct = np.unique(years)
    return np.searchsorted(distinct, years), int(distinct.size)


def waiting_steps(workable) -> np.ndarray:
    """Steps since the operation last could work, ``0`` on a step where it can.

    The same quantity the model accumulates while it walks an operation (the
    ``waiting`` of the core's loop) and the monthly analysis averages per day: a
    run of unworkable steps counts 1, 2, 3, ... and a workable step puts it back
    to 0. A record that starts unworkable counts from the first sample, as the
    model does.
    """
    mask = np.asarray(workable, dtype=bool)
    index = np.arange(mask.size, dtype=np.int64)
    last = np.maximum.accumulate(np.where(mask, index, -1))
    return np.where(mask, 0, index - last)


def record_grid(
    workable, timestamps, metric: str, step_hours: float = 1.0
) -> np.ndarray:
    """The record's own ``(day, year)`` grid of ``metric``: one value per day and year.

    ``workable`` is one boolean per sample - a task's own mask, or the mask of
    every task at once for the whole project - and ``timestamps`` the record it
    belongs to. The workability of a day is the share of its samples that could
    work, in percent; its waiting time is the mean of :func:`waiting_steps` over
    those samples, in hours (``step_hours`` is the length of one sample). The two
    sums are one flat ``np.bincount`` over ``day * years + year``, so a 20-year
    hourly record costs a single pass. A day a year did not cover stays ``NaN``.
    """
    mask = np.asarray(workable, dtype=bool)
    if metric not in RECORD_METRICS:
        raise ValueError(f"metric must be one of {RECORD_METRICS}, got {metric!r}")
    if mask.size != len(timestamps):
        raise ValueError(
            f"workable has {mask.size} sample(s) but the record has {len(timestamps)}"
        )
    days = calendar_days(timestamps)
    keep = days > 0  # 29 February: the model's year has no such day
    codes, n_years = calendar_year_codes(timestamps, keep)
    if n_years == 0:
        return np.full((DAY_COUNT, 0), np.nan)
    if metric == WORKABILITY_METRIC:
        values = mask[keep].astype(float) * 100.0
    else:
        values = waiting_steps(mask)[keep].astype(float) * float(step_hours)
    slot = (days[keep] - 1) * n_years + codes
    size = DAY_COUNT * n_years
    sums = np.bincount(slot, weights=values, minlength=size)
    counts = np.bincount(slot, minlength=size)
    grid = np.full(size, np.nan)
    np.divide(sums, counts, out=grid, where=counts > 0)
    return grid.reshape(DAY_COUNT, n_years)


def sweep_grid(runs, hour: int, samples) -> np.ndarray:
    """The ``(day, year)`` grid of the sweep's runs of ``hour``: one column per year.

    ``runs`` maps ``(month, day, hour)`` to one run of the tab's sweep and
    ``samples`` turns a run into the array to describe (one value per simulated
    year, ``NaN`` for a censored one) - which curve to take is the caller's
    choice, so the same helper describes the total downtime, the project's
    duration and a task's own downtime. A day the sweep did not compute (a
    cancelled sweep) stays ``NaN``, and a run shorter than the widest one is
    padded with ``NaN``.
    """
    hour = int(hour)
    rows = [
        (int(month), int(day), np.asarray(samples(result), dtype=float).ravel())
        for (month, day, run_hour), result in runs.items()
        if int(run_hour) == hour
    ]
    width = max((row.size for _month, _day, row in rows), default=0)
    grid = np.full((DAY_COUNT, width), np.nan)
    for month, day, row in rows:
        grid[day_number(month, day) - 1, : row.size] = row
    return grid


@dataclass(frozen=True)
class DailyCurves:
    """Percentile curves of one metric, one point per day of the year (or per point).

    ``points`` is where the curves are drawn: every day of the model's year when
    ``points_per_month`` is ``None``, or the days of
    :func:`points_of_year` when the analysis reports a fixed number of points a
    month - the same points, in the same order, as the monthly table above it.
    """

    metric: str
    label: str
    levels: tuple[float, ...]
    values: np.ndarray  # (365, len(levels)): NaN where no day had a value
    source: str  # one phrase: where the numbers come from, for the window's hint
    #: Days a month the curves sample, or ``None`` for every day of the year.
    points_per_month: int | None = None
    #: The days of the year (1 ... 365) the curves carry a point on.
    points: tuple[int, ...] = ()

    @property
    def unit(self) -> str:
        """``"h"`` or ``"%"``: the unit of the metric."""
        return UNITS.get(self.metric, "")

    @property
    def days(self) -> np.ndarray:
        """The x axis: day 1 ... 365 of the model's year."""
        return np.arange(1, DAY_COUNT + 1, dtype=float)

    def curve(self, level: float) -> np.ndarray:
        """The values of one percentile, in the order of the days."""
        return np.asarray(self.values[:, self.levels.index(float(level))], dtype=float)

    def drawn(self, level: float) -> tuple[np.ndarray, np.ndarray]:
        """``(x, y)`` of one percentile, one pair per point that has an answer.

        The days a point had no answer for are left out rather than drawn as a
        zero, which is what the graph's ``QLineSeries`` needs.
        """
        x = np.asarray([day - 1 for day in self.points], dtype=float)
        y = self.curve(level)[x.astype(int)] if x.size else x
        keep = np.isfinite(y)
        return x[keep], y[keep]

    def maximum(self) -> float:
        """The largest finite value of any curve (``0`` when there is none)."""
        finite = np.asarray(self.values, dtype=float)
        finite = finite[np.isfinite(finite)]
        return float(finite.max()) if finite.size else 0.0

    # -- the file ------------------------------------------------------------

    def to_dict(self) -> dict:
        """The curves as plain JSON - the shape :meth:`from_dict` reads back.

        Written are the points the curves are drawn on and one row of
        ``len(levels)`` numbers per point; the rest of the year is empty by
        construction, since ``points_per_month`` names the same days the monthly
        table reports. A point no year answered stays ``null``, the only spelling
        JSON has for a missing number - the same rule the monthly analysis
        follows, so one strict reader opens both. This is what lets *Show graph*
        open on a reopened project: the six percentiles of a point need the
        ``(day, year)`` grids, and the grids stay behind.
        """
        return {
            "metric": self.metric,
            "label": self.label,
            "levels": [float(level) for level in self.levels],
            "points_per_month": self.points_per_month,
            "source": self.source,
            "values": [
                [
                    float(value) if np.isfinite(value) else None
                    for value in self.values[day - 1]
                ]
                for day in self.points
            ],
        }

    @classmethod
    def from_dict(cls, data) -> "DailyCurves":
        """Read the curves :meth:`to_dict` wrote, or raise :class:`ValueError`.

        What a project file carries has to be drawable exactly as it stands: the
        six levels the window has a series for, the metric its y axis is titled
        with, and one row of six numbers per point of the resolution it records.
        Anything else is refused rather than half-drawn - a curve missing a
        point would join two days a month apart.
        """
        if not isinstance(data, dict):
            raise ValueError("the daily curves are not an object")
        metric = data.get("metric")
        if metric not in METRICS:
            raise ValueError(f"the metric must be one of {METRICS}, got {metric!r}")
        try:
            levels = tuple(float(level) for level in data["levels"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"the levels must be {DAILY_PERCENTILES}") from None
        if levels != DAILY_PERCENTILES:
            raise ValueError(f"the levels must be {DAILY_PERCENTILES}, got {levels}")
        count = data.get("points_per_month")
        if count is not None:
            try:
                count = int(count)
            except (TypeError, ValueError):
                raise ValueError(
                    f"points_per_month must be a number, got {count!r}"
                ) from None
            if not MIN_POINTS_PER_MONTH <= count <= MAX_POINTS_PER_MONTH:
                raise ValueError(
                    f"points_per_month must be {MIN_POINTS_PER_MONTH} ... "
                    f"{MAX_POINTS_PER_MONTH}, got {count}"
                )
        points = (
            tuple(range(1, DAY_COUNT + 1)) if count is None else points_of_year(count)
        )
        rows = data.get("values")
        if not isinstance(rows, list) or len(rows) != len(points):
            raise ValueError(f"the values must hold one row per point ({len(points)})")
        values = np.full((DAY_COUNT, len(levels)), np.nan)
        for row, cells in enumerate(rows):
            if not isinstance(cells, list) or len(cells) != len(levels):
                raise ValueError(f"point {points[row]} must hold {len(levels)} value(s)")
            for column, cell in enumerate(cells):
                if cell is None:
                    continue
                try:
                    values[points[row] - 1, column] = float(cell)
                except (TypeError, ValueError):
                    raise ValueError(
                        f"point {points[row]} holds {cell!r}, which is not a number"
                    ) from None
        return cls(
            metric=metric,
            label=str(data.get("label") or PROJECT_LABEL),
            levels=levels,
            values=values,
            source=str(data.get("source") or ""),
            points_per_month=count,
            points=points,
        )


def _percentile_rows(grid: np.ndarray, days, levels) -> np.ndarray:
    """``(len(days), len(levels))``: the percentiles of each chosen day's years.

    The one pass both the daily curves and the monthly analysis are made of: a
    day's row holds one value per year (``NaN`` for a year that supplied
    nothing), and the percentiles are taken across it, linearly interpolated
    between two years where a level falls in between.
    """
    values = np.full((len(days), len(levels)), np.nan)
    for row, day in enumerate(days):
        sample = np.asarray(grid[int(day)], dtype=float)
        sample = sample[np.isfinite(sample)]
        if sample.size:
            values[row] = np.percentile(sample, levels)
    return values


def monthly_points(grid: np.ndarray, level: float, points_per_month: int) -> np.ndarray:
    """``(12, points)``: the percentile of every point of the monthly analysis.

    ``grid`` is a ``(day, year)`` grid - the model's downtime or one of the
    record's own two diagnostics - and ``level`` the percentile every point
    reports (50 for P50). The twelve rows are the months, each holding the days
    of :func:`month_points` in order, so the frame and the table of the monthly
    analysis are this array flattened. ``NaN`` where no year answered the point.
    """
    points = month_points(points_per_month)
    days = [day - 1 for day in points_of_year(points_per_month)]
    values = _percentile_rows(grid, days, (float(level),))[:, 0]
    return values.reshape(len(points), len(points[0]))


def daily_curves(
    metric: str,
    label: str,
    grid: np.ndarray,
    source: str,
    levels: tuple[float, ...] = DAILY_PERCENTILES,
    points_per_month: int | None = None,
) -> DailyCurves:
    """Turn a ``(day, year)`` grid into the percentile curves of every day.

    The percentiles are taken across a day's years and linearly interpolated
    between two of them when a level falls in between; a day no year covered
    stays ``NaN`` (it is left out of the drawing rather than drawn as a zero),
    and a day only one year covered has all six curves on that single value - the
    honest answer for a one-year record.

    ``points_per_month`` narrows the curves to the points the monthly analysis
    reports (:func:`points_of_year`); ``None`` draws every one of the 365 days,
    which is what the tab shows before a number is chosen.
    """
    grid = np.asarray(grid, dtype=float)
    if grid.ndim != 2:
        raise ValueError(f"grid must be (day, year), got shape {grid.shape}")
    if grid.shape[0] != DAY_COUNT:
        raise ValueError(f"grid must hold {DAY_COUNT} days, got {grid.shape[0]}")
    levels = tuple(float(level) for level in levels)
    if points_per_month is None:
        points = tuple(range(1, DAY_COUNT + 1))
        count = None
    else:
        points = points_of_year(points_per_month)
        count = int(points_per_month)
    values = np.full((DAY_COUNT, len(levels)), np.nan)
    selected = _percentile_rows(grid, [day - 1 for day in points], levels)
    values[[day - 1 for day in points]] = selected
    return DailyCurves(
        metric=metric,
        label=label,
        levels=levels,
        values=values,
        source=source,
        points_per_month=count,
        points=points,
    )
