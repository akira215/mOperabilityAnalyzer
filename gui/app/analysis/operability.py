"""Workable-state derivation and the reference Markov estimator.

:func:`workable_mask` turns a metocean series and an activity's limits into the
per-sample workable/unworkable state the whole analysis is built on: the linked
model consumes one such mask per operation.

:func:`combine_limits` is the parallel case of thesis section 6.4.4 (type 1): the
tasks of a group start in the same timestep, so they see the same weather and one
two-state chain carries them all, provided its operational limits are the strictest
of the group - the minimum wind and current, and an Hs-Tp table that is workable
only where **every** member is.

:func:`estimate_markov` is the same frequency count the C++ core performs, kept
here in NumPy as the *reference* the core is checked against (see
``tests/test_linked.py``) and as a plain-Python answer for a single operation.
The application itself no longer calls it: the core estimates a whole sequence
in one pass, links included.
"""
from __future__ import annotations

import numpy as np

from ..models.activity import Activity, HsTpTable, band_indices
from ..models.metocean import MetoceanSeries


def workable_mask(series: MetoceanSeries, activity: Activity) -> np.ndarray:
    """Return a boolean per-sample mask: True where the activity could operate.

    Variables marked "Not available" on the series do not constrain the result:
    that operational limit is ignored, matching the warning reported at load time.
    The sea-state check needs both Hs and Tp, so it is skipped when either is absent.
    A sample is matched to the Hs-Tp **band** it falls in, the same band the activity's
    grid prints above its row and column: the table stores one centre per band and the
    edge between two bands is half way between their centres.
    """
    n_samples = len(series)

    if series.hs is None or series.tp is None:
        sea_ok = np.ones(n_samples, dtype=bool)
    else:
        hs = np.asarray(series.hs, dtype=float)
        tp = np.asarray(series.tp, dtype=float)

        table = activity.hs_tp_table
        # Vectorised band lookup: Hs across the columns, Tp down the rows.
        i = band_indices(hs, table.hs_thresholds)
        j = band_indices(tp, table.tp_thresholds)
        sea_ok = table.workable[j, i]

    if series.wind_speed is None:
        wind_ok = np.ones(n_samples, dtype=bool)
    else:
        wind = np.asarray(series.wind_speed, dtype=float)
        wind_ok = wind <= activity.max_wind

    if series.current_speed is None:
        current_ok = np.ones(n_samples, dtype=bool)
    else:
        current = np.asarray(series.current_speed, dtype=float)
        current_ok = current <= activity.max_current

    return sea_ok & wind_ok & current_ok


#: How a parallel group joins its members' names into the name of its operation.
PARALLEL_SEPARATOR = " + "

#: Hour difference under which two members of a group count as equally long. The
#: durations are floats the author types, so 8 and 8.0 are the same 8 h; the
#: tolerance keeps that true without letting 8 and 8.5 pass as a group.
HOURS_TOLERANCE = 1e-9


def _band_bounds(centres) -> np.ndarray:
    """The edges of the bands ``centres`` describe, the outermost ones included.

    :func:`~app.models.activity.band_indices` puts the edge between two bands half
    way between their centres, and clamps everything outside the axis into the
    first or the last band. ``-inf`` and ``+inf`` say exactly that, so a value
    below the axis falls in band 0 and one above it in the last band.
    """
    centres = np.asarray(centres, dtype=float)
    inner = (centres[:-1] + centres[1:]) / 2.0
    return np.concatenate(([-np.inf], inner, [np.inf]))


def _band_dots(low: float, high: float, edges: np.ndarray) -> list[float]:
    """One representative value inside every band ``edges`` cuts ``[low, high)`` into."""
    cuts = [float(edge) for edge in edges if low < edge < high]
    bounds = [float(low)] + cuts + [float(high)]
    return [
        (bounds[index] + bounds[index + 1]) / 2.0 for index in range(len(bounds) - 1)
    ]


def _strict_cells(
    table: HsTpTable, hs_bounds: np.ndarray, tp_bounds: np.ndarray
) -> np.ndarray:
    """1 where ``table`` is workable over the **whole** of every cell of the grid.

    A cell of the combined grid spans one or more bands of ``table`` (its own
    bands are kept), so a cell survives only when every band inside it is
    workable: the group has to be able to work in the sea states of that whole
    cell, not just in its middle.
    """
    workable = np.ones((tp_bounds.size - 1, hs_bounds.size - 1), dtype=bool)
    hs_edges = _band_bounds(table.hs_thresholds)
    tp_edges = _band_bounds(table.tp_thresholds)
    for row in range(tp_bounds.size - 1):
        tp_dots = _band_dots(tp_bounds[row], tp_bounds[row + 1], tp_edges)
        for column in range(hs_bounds.size - 1):
            hs_dots = _band_dots(hs_bounds[column], hs_bounds[column + 1], hs_edges)
            if not all(table.is_workable(hs, tp) for tp in tp_dots for hs in hs_dots):
                workable[row, column] = False
    return workable


def combine_limits(tasks, name: str | None = None) -> Activity:
    """One activity whose limits are the strictest of a group of parallel tasks.

    Thesis section 6.4.4, type 1: operations that start in the same timestep are
    subject to the same weather, so a single two-state chain carries them if its
    operational limit is the *minimum* of the members' (the thesis's example: "if A
    has Hs <= 1 m and U <= 12 m/s and B has Hs <= 2 m and Tp <= 7 s, the chain has
    Hs <= 1 m, U <= 12 m/s and Tp <= 7 s"). This builds that synthetic activity:

    * ``max_wind`` and ``max_current`` are the lowest of the group;
    * the Hs-Tp table keeps every member's bands and is workable only where
      **every** member's table is workable over the whole band (see
      :func:`_strict_cells`), so the group works exactly when all of it can;
    * ``duration_hours``, ``mode``, ``suspend_hours`` and ``resume_hours`` are the
      group's common values, because a group that starts together and is one chain
      can only be one duration and one mode.

    The members therefore have to last the same time and run in the same mode: the
    slack of a longer (or of a continuous) member would need the second type of
    section 6.4.4, which the model does not run. A group that differs is refused
    with a :class:`ValueError` naming the two tasks, so the tab can say why instead
    of silently averaging two operations into one.

    ``name`` defaults to the members joined by :data:`PARALLEL_SEPARATOR`
    (``"Install turbine + Export cable"``), which is the name the Downtime tab
    lists as the group's own curve.
    """
    members = list(tasks)
    if not members:
        raise ValueError("A parallel group needs at least one task.")
    first = members[0]
    for other in members[1:]:
        if abs(other.duration_hours - first.duration_hours) > HOURS_TOLERANCE:
            raise ValueError(
                f'"{first.name}" and "{other.name}" start together but last '
                f"{first.duration_hours:g} h and {other.duration_hours:g} h; tasks "
                "that run in parallel are one operation of one duration (thesis "
                "6.4.4, type 1), so a group has to last the same time."
            )
        if other.mode is not first.mode:
            raise ValueError(
                f'"{first.name}" is {first.mode.label.lower()} and "{other.name}" is '
                f"{other.mode.label.lower()}; tasks that run in parallel are one "
                "chain, so a group has to run in the same mode."
            )
        if (
            abs(other.effective_suspend_hours - first.effective_suspend_hours)
            > HOURS_TOLERANCE
            or abs(other.effective_resume_hours - first.effective_resume_hours)
            > HOURS_TOLERANCE
        ):
            raise ValueError(
                f'"{first.name}" and "{other.name}" charge different stop costs; '
                "tasks that run in parallel are one chain, so a group has to stop "
                "and restart for the same hours."
            )

    hs = np.unique(
        np.concatenate(
            [np.asarray(member.hs_tp_table.hs_thresholds) for member in members]
        )
    )
    tp = np.unique(
        np.concatenate(
            [np.asarray(member.hs_tp_table.tp_thresholds) for member in members]
        )
    )
    hs_bounds, tp_bounds = _band_bounds(hs), _band_bounds(tp)
    workable = np.ones((tp.size, hs.size), dtype=bool)
    for member in members:
        workable &= _strict_cells(member.hs_tp_table, hs_bounds, tp_bounds)

    return Activity(
        name=(
            name
            if name is not None
            else PARALLEL_SEPARATOR.join(member.name for member in members)
        ),
        hs_tp_table=HsTpTable(hs, tp, workable),
        max_current=min(member.max_current for member in members),
        max_wind=min(member.max_wind for member in members),
        duration_hours=float(first.duration_hours),
        mode=first.mode,
        suspend_hours=float(first.suspend_hours),
        resume_hours=float(first.resume_hours),
    )


def estimate_markov(
    series: MetoceanSeries, mask: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Estimate per-month ``(Pi1, P01, P11)`` from a boolean workable mask.

    Returns three length-12 ``float64`` arrays (index 0 = January). Month
    attribution uses the destination timestamp of each transition; ``Pi1`` is the
    simple workable fraction of the samples in each month.
    """
    mask = np.asarray(mask, dtype=bool)
    if mask.size != len(series):
        raise ValueError(
            f"mask length ({mask.size}) must match the series length ({len(series)})"
        )
    if mask.size < 2:
        raise ValueError("Need at least two samples to estimate transitions.")

    ts = series.timestamps
    if np.isnat(ts.to_numpy()).any():
        raise ValueError("Cannot estimate transitions with unparsed (NaT) timestamps.")

    months = np.asarray(ts.month, dtype=np.int64)  # 1..12 per sample

    pi1 = np.zeros(12, dtype=np.float64)
    p01 = np.zeros(12, dtype=np.float64)
    p11 = np.zeros(12, dtype=np.float64)

    prev = mask[:-1]
    curr = mask[1:]
    dest_month = months[1:]

    for month in range(1, 13):
        this_month = months == month
        if this_month.any():
            pi1[month - 1] = float(mask[this_month].mean())

        selected = dest_month == month
        c11 = int(np.sum(selected & prev & curr))
        c10 = int(np.sum(selected & prev & ~curr))
        c01 = int(np.sum(selected & ~prev & curr))
        c00 = int(np.sum(selected & ~prev & ~curr))

        p11[month - 1] = c11 / (c11 + c10) if (c11 + c10) else 0.0
        p01[month - 1] = c01 / (c01 + c00) if (c01 + c00) else 0.0

    return pi1, p01, p11
