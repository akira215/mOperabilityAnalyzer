"""Hs-Tp joint frequency table: how the record spreads over Hs and Tp bands.

A cell answers one question: *what share of the record falls in this Hs band and
this Tp band on the same sample?* - the scatter table a metocean engineer reads
before choosing an activity's operating limits. The Hs bands are the rows and the
Tp bands the columns; both follow the exceedance tab's convention: consecutive
bands of a step starting at 0 (``0-0.25``, ``0.25-0.5``, ... for Hs) up to the
band that holds the observed maximum, a sample exactly on a boundary counting in
the upper band, and only the last band closed on both ends.

Every percentage is relative to the samples that carry **both** values, so the
cells add up to 100 % and the row totals (the *Total* column of the tab) are the
share of the period in each Hs band. Samples missing Hs or Tp enter neither the
numerators nor the denominator; they are counted as ``ignored`` so the tab can say
so.

A table covers a **period of the year** like the exceedance tab's: ``begin`` and
``end`` name a day of the year - ``(month, day)``, no year - and only the samples
whose own date lies between them are counted, so a period narrower than the year
mixes the same days of **every** year of the record.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..models.metocean import MetoceanSeries
from .exceedance import (
    FULL_YEAR_BEGIN,
    FULL_YEAR_END,
    DayOfYear,
    band_indices,
    checked_period,
    day_label,
    period_label,
    period_mask,
    range_edges,
    range_labels,
)

#: Variables the table is built from: (label, unit, default band width). Hs keeps
#: the exceedance tab's own default; a 1 s period band leaves a real hindcast with
#: a readable number of columns (the activities tab's Hs-Tp grid uses 1 s too).
HS_LABEL, HS_UNIT, HS_STEP = "Hs", "m", 0.25
TP_LABEL, TP_UNIT, TP_STEP = "Tp", "s", 1.0

#: Header of the column holding the share of the whole Hs band (right of the grid).
TOTAL_HEADER = "Total"


@dataclass(frozen=True)
class HsTpJointTable:
    """Band percentages of Hs x Tp: one row per Hs band, one column per Tp band."""

    hs_step: float
    tp_step: float
    hs_edges: np.ndarray  # row boundaries, one more than the number of rows
    tp_edges: np.ndarray  # column boundaries, one more than the number of columns
    percentages: np.ndarray  # (rows, columns) % of the joint samples in the cell
    hs_totals: np.ndarray  # (rows,) % of the joint samples in that Hs band
    tp_totals: np.ndarray  # (columns,) % of the joint samples in that Tp band
    sample_count: int  # samples carrying both Hs and Tp
    ignored: int  # samples without Hs, without Tp, or without either
    hs_maximum: float  # largest observed Hs (0.0 when there is no sample)
    tp_maximum: float  # largest observed Tp (0.0 when there is no sample)
    begin: DayOfYear = FULL_YEAR_BEGIN  # first day the table covers
    end: DayOfYear = FULL_YEAR_END  # last day it covers, both in every year

    @property
    def hs_count(self) -> int:
        """Number of Hs bands, i.e. the number of table rows."""
        return int(self.hs_totals.size)

    @property
    def tp_count(self) -> int:
        """Number of Tp bands, i.e. the number of table columns."""
        return int(self.tp_totals.size)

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
        """Samples dated inside the period, with or without both values."""
        return self.sample_count + self.ignored

    @property
    def hs_labels(self) -> tuple[str, ...]:
        """``("0-0.25", "0.25-0.5", ...)`` - one label per Hs band."""
        return range_labels(self.hs_edges)

    @property
    def tp_labels(self) -> tuple[str, ...]:
        """``("6-7", "7-8", ...)`` - one label per Tp band."""
        return range_labels(self.tp_edges)

    def summary(self) -> str:
        """One line: the period, the sample count, the maxima and the bands."""
        if self.is_full_year:
            period = ""
        elif self.begin == self.end:
            period = f" on {day_label(self.begin)} of every year"
        else:
            period = f" from {self.period_label} of every year"
        if self.sample_count == 0:
            text = f"No sample carries both {HS_LABEL} and {TP_LABEL}{period}."
        else:
            text = (
                f"{HS_LABEL}-{TP_LABEL}: {self.sample_count:,} sample(s) with both "
                f"values{period}, {HS_LABEL} maximum {self.hs_maximum:.2f} {HS_UNIT} "
                f"in rows of {self.hs_step:g} {HS_UNIT} from {self.hs_edges[0]:g} to "
                f"{self.hs_edges[-1]:g}, {TP_LABEL} maximum {self.tp_maximum:.2f} "
                f"{TP_UNIT} in columns of {self.tp_step:g} {TP_UNIT} from "
                f"{self.tp_edges[0]:g} to {self.tp_edges[-1]:g}. Every cell and the "
                f"{TOTAL_HEADER} column are relative to all of them."
            )
        if self.ignored:
            text += f" {self.ignored:,} sample(s) without both values ignored."
        return text


def _step(value: float, label: str) -> float:
    """``value`` as a usable band width, or ``ValueError`` when it is not."""
    step = float(value)
    if not np.isfinite(step) or step <= 0:
        raise ValueError(
            f"The {label} range step must be a positive number, got {step:g}."
        )
    return step


def hs_tp_table(
    series: MetoceanSeries,
    hs_step: float | None = None,
    tp_step: float | None = None,
    begin: DayOfYear | None = None,
    end: DayOfYear | None = None,
) -> HsTpJointTable:
    """Joint Hs-Tp table of ``series``: one row per Hs band, one column per Tp band.

    ``hs_step`` and ``tp_step`` are the widths of the bands and default to
    :data:`HS_STEP` (0.25 m, the exceedance tab's Hs default) and :data:`TP_STEP`
    (1 s). ``begin`` / ``end`` name the two days of the year the table covers -
    ``(1, 1)`` to ``(12, 31)`` by default, the whole year: only the samples whose
    own date lies between them are counted, so a narrower period mixes the same
    days of every year of the record. Raises ``ValueError`` when the series does not
    carry both quantities, when a step is not a positive number, or when the period
    is not a pair of days in order.
    """
    if series is None or series.hs is None or series.tp is None:
        raise ValueError(
            f"The {HS_LABEL}-{TP_LABEL} table needs both {HS_LABEL} and {TP_LABEL} "
            f"in the file."
        )
    hs_step = _step(HS_STEP if hs_step is None else hs_step, HS_LABEL)
    tp_step = _step(TP_STEP if tp_step is None else tp_step, TP_LABEL)
    begin, end = checked_period(
        FULL_YEAR_BEGIN if begin is None else begin,
        FULL_YEAR_END if end is None else end,
    )

    hs = np.asarray(series.hs, dtype=float)
    tp = np.asarray(series.tp, dtype=float)
    # Only the samples dated inside the period take part (a timestamp that could
    # not be read has no date, so the mask drops it).
    inside = period_mask(series.timestamps, begin, end)
    hs, tp = hs[inside], tp[inside]
    valid = np.isfinite(hs) & np.isfinite(tp)
    pair_hs, pair_tp = hs[valid], tp[valid]
    ignored = int(hs.size - pair_hs.size)
    hs_maximum = float(pair_hs.max()) if pair_hs.size else 0.0
    tp_maximum = float(pair_tp.max()) if pair_tp.size else 0.0
    hs_edges = range_edges(hs_maximum, hs_step) if pair_hs.size else np.zeros(0)
    tp_edges = range_edges(tp_maximum, tp_step) if pair_tp.size else np.zeros(0)
    hs_count = max(hs_edges.size - 1, 0)
    tp_count = max(tp_edges.size - 1, 0)

    percentages = np.zeros((hs_count, tp_count))
    hs_totals = np.zeros(hs_count)
    tp_totals = np.zeros(tp_count)
    if hs_count and tp_count:
        rows = band_indices(pair_hs, hs_edges)
        columns = band_indices(pair_tp, tp_edges)
        # One flat bincount instead of np.add.at: (Hs band, Tp band) is unique per
        # sample, so a 100 000-sample hindcast is summed in a single pass.
        counts = np.bincount(
            rows * tp_count + columns, minlength=hs_count * tp_count
        ).reshape(hs_count, tp_count)
        percentages = 100.0 * counts / pair_hs.size
        hs_totals = 100.0 * counts.sum(axis=1) / pair_hs.size
        tp_totals = 100.0 * counts.sum(axis=0) / pair_hs.size

    return HsTpJointTable(
        hs_step=hs_step,
        tp_step=tp_step,
        hs_edges=hs_edges,
        tp_edges=tp_edges,
        percentages=percentages,
        hs_totals=hs_totals,
        tp_totals=tp_totals,
        sample_count=int(pair_hs.size),
        ignored=ignored,
        hs_maximum=hs_maximum,
        tp_maximum=tp_maximum,
        begin=begin,
        end=end,
    )


def hstp_frame(table: HsTpJointTable) -> pd.DataFrame:
    """The Hs-Tp table as a DataFrame, ready to be written as a CSV file.

    One row per Hs band: its two bounds, then one column per Tp band - named after
    the band it holds (``Tp (s) 6-7``), since a CSV file has a single header row -
    and the *Total* column. Percentages keep the two decimals the tab shows.
    """
    hs_caption = f"{HS_LABEL} ({HS_UNIT})"
    columns: dict[str, np.ndarray] = {
        f"{hs_caption} lower": np.asarray(table.hs_edges[:-1], dtype=float),
        f"{hs_caption} upper": np.asarray(table.hs_edges[1:], dtype=float),
    }
    tp_caption = f"{TP_LABEL} ({TP_UNIT})"
    for index, label in enumerate(table.tp_labels):
        columns[f"{tp_caption} {label}"] = np.round(table.percentages[:, index], 2)
    columns[TOTAL_HEADER] = np.round(table.hs_totals, 2)
    return pd.DataFrame(columns)
