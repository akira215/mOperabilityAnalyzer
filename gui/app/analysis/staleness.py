"""What one run was computed from, and what has moved since (the stale strip).

The Downtime tab keeps a run on screen until the next one replaces it: the
table, its monthly analysis and its log belong to the settings, the metocean
record and the plan they were computed with, and throwing them away the moment
one of the three moves would throw away what the analyst is reading. What it
does instead is *say* what changed - the coloured strip above the table - and
offer the one verb that ends the disagreement: *Run Simulation*.

:class:`RunSnapshot` freezes the three inputs of a run when it starts, and
:func:`changes` names every difference between that snapshot and what the tab
holds now, one short line per change, in the tab's own words (``"simulated
years 1000 -> 500"``, ``'task "Install turbine": maximum wind 20 -> 25 m/s'``,
``"the metocean record is another one: ..."``). The strip therefore states *what*
moved instead of only *that* something did.

The comparison is cheap because it is mostly identity: the record is held, so
the same object is the same data (a rebuilt record is compared through a
fingerprint of the columns the model reads); the plan is compared task by task
through ``Activity.to_dict()``; and the settings are four fields - the fifth,
the points a month of the monthly analysis, is not part of the run at all. Ordering the
tasks differently changes no number the model reports - the same graph is the
same downtime - so it is deliberately not a change.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace

import numpy as np

from ..models.activity import ExecutionMode, LinkKind
from .linked import SimulationSettings, hours_label, sweep_hours, timestep_minutes

#: The columns of a record the model reads: a change to any of them is a new run.
SERIES_FIELDS = ("hs", "tp", "wind_speed", "current_speed")

#: The numeric fields of a task, with the words and the unit the strip uses.
TASK_FIELDS = (
    ("duration_hours", "duration", " h"),
    ("suspend_hours", "suspend time", " h"),
    ("resume_hours", "resume time", " h"),
    ("max_current", "maximum current", " m/s"),
    ("max_wind", "maximum wind", " m/s"),
)


@dataclass(frozen=True, eq=False)
class RunSnapshot:
    """The settings, the record and the plan a run was computed from.

    ``eq=False`` on purpose: the record is compared by identity and the plan
    through :func:`changes`, so two snapshots are never asked to be equal as a
    whole (a record holding NumPy arrays has no useful ``==``).
    """

    #: The settings the run was made with (a copy: the tab keeps editing its own).
    settings: SimulationSettings
    #: The record the run read, held so it cannot be released and rebound.
    series: object | None = None
    #: Fingerprint of the record's samples, for a rebuilt record of the same shape.
    series_digest: str = ""
    #: How many samples the record had, and the length of one, in minutes.
    samples: int = 0
    step_minutes: int = 0
    #: The plan the run followed: ``{uid: Activity.to_dict()}`` in reading order.
    tasks: dict = field(default_factory=dict)


def series_digest(series) -> str:
    """A short fingerprint of the numbers the model reads from a record.

    The timestamps and the four columns, in the order the model reads them, so a
    record rebuilt from the same file (a re-bound column, a reloaded project)
    compares equal to the one the run read, while a filled gap, a resampled grid
    or a changed value shows up as a new record.
    """
    if series is None:
        return ""
    digest = hashlib.blake2b(digest_size=16)
    stamps = getattr(series, "timestamps", None)
    if stamps is not None:
        values = np.asarray(stamps.to_numpy(), dtype="datetime64[ns]")
        digest.update(np.ascontiguousarray(values).view("i8").tobytes())
    for name in SERIES_FIELDS:
        values = getattr(series, name, None)
        if values is None:
            digest.update(b"-")
            continue
        digest.update(np.ascontiguousarray(values, dtype=float).tobytes())
    return digest.hexdigest()


def take(settings: SimulationSettings, series, sequence) -> RunSnapshot:
    """Freeze the inputs of a run: the settings, the record and the plan."""
    tasks: dict[str, dict] = {}
    if sequence is not None:
        for task in sequence.tasks:
            tasks[task.uid] = task.to_dict()
    return RunSnapshot(
        settings=replace(settings),
        series=series,
        series_digest=series_digest(series),
        samples=len(series) if series is not None else 0,
        step_minutes=timestep_minutes(series) if series is not None else 0,
        tasks=tasks,
    )


def changes(
    snapshot: RunSnapshot, settings: SimulationSettings, series, sequence
) -> list[str]:
    """Everything that moved since ``snapshot`` was taken, in the tab's words.

    One short line per change, in the order the tab reads its inputs: the
    settings of the run, the record it read, and the plan it followed. Empty
    when the run still answers for all three.
    """
    record = _record_changes(snapshot, series)
    found = _setting_changes(snapshot.settings, settings, record_changed=bool(record))
    found.extend(record)
    found.extend(_plan_changes(snapshot, sequence))
    return found


# -- the three inputs ------------------------------------------------------


def _setting_changes(before, after, record_changed: bool) -> list[str]:
    """The controls of a run, named one by one where they differ.

    ``points_per_month`` is deliberately not one of them: it is the resolution of
    the monthly analysis, not of the run. The sweep computes every day of the
    year either way, so the table on screen still holds every number another
    choice of points would report - and a strip claiming otherwise would ask for
    a simulation that changes nothing.
    """
    found: list[str] = []
    if after.years != before.years:
        found.append(f"simulated years {before.years} -> {after.years}")
    if not record_changed and after.step_minutes != before.step_minutes:
        # The step is the record's interval, so a new record already says this.
        found.append(f"timestep {before.step_minutes} -> {after.step_minutes} min")
    if after.linked != before.linked:
        found.append(f"mode {_mode_words(before.linked)} -> {_mode_words(after.linked)}")
    if after.runs_per_day != before.runs_per_day:
        found.append(
            f"runs a day {before.runs_per_day} -> {after.runs_per_day}"
            f"{_hours_note(after.runs_per_day)}"
        )
    return found


def _mode_words(linked: bool) -> str:
    """The mode as the log spells it."""
    return "linked (influence periods)" if linked else "independent baseline"


def _hours_note(runs_per_day: int) -> str:
    """``" (00:00 and 12:00)"`` - the starts the new choice would compute."""
    try:
        return f" ({hours_label(sweep_hours(runs_per_day))})"
    except ValueError:  # a hand-made setting outside 1 ... 24 says nothing
        return ""


def _record_changes(snapshot: RunSnapshot, series) -> list[str]:
    """The record: gone, another one, or the same shape with new samples."""
    if series is None:
        if snapshot.series is None:
            return []
        return ["the metocean record was removed"]
    if series is snapshot.series:  # the very object the run read: nothing moved
        return []
    now = (len(series), timestep_minutes(series))
    if snapshot.series is None:
        return [f"a metocean record is loaded ({_record_words(*now)})"]
    was = (snapshot.samples, snapshot.step_minutes)
    if now != was:
        return [
            f"the metocean record is another one: {_record_words(*now)} "
            f"(was {_record_words(*was)})"
        ]
    if series_digest(series) != snapshot.series_digest:
        return [f"the metocean samples changed ({_record_words(*now)})"]
    return []


def _record_words(count: int, step: int) -> str:
    """``"8,784 sample(s) of 60 min"``."""
    return f"{count:,} sample(s) of {step} min"


def _plan_changes(snapshot: RunSnapshot, sequence) -> list[str]:
    """The plan: a task added, removed or edited, or a whole new plan."""
    now: dict[str, dict] = {}
    if sequence is not None:
        for task in sequence.tasks:
            now[task.uid] = task.to_dict()
    was = snapshot.tasks
    if not was and not now:
        return []
    if not was:
        return [f"the plan was made after this run ({len(now)} task(s))"]
    if not now:
        return [f"the plan was emptied (it had {len(was)} task(s))"]
    if not set(was) & set(now):
        # Nothing survived: one line says more than a list of adds and removes.
        return [
            f"the plan was replaced: {len(now)} task(s) now, {len(was)} when it ran"
        ]
    names = {uid: task["name"] for uid, task in was.items()}
    names.update({uid: task["name"] for uid, task in now.items()})
    found: list[str] = []
    for uid, task in now.items():
        if uid not in was:
            found.append(f'task "{task["name"]}" was added')
            continue
        found.extend(_task_changes(was[uid], task, names))
    for uid, task in was.items():
        if uid not in now:
            found.append(f'task "{task["name"]}" was removed')
    return found


def _task_changes(before: dict, after: dict, names: dict[str, str]) -> list[str]:
    """What one task's own settings did: name, duration, limits, mode, grid, links."""
    found: list[str] = []
    name = after["name"]
    if before["name"] != name:
        found.append(f'task "{before["name"]}" was renamed "{name}"')
    label = f'task "{name}"'
    for key, words, unit in TASK_FIELDS:
        if before.get(key) != after.get(key):
            found.append(
                f"{label}: {words} {_number(before.get(key))} -> "
                f"{_number(after.get(key))}{unit}"
            )
    if before.get("mode") != after.get("mode"):
        found.append(
            f"{label}: execution mode {_mode_label(before.get('mode'))} -> "
            f"{_mode_label(after.get('mode'))}"
        )
    if before.get("hs_tp") != after.get("hs_tp"):
        found.append(f"{label}: Hs-Tp limits changed")
    found.extend(_link_changes(before, after, label, names))
    return found


def _link_changes(
    before: dict, after: dict, label: str, names: dict[str, str]
) -> list[str]:
    """A relation added, dropped, or changed into another kind."""
    was = _links(before)
    now = _links(after)
    found: list[str] = []
    for uid, kind in now.items():
        predecessor = names.get(uid, uid)
        if uid not in was:
            found.append(f'{label}: now follows "{predecessor}" ({_link_label(kind)})')
        elif was[uid] != kind:
            found.append(
                f'{label}: follows "{predecessor}" as {_link_label(kind)} '
                f"(was {_link_label(was[uid])})"
            )
    for uid in was:
        if uid not in now:
            found.append(f'{label}: no longer follows "{names.get(uid, uid)}"')
    return found


def _links(task: dict) -> dict[str, str]:
    """``{predecessor uid: kind}`` of a task written by ``to_dict()``."""
    return {
        link["predecessor"]: link.get("kind", LinkKind.FINISH_TO_START.value)
        for link in task.get("links", [])
    }


# -- the words -------------------------------------------------------------


def _number(value) -> str:
    """A setting as the strip writes it: ``24``, not ``24.0``."""
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _mode_label(value) -> str:
    """``"Continuous"``: the mode as the Activities tab spells it."""
    try:
        return ExecutionMode(value).label
    except ValueError:
        return str(value)


def _link_label(value) -> str:
    """``"Finish to Start"``: the relation as the Activities tab spells it."""
    try:
        return LinkKind(value).label
    except ValueError:
        return str(value)
