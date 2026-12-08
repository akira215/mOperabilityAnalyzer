"""Exceedance tables: how each month's samples spread over value ranges.

A cell answers one question: *what share of this month's samples falls in this
range?* The ranges are consecutive bands of a per-variable step (0.25 m for Hs,
0.5 m/s for wind and current, editable in the tab) starting at 0 - ``0-0.25``,
``0.25-0.5``, ... - up to the band that holds the observed maximum. The twelve month
columns are relative to that month's own samples and therefore add up to 100 %; the
``Year`` column is relative to every sample of the record, which makes it the
sample-weighted total of the month columns.

A table covers a **period of the year** (the tab's *Begin* / *End* controls):
``begin`` and ``end`` name a day of the year - ``(month, day)``, no year - and only
the samples whose own date lies between them are counted. The comparison is a
month/day one, so a period narrower than the year mixes the same days of **every
year** of the record, and a whole year (the default) is the record as it is.

A sample sitting exactly on a boundary belongs to the upper band (0.25 is in
``0.25-0.5``), the usual histogram convention; only the last band is closed on both
ends, so the maximum is counted. Values below 0 (dirty data) land in the first band
rather than disappearing, so a month still adds up to 100 %. Samples without a value
(NaN, e.g. a blank cell in the source file) enter neither the numerator nor the
denominator; they are counted as ``ignored`` so the caller can say so. Samples whose
timestamp cannot be read (NaT) belong to no month and only weigh on the year column.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from ..models.metocean import MetoceanSeries

#: Variables offered by the analysis tab, in display order:
#: (series attribute, label, unit, default band width).
EXCEEDANCE_FIELDS: tuple[tuple[str, str, str, float], ...] = (
    ("hs", "Hs", "m", 0.25),
    ("wind_speed", "Windspeed", "m/s", 0.5),
    ("current_speed", "Current", "m/s", 0.5),
)

_FIELDS = {name: (label, unit, step) for name, label, unit, step in EXCEEDANCE_FIELDS}

#: Month names indexed by ``month - 1`` (``month`` is 1..12).
MONTH_NAMES: tuple[str, ...] = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

#: Header of the column holding every sample of the record.
YEAR_HEADER = "Year"

#: A day of the year without a year: ``(month, day)``, the way the two period
#: controls of the exceedance tab hold it.
DayOfYear = tuple[int, int]

#: The period a table covers when nobody narrowed it: 1 January to 31 December.
FULL_YEAR_BEGIN: DayOfYear = (1, 1)
FULL_YEAR_END: DayOfYear = (12, 31)

#: Longest day of each month, February by its leap length: the period controls
#: offer the 29th, because a record spanning several years contains that day too.
_DAYS_IN_MONTH: tuple[int, ...] = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def day_label(day: DayOfYear) -> str:
    """``"1 March"`` - one day of the year as the tables and the graph write it."""
    return f"{day[1]} {MONTH_NAMES[day[0] - 1]}"


def period_label(begin: DayOfYear, end: DayOfYear) -> str:
    """``"1 March to 15 May"`` - the period, for a title or a tooltip.

    A one-day period names that day once (``"15 March"``), since repeating it
    would read like a mistake.
    """
    if (begin[0], begin[1]) == (end[0], end[1]):
        return day_label(begin)
    return f"{day_label(begin)} to {day_label(end)}"


def day_slug(day: DayOfYear) -> str:
    """``"15Jan"`` - a day of the year spelled for a file name (no space, ASCII)."""
    return f"{day[1]}{MONTH_NAMES[day[0] - 1][:3]}"


def period_slug(begin: DayOfYear, end: DayOfYear) -> str:
    """``"1Jan-31Dec"`` - a period spelled for a file name, both ends included.

    The three-letter month keeps the name readable and free of spaces, so a folder
    of exports sorts by day rather than by whatever the file dialog appended.
    """
    if (begin[0], begin[1]) == (end[0], end[1]):
        return day_slug(begin)
    return f"{day_slug(begin)}-{day_slug(end)}"


def day_key(month: int, day: int) -> int:
    """``month * 100 + day`` - one integer that orders the days of a year.

    Comparing two days of the year therefore needs no year at all: 3 March (``303``)
    lies before 2 April (``402``) whatever year the samples come from, and 29
    February (``229``) sorts exactly where it belongs.
    """
    return int(month) * 100 + int(day)


def _checked_day(day, label: str) -> DayOfYear:
    """``day`` as an integer ``(month, day)`` pair, else ``ValueError``."""
    try:
        month, number = int(day[0]), int(day[1])
    except (TypeError, IndexError, ValueError):
        raise ValueError(
            f"The period {label} is not a (month, day) pair: {day!r}."
        ) from None
    if not 1 <= month <= len(MONTH_NAMES) or not 1 <= number <= _DAYS_IN_MONTH[
        month - 1
    ]:
        raise ValueError(
            f"The period {label} is not a day of the year: month {month}, day {number}."
        )
    return month, number


def checked_period(begin, end) -> tuple[DayOfYear, DayOfYear]:
    """``(begin, end)`` as two days of the year, refused when they cannot form a period.

    Raises ``ValueError`` for a day that does not exist (a 30 February, month 0) and
    for an order that runs backwards - the tab keeps the two ends in order itself,
    so this only guards the analysis against a caller that does not.
    """
    first = _checked_day(begin, "begin")
    last = _checked_day(end, "end")
    if day_key(*first) > day_key(*last):
        raise ValueError(
            f"The period ends before it begins ({period_label(first, last)})."
        )
    return first, last


def period_mask(
    timestamps,
    begin: DayOfYear = FULL_YEAR_BEGIN,
    end: DayOfYear = FULL_YEAR_END,
) -> np.ndarray:
    """Which samples fall on a day between ``begin`` and ``end`` of their own year.

    Both ends are inclusive, so ``(3, 15)`` to ``(3, 15)`` is exactly one day of
    every year of the record. A timestamp that cannot be read (NaT) has no date and
    belongs to no period: its month reads NaN, which compares False with both
    bounds, so it is simply left out.
    """
    first, last = checked_period(begin, end)
    keys = (
        np.asarray(timestamps.month, dtype=float) * 100.0
        + np.asarray(timestamps.day, dtype=float)
    )
    return (keys >= day_key(*first)) & (keys <= day_key(*last))


def field_spec(field_name: str) -> tuple[str, str, float]:
    """``(label, unit, default step)`` of an analysable variable.

    Raises ``ValueError`` for a field without an exceedance definition (e.g. Tp).
    """
    try:
        return _FIELDS[field_name]
    except KeyError:
        offered = ", ".join(_FIELDS)
        raise ValueError(
            f"No exceedance analysis is defined for '{field_name}' "
            f"(available: {offered})."
        ) from None


def available_fields(series: Optional[MetoceanSeries]) -> list[str]:
    """Analysable attributes that ``series`` actually carries, in tab order."""
    if series is None:
        return []
    return [
        name
        for name, _label, _unit, _step in EXCEEDANCE_FIELDS
        if getattr(series, name) is not None
    ]


def range_edges(maximum: float, step: float) -> np.ndarray:
    """Band boundaries ``0, step, 2*step, ...`` up to the first one above ``maximum``.

    The top edge always lies strictly above the observed maximum, so the last band
    holds it and the labels read naturally (0-0.25, 0.25-0.5, ...). Rounding to six
    decimals keeps binary-float noise (``0.05 * 3 == 0.15000000000000002``) out of
    the displayed values.
    """
    if not np.isfinite(maximum) or maximum < 0 or not np.isfinite(step) or step <= 0:
        return np.zeros(0)
    # The epsilon keeps 15 / 0.05 (299.99999999999994) on the intended whole step.
    bands = int(np.floor(maximum / step + 1e-9)) + 1
    return np.round(np.arange(bands + 1) * step, 6)


def range_labels(edges) -> tuple[str, ...]:
    """``("0-0.25", "0.25-0.5", ...)`` - one label per band."""
    edges = np.asarray(edges, dtype=float)
    return tuple(f"{low:g}-{high:g}" for low, high in zip(edges[:-1], edges[1:]))



def band_indices(values, edges) -> np.ndarray:
    """Index of the band each value falls in (a value on a boundary goes up).

    Values below the first edge and above the last one are clamped into the first /
    last band, so a caller can count every finite sample.
    """
    edges = np.asarray(edges, dtype=float)
    if edges.size < 2:
        return np.zeros(0, dtype=int)
    index = np.searchsorted(edges, np.asarray(values, dtype=float), side="right") - 1
    return np.clip(index, 0, edges.size - 2)


def band_percentages(values, edges) -> np.ndarray:
    """Percentage of ``values`` in each band.

    Samples that are not finite are dropped first, so the percentages of one call
    always add up to 100 (or to 0 when there is no sample at all).
    """
    edges = np.asarray(edges, dtype=float)
    bands = max(edges.size - 1, 0)
    if bands == 0:
        return np.zeros(0)
    samples = np.asarray(values, dtype=float).ravel()
    samples = samples[np.isfinite(samples)]
    if samples.size == 0:
        return np.zeros(bands)
    counts = np.bincount(band_indices(samples, edges), minlength=bands)
    return 100.0 * counts[:bands] / samples.size


def exceeding_percentages(percentages) -> np.ndarray:
    """Cumulative share at or above the lower bound of each band.

    A range table says how much of a population is *inside* each band; an
    exceedance curve says how much is *at or above* its lower bound, which is that
    band plus every band above it - hence a cumulative sum taken from the top band
    down. The result keeps the shape of the input, and a row of NaNs (a month
    without a single sample) stays NaN, because NaN propagates through the sum.
    """
    values = np.asarray(percentages, dtype=float)
    return np.cumsum(values[..., ::-1], axis=-1)[..., ::-1].copy()


@dataclass(frozen=True)
class MonthlyExceedance:
    """Band percentages of one variable: a column per month, then the year."""

    field_name: str
    label: str
    unit: str
    step: float
    edges: np.ndarray  # band boundaries, one more than the number of bands
    labels: tuple[str, ...]  # "0-0.25", "0.25-0.5", ... one per band
    percentages: np.ndarray  # (12, bands) % of the month's samples; NaN = no data
    year_percentages: np.ndarray  # (bands,) % of every sample of the record
    month_counts: np.ndarray  # (12,) samples each month contributes
    sample_count: int  # samples the year column is relative to
    ignored: int  # samples inside the period without a value
    maximum: float  # largest observed value (0.0 when there is no sample)
    begin: DayOfYear = FULL_YEAR_BEGIN  # first day the table covers
    end: DayOfYear = FULL_YEAR_END  # last day it covers, both in every year

    @property
    def band_count(self) -> int:
        """Number of ranges, i.e. the number of table rows."""
        return int(self.year_percentages.size)

    @property
    def thresholds(self) -> np.ndarray:
        """Lower bound of every band: the x values of the exceedance curves."""
        return np.asarray(self.edges[:-1], dtype=float)

    @property
    def is_full_year(self) -> bool:
        """True while the table covers the whole calendar year."""
        return (self.begin, self.end) == (FULL_YEAR_BEGIN, FULL_YEAR_END)

    @property
    def period_label(self) -> str:
        """``"1 March to 15 May"`` - the days the table covers, every year."""
        return period_label(self.begin, self.end)

    @property
    def period_count(self) -> int:
        """Samples dated inside the period, with or without a value."""
        return self.sample_count + self.ignored

    def month_exceedance(self) -> np.ndarray:
        """``(12, bands)`` share of each month's samples at or above each lower bound.

        Row ``month - 1`` holds that month's own samples, so every row goes from (a
        value close to) 100 % at 0 down to the share of the top band. A month without
        samples gives a row of NaN, which callers must skip instead of plotting 0 %.
        """
        return exceeding_percentages(self.percentages)

    def year_exceedance(self) -> np.ndarray:
        """``(bands,)`` share of every sample of the record at or above each bound."""
        return exceeding_percentages(self.year_percentages)

    @property
    def months_with_samples(self) -> int:
        """How many of the twelve months contribute at least one sample."""
        return int(np.count_nonzero(self.month_counts))

    def summary(self) -> str:
        """One line: the period, the sample count, the maximum and the bands."""
        if self.is_full_year:
            period = ""
        elif self.begin == self.end:
            period = f" on {day_label(self.begin)} of every year"
        else:
            period = f" from {self.period_label} of every year"
        if self.sample_count == 0:
            text = f"{self.label}: no valid samples{period}."
        else:
            text = (
                f"{self.label}: {self.sample_count:,} sample(s){period} in "
                f"{self.months_with_samples} month(s), maximum "
                f"{self.maximum:.2f} {self.unit}, ranges of {self.step:g} "
                f"{self.unit} from {self.edges[0]:g} to {self.edges[-1]:g}. "
                f"Each month column is relative to that month's samples, "
                f"{YEAR_HEADER} to all of them."
            )
        if self.ignored:
            text += f" {self.ignored:,} sample(s) without a value ignored."
        return text


def monthly_exceedance(
    series: MetoceanSeries,
    field_name: str,
    step: Optional[float] = None,
    begin: Optional[DayOfYear] = None,
    end: Optional[DayOfYear] = None,
) -> MonthlyExceedance:
    """Range table of ``field_name``: one column per month plus the year.

    ``step`` is the width of the ranges and defaults to the variable's own step
    (0.25 m for Hs, 0.5 m/s for wind and current). ``begin`` / ``end`` name the two
    days of the year the table covers - ``(1, 1)`` to ``(12, 31)`` by default, the
    whole year: only the samples whose own date lies between them are counted, so a
    narrower period mixes the same days of every year of the record. Raises
    ``ValueError`` when the variable is not analysable, not present in the series,
    when ``step`` is not a positive number, or when the period is not a pair of days
    in order.
    """
    label, unit, default_step = field_spec(field_name)
    values = getattr(series, field_name, None)
    if values is None:
        raise ValueError(f"{label} is not available in this file.")
    step = default_step if step is None else float(step)
    if not np.isfinite(step) or step <= 0:
        raise ValueError(f"The range step must be a positive number, got {step:g}.")
    begin, end = checked_period(
        FULL_YEAR_BEGIN if begin is None else begin,
        FULL_YEAR_END if end is None else end,
    )

    samples = np.asarray(values, dtype=float)
    # Only the samples dated inside the period take part (a timestamp that could
    # not be read has no date, so the mask drops it).
    inside = period_mask(series.timestamps, begin, end)
    samples = samples[inside]
    valid = np.isfinite(samples)
    chosen = samples[valid]
    # Every sample left is dated, so the month reads a whole number.
    months = np.asarray(series.timestamps.month)[inside][valid].astype(np.int64)
    ignored = int(samples.size - chosen.size)
    maximum = float(chosen.max()) if chosen.size else 0.0
    edges = range_edges(maximum, step) if chosen.size else np.zeros(0)
    bands = max(edges.size - 1, 0)

    percentages = np.full((len(MONTH_NAMES), bands), np.nan)
    year_percentages = np.zeros(bands)
    month_counts = np.zeros(len(MONTH_NAMES), dtype=int)
    if bands:
        index = band_indices(chosen, edges)
        counts = np.zeros((len(MONTH_NAMES), bands), dtype=np.int64)
        np.add.at(counts, (months - 1, index), 1)
        month_counts = counts.sum(axis=1)
        filled = month_counts > 0
        percentages[filled] = 100.0 * counts[filled] / month_counts[filled, None]
        year_counts = np.bincount(index, minlength=bands)[:bands]
        year_percentages = 100.0 * year_counts / chosen.size

    return MonthlyExceedance(
        field_name=field_name,
        label=label,
        unit=unit,
        step=step,
        edges=edges,
        labels=range_labels(edges),
        percentages=percentages,
        year_percentages=year_percentages,
        month_counts=month_counts,
        sample_count=int(chosen.size),
        ignored=ignored,
        maximum=maximum,
        begin=begin,
        end=end,
    )


def exceedance_frame(table: MonthlyExceedance) -> pd.DataFrame:
    """The range table as a DataFrame, ready to be written as a CSV file.

    One row per range: its two bounds, then a column per month under its full name
    (the tab shortens them to *Jan*, *Feb*, ... to fit) and the year total. The
    percentages keep the two decimals the table shows, and a month without a single
    sample stays empty rather than *-*, so every percentage column keeps a numeric
    type and can be summed straight away.
    """
    caption = f"{table.label} ({table.unit})"
    columns: dict[str, np.ndarray] = {
        f"{caption} lower": np.asarray(table.edges[:-1], dtype=float),
        f"{caption} upper": np.asarray(table.edges[1:], dtype=float),
    }
    for index, name in enumerate(MONTH_NAMES):
        columns[name] = np.round(table.percentages[index], 2)
    columns[YEAR_HEADER] = np.round(table.year_percentages, 2)
    return pd.DataFrame(columns)
