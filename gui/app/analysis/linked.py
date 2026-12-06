"""The linked Markov model of a task sequence: its inputs and its table.

The model does not study one operation at a time: it walks the whole sequence,
operation after operation, with the influence a finished operation has on the
ones that follow it. This module turns the application's models into what the
core needs (one workable/unworkable row per operation, the month of every sample,
the durations, the links and the coupled pairs) and turns the core's output into
the downtime table the tab prints.

A *task* is not always an *operation*: tasks a ``START_TO_START`` link joins start
in the same timestep, so they run as one operation under the strictest limits of
the group - section 6.4.4, type 1, read by :func:`chain_operations`. The sequence
keeps them apart for the tabs, and only the model sees the group.

Elsewhere only finish-to-start order is expressible - a finish-to-finish relation
is refused by name rather than silently read as something it is not, and an
operation can only follow one predecessor.

A ``COUPLED`` link is the other special case: it forbids the wait between the two
operations, so the pair is one chain over the four joint workability states of
section 6.4.3, and a coupling the joint chain cannot carry - a chain of couplings,
or a member that runs continuously - is refused by name as well.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..models.activity import Activity, Link, LinkKind
from .operability import PARALLEL_SEPARATOR, combine_limits, workable_mask

#: Days of each month of a simulated year (the model is of a non-leap year).
MONTH_LENGTHS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

#: Minutes in a day: a timestep has to divide it.
MINUTES_PER_DAY = 24 * 60

#: Years simulated per start date: 1000 puts the 95 % band at about 6 %.
DEFAULT_YEARS = 1000

#: Tail of the confidence band: 0.05 is the 95 % band the tab reports.
DEFAULT_ALPHA = 0.05

#: Percentiles the tab reports.
REPORTED_PERCENTILES = (50.0, 80.0, 90.0)

#: Headers of the downtime table, in the order the tab prints them.
DOWNTIME_HEADERS = (
    "Downtime (h)",
    "Cumulative probability",
    "95 % lower bound",
    "95 % upper bound",
)

#: Runs a day a start-date sweep offers: one (00:00) up to one every hour.
MIN_RUNS_PER_DAY = 1
MAX_RUNS_PER_DAY = 24

#: Runs a day the tab proposes: one start, at 00:00.
DEFAULT_RUNS_PER_DAY = 1

#: Timestep of a run: one hour, the interval a record is usually read on.
DEFAULT_STEP_MINUTES = MINUTES_PER_DAY // 24

#: Points a month the monthly analysis samples: one up to twenty a month.
MIN_POINTS_PER_MONTH = 1
MAX_POINTS_PER_MONTH = 20

#: Points a month the tab proposes: the first day of each third of a month.
DEFAULT_POINTS_PER_MONTH = 3

#: Headers of the monthly analysis, in the order the tab prints them (the export
#: writes them too, so the file and the table cannot drift apart).
MONTHLY_HEADERS = (
    "Month",
    "Downtime (h)",
    "Window Waiting (h)",
    "Workability (%)",
)


class LinkedModelError(ValueError):
    """Raised when the linked model cannot be run on the given inputs.

    Covers a sequence that is not a chain the model can follow, data that fails
    its own validation, and a timestep that is not the interval of the record.
    """


@dataclass
class SimulationSettings:
    """What one simulation simulates, and how finely its analysis samples it.

    The four controls a run is made with, in one place: the duration in years,
    the timestep in minutes, whether the operations are linked (section 6.3) and
    how many runs a day the start-date sweep computes. The Downtime tab holds one
    of these, the Simulation menu's settings dialog edits it and *Run Simulation*
    runs it, so the tab, the dialog and the menu cannot drift apart.

    ``points_per_month`` is the one choice here that is not part of the run: the
    sweep always computes every day of the year, and the monthly analysis then
    reports this many days of each month. It re-reads a run that is already in
    memory, so it never makes one out of date.
    """

    #: Simulated years per run, which is also the number of samples.
    years: int = DEFAULT_YEARS
    #: Length of one timestep, in minutes.
    step_minutes: int = DEFAULT_STEP_MINUTES
    #: Section 6.3's links when true, the independent baseline when false.
    linked: bool = True
    #: Runs a day of the start-date sweep: 1 (00:00) ... 24 (one every hour).
    runs_per_day: int = DEFAULT_RUNS_PER_DAY
    #: Days of each month the monthly analysis reports: 1 ... 20.
    points_per_month: int = DEFAULT_POINTS_PER_MONTH


def supported_step(minutes: float) -> int:
    """The timestep nearest ``minutes`` that a day can be cut into.

    The core needs a timestep that divides 1440 exactly, so the interval of a
    hindcast (30 min, 1 h, 3 h, ...) is already one; anything else is rounded to
    the closest divisor, which keeps the model's arithmetic exact.
    """
    minutes = float(minutes)
    if not np.isfinite(minutes) or minutes < 1.0:
        return DEFAULT_STEP_MINUTES
    target = min(max(minutes, 1.0), float(MINUTES_PER_DAY))
    divisors = [step for step in range(1, MINUTES_PER_DAY + 1)
                if MINUTES_PER_DAY % step == 0]
    return int(min(divisors, key=lambda step: (abs(step - target), step)))


def timestep_minutes(series) -> int:
    """The timestep that suits a series: its own interval, as a step of the core."""
    interval = series.sampling_interval if series is not None else None
    if interval is None:
        return DEFAULT_STEP_MINUTES
    return supported_step(interval.total_seconds() / 60.0)


def start_step(month: int, day: int, hour: int, step_minutes: int) -> int:
    """The timestep of a date in the simulated year: 0 = 1 January 00:00.

    The simulated year is a non-leap one, so February has 28 days and every
    start date maps to exactly one timestep.
    """
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1 ... 12, got {month}")
    if not 1 <= day <= MONTH_LENGTHS[month - 1]:
        raise ValueError(
            f"day must be 1 ... {MONTH_LENGTHS[month - 1]} for month {month}, got {day}"
        )
    if not 0 <= hour <= 23:
        raise ValueError(f"hour must be 0 ... 23, got {hour}")
    step_minutes = int(step_minutes)
    if step_minutes < 1 or MINUTES_PER_DAY % step_minutes != 0:
        raise ValueError(
            f"step_minutes must divide {MINUTES_PER_DAY}, got {step_minutes}"
        )
    steps_per_day = MINUTES_PER_DAY // step_minutes
    days = sum(MONTH_LENGTHS[: month - 1]) + day - 1
    return days * steps_per_day + hour * steps_per_day // 24


#: Full names of the twelve months, index 0 = January (the numbering `start_step` uses).
MONTH_NAMES = (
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


def year_days() -> list[tuple[int, int]]:
    """Every ``(month, day)`` of the simulated year, in calendar order.

    The model's year is a non-leap one, so this is the 365 days a sweep covers:
    1 January ... 31 December, February having 28 days.
    """
    return [
        (number, day)
        for number in range(1, len(MONTH_NAMES) + 1)
        for day in range(1, MONTH_LENGTHS[number - 1] + 1)
    ]


def sweep_hours(runs_per_day: int) -> list[int]:
    """The hours a sweep of ``runs_per_day`` runs a day starts at, from 00:00.

    The day is cut into ``runs_per_day`` equal parts and a run starts each of
    them: 1 gives 00:00, 2 gives 00:00 and 12:00, 3 gives 00:00, 08:00 and
    16:00, and 24 gives every hour. Raises :class:`ValueError` outside
    :data:`MIN_RUNS_PER_DAY` ... :data:`MAX_RUNS_PER_DAY`.
    """
    runs = int(runs_per_day)
    if not MIN_RUNS_PER_DAY <= runs <= MAX_RUNS_PER_DAY:
        raise ValueError(
            f"runs_per_day must be {MIN_RUNS_PER_DAY} ... {MAX_RUNS_PER_DAY}, "
            f"got {runs_per_day}"
        )
    return [run * 24 // runs for run in range(runs)]


def hours_label(hours) -> str:
    """``"00:00"``, ``"00:00 and 12:00"``: the starts of a sweep, as the tab says them."""
    texts = [f"{int(hour):02d}:00" for hour in hours]
    if not texts:
        return "no hour"
    if len(texts) == 1:
        return texts[0]
    return ", ".join(texts[:-1]) + " and " + texts[-1]


def sweep_starts(runs_per_day: int) -> list[tuple[int, int, int]]:
    """Every ``(month, day, hour)`` a sweep of ``runs_per_day`` runs a day computes.

    One entry per run, in calendar order: the whole year of
    :func:`year_days`, each day at the hours of :func:`sweep_hours`.
    """
    hours = sweep_hours(runs_per_day)
    return [(month, day, hour) for month, day in year_days() for hour in hours]


def date_label(month: int, day: int) -> str:
    """``"15 March"``: the tab's own words for a start date."""
    return f"{int(day)} {MONTH_NAMES[int(month) - 1]}"


def unsupported_links(sequence) -> list[str]:
    """Every relation the linked model cannot follow, in the tab's own words.

    A finish-to-finish relation says two tasks finish together, while an influence
    period only says what follows a finish. A task with two predecessors has two
    chains running into it. Both are named instead of being quietly turned into
    finish-to-start, which would report a downtime for a plan the user did not
    make.

    A start-to-start relation is not refused: it *is* the parallel group of thesis
    section 6.4.4 (type 1), and :func:`chain_operations` runs the group as one
    operation. Because every task carries at most one link - which is the rule
    above - a group also carries at most one relation to the rest of the plan, so
    :func:`_operation_link` never has to choose between two of them.
    """
    found: list[str] = []
    for task in sequence.tasks:
        if len(task.links) > 1:
            names = ", ".join(
                f'"{sequence.name_of(link.predecessor)}"' for link in task.links
            )
            found.append(
                f'"{task.name}" follows more than one task ({names}); the linked '
                "model follows one predecessor per task."
            )
        for link in task.links:
            if link.kind is LinkKind.FINISH_TO_FINISH:
                found.append(
                    f'"{task.name}" finishes together with '
                    f'"{sequence.name_of(link.predecessor)}"; the linked model '
                    "follows finish-to-start and start-to-start relations, not "
                    "finish-to-finish."
                )
    return found


def operation_groups(sequence) -> list[list]:
    """The sequence as the model runs it: one list of tasks per operation.

    A task with no start-to-start link is an operation of its own; the tasks such a
    link joins are **one** operation (thesis section 6.4.4, type 1), because they
    start in the same timestep and see the same weather. The operations come back in
    reading order, and each group's tasks in reading order too, so the names the tab
    prints do not depend on the order the links were authored in.
    """
    tasks = {task.uid: task for task in sequence.tasks}
    groups = {
        uid: members for members in sequence.parallel_groups() for uid in members
    }
    operations: list[list] = []
    taken: set[str] = set()
    for task in sequence.tasks:
        members = groups.get(task.uid)
        if members is None:
            operations.append([task])
        elif not taken.intersection(members):
            taken.update(members)
            operations.append([tasks[uid] for uid in members])
    return operations


def _operation_link(group) -> "Link | None":
    """The relation that places a group of parallel tasks after another one.

    The links *inside* the group are start-to-start ones and say nothing about
    where the group begins, so the group's own predecessor is the one a member
    names with any other kind. A task carries at most one link
    (:func:`unsupported_links` refuses two) and a link from one member to another
    would close a cycle (which :meth:`~app.models.sequence.TaskSequence.problems`
    refuses), so at most one member can name a task outside the group and there is
    nothing to choose between.
    """
    inside = {task.uid for task in group}
    for task in group:
        for link in task.links:
            if link.kind is LinkKind.START_TO_START:
                continue
            if link.predecessor in inside:
                continue
            return link
    return None


@dataclass(frozen=True)
class ChainOperation:
    """One operation of the linked chain: a task, or the group that starts with it."""

    name: str
    uids: tuple[str, ...]
    activity: Activity  # the task itself, or the group with its strictest limits
    link: Link | None  # the relation to the previous operation (None = the project)

    @property
    def is_group(self) -> bool:
        """Whether more than one task runs as this operation."""
        return len(self.uids) > 1


def chain_operations(sequence) -> list[ChainOperation]:
    """The operations the model runs, in plan order, each with its relation.

    A group of tasks that start together is one operation whose limits are the
    strictest of the group (:func:`~app.analysis.operability.combine_limits`), and
    whose own relation is the one link its members carry that is not a
    start-to-start one. That is the whole of thesis section 6.4.4 type 1: the
    sequence keeps its tasks - the tabs still edit them one by one - and only the
    model sees one operation.

    Raises :class:`LinkedModelError` - with the sentence ``combine_limits`` words -
    when a group cannot be run as one operation, for instance because its members
    do not last the same time.
    """
    operations: list[ChainOperation] = []
    for group in operation_groups(sequence):
        if len(group) == 1:
            activity = group[0]
        else:
            try:
                activity = combine_limits(group)
            except ValueError as exc:
                raise LinkedModelError(str(exc)) from exc
        operations.append(
            ChainOperation(
                name=activity.name,
                uids=tuple(task.uid for task in group),
                activity=activity,
                link=_operation_link(group),
            )
        )
    return operations


def operation_names(sequence) -> list[str]:
    """The names of the operations the model runs, in plan order.

    A group is one operation, named after its members (``"A + B"``, see
    :data:`~app.analysis.operability.PARALLEL_SEPARATOR`), so the Downtime tab lists
    one curve per operation that is actually run - and none for a task that is half
    of a group.
    """
    return [
        PARALLEL_SEPARATOR.join(task.name for task in group)
        for group in operation_groups(sequence)
    ]


def _parallel_note(sequence, operation: ChainOperation) -> str:
    """What a group of parallel tasks is, in the log's own words (section 6.4.4)."""
    names = ", ".join(f'"{sequence.name_of(uid)}"' for uid in operation.uids)
    activity = operation.activity
    tp_bands, hs_bands = activity.hs_tp_table.shape
    return (
        f"{names} start in the same timestep, so the model runs them as one "
        "operation under the strictest limits of the group (section 6.4.4, type "
        f"1): {activity.duration_hours:g} h, {activity.max_wind:.2f} m/s wind, "
        f"{activity.max_current:.2f} m/s current, workable where every member of "
        f"the group is - a {hs_bands} Hs x {tp_bands} Tp grid."
    )


def unsupported_couplings(sequence, operations=None) -> list[str]:
    """Every coupling the joint four-state chain cannot carry, in the tab's words.

    The joint chain of section 6.4.3 is a chain of two operations that advance
    together, so it cannot hold a third: a coupling whose first operation is
    itself coupled would need one chain over six or eight joint states, and a
    member that stops and resumes would need states for the work it has already
    collected. Both are named instead of being quietly run as finish-to-start.

    ``operations`` lets the caller pass the chain it has already read
    (:func:`chain_operations`); by default it is read here. A parallel group is
    *one* operation in that chain, so a group may be a member of a coupled pair and
    the two rules apply to the pair of operations, not to the tasks that fill them.
    """
    operations = chain_operations(sequence) if operations is None else list(operations)
    position = {
        uid: index
        for index, operation in enumerate(operations)
        for uid in operation.uids
    }
    coupled_second = {
        index
        for index, operation in enumerate(operations)
        if operation.link is not None and operation.link.kind is LinkKind.COUPLED
    }
    found: list[str] = []
    for index in sorted(coupled_second):
        second = operations[index]
        first = operations[position[second.link.predecessor]]
        for member in (first, second):
            if member.activity.is_continuous:
                found.append(
                    f'"{member.name}" is part of a coupled pair and runs '
                    "continuously; a coupled pair is one chain over the joint "
                    "workable states of two operations, so both of them have to "
                    "run their hours in one go."
                )
        if position[first.uids[0]] in coupled_second:
            found.append(
                f'"{second.name}" is coupled to "{first.name}", which is itself '
                "coupled to its own predecessor; the joint chain of a coupled "
                "pair holds exactly two operations."
            )
    return found


@dataclass
class LinkedInputs:
    """Everything the core needs to prepare one sequence, plus what to explain."""

    names: list[str]
    workable: np.ndarray  # (n_ops, n_samples) uint8: 1 where the task could work
    month: np.ndarray  # (n_samples,) int32, 1 = January
    step_minutes: int
    duration_hours: list[float]
    modes: list[int]  # 0 = uninterruptible, 1 = continuous
    suspend_hours: list[float]
    resume_hours: list[float]
    predecessors: list[int]  # operation index, -1 for a task that starts the project
    coupled: list[int] = field(default_factory=list)  # 1 = coupled to its predecessor
    notes: list[str] = field(default_factory=list)

    @property
    def n_ops(self) -> int:
        """Number of operations in the sequence."""
        return len(self.names)

    @property
    def n_samples(self) -> int:
        """Number of samples in the hindcast the model is built from."""
        return int(self.month.size)

    @property
    def step_hours(self) -> float:
        """Length of one timestep, in hours."""
        return self.step_minutes / 60.0

    def prepare(self, core):
        """Estimate the model with ``core`` (a :class:`MarkovCore`)."""
        return core.prepare(
            self.workable,
            self.month,
            self.step_minutes,
            self.duration_hours,
            mode=self.modes,
            suspend_hours=self.suspend_hours,
            resume_hours=self.resume_hours,
            predecessor=self.predecessors,
            coupled=self.coupled,
        )


def linked_inputs(series, sequence, step_minutes: int | None = None) -> LinkedInputs:
    """Build the inputs of the linked model from a series and a task sequence.

    ``step_minutes`` is the timestep of the model. It can only be the interval of
    the data: the estimator reads one sample as one step and does not resample,
    so another value would run the record's clock at the wrong speed (the
    chains are estimated per sample). ``None`` means "the record's own
    interval".

    Raises :class:`LinkedModelError` - with a sentence the tab can print - when
    the sequence cannot be modelled as a chain, when the data has errors, when
    the timestamps are unparsed, or when the timestep is not the data's interval.
    """
    if series is None:
        raise LinkedModelError("Load a metocean series first.")
    if series.has_errors:
        raise LinkedModelError(
            "The metocean data has validation errors; fix them before the "
            "downtime analysis."
        )
    tasks = sequence.tasks
    if not tasks:
        raise LinkedModelError("The sequence is empty: add at least one task.")

    problems = sequence.problems()
    if problems:
        raise LinkedModelError(problems[0])
    refusals = unsupported_links(sequence)
    if refusals:
        raise LinkedModelError(refusals[0])
    operations = chain_operations(sequence)
    refusals = unsupported_couplings(sequence, operations)
    if refusals:
        raise LinkedModelError(refusals[0])
    if np.isnat(series.timestamps.to_numpy()).any():
        raise LinkedModelError(
            "The timestamps of the metocean data contain unparsed values."
        )

    if step_minutes is None:
        step_minutes = timestep_minutes(series)
    step_minutes = supported_step(step_minutes)
    interval = series.sampling_interval
    natural = timestep_minutes(series)
    if interval is not None and step_minutes != natural:
        # The estimator reads one sample as one step (no resampling), so any other
        # timestep would make the model's clock disagree with the record: the same
        # series gives a different downtime for every step chosen.
        hours = interval.total_seconds() / 3600.0
        raise LinkedModelError(
            f"The metocean data is {hours:g} h apart, so the timestep has to be "
            f"{natural} min; one sample of the file is one step of the model, and "
            f"a step of {step_minutes} min would run the record's clock at the "
            "wrong speed."
        )
    month = np.asarray(series.timestamps.month, dtype=np.int32)

    rows = [
        workable_mask(series, operation.activity) for operation in operations
    ]
    workable = np.vstack([row.astype(np.uint8) for row in rows])

    position = {
        uid: index
        for index, operation in enumerate(operations)
        for uid in operation.uids
    }
    predecessors: list[int] = []
    modes: list[int] = []
    suspend: list[float] = []
    resume: list[float] = []
    durations: list[float] = []
    notes: list[str] = []

    for index, operation in enumerate(operations):
        activity = operation.activity
        predecessors.append(
            position[operation.link.predecessor] if operation.link else -1
        )
        modes.append(1 if activity.is_continuous else 0)
        suspend.append(float(activity.effective_suspend_hours))
        resume.append(float(activity.effective_resume_hours))
        durations.append(float(activity.duration_hours))
        if operation.is_group:
            notes.append(_parallel_note(sequence, operation))
        if operation.link is None:
            if index > 0:
                # The first operation is where a project starts; only one further
                # down the list is worth pointing out as starting on its own.
                notes.append(
                    f'"{operation.name}" has no predecessor: the model starts it '
                    "with the project, alongside the other operations that have "
                    "none."
                )
            continue
        if operation.link.kind is LinkKind.COUPLED:
            notes.append(
                f'"{operation.name}" is coupled to '
                f'"{sequence.name_of(operation.link.predecessor)}": the two are '
                "one chain over their joint workable states (section 6.4.3), so "
                "they only advance while both are workable and a stop rolls both "
                "back to the start of the pair's wait; the wait of the pair is "
                "charged to "
                f'"{sequence.name_of(operation.link.predecessor)}".'
            )

    return LinkedInputs(
        names=[operation.name for operation in operations],
        workable=workable,
        month=month,
        step_minutes=step_minutes,
        duration_hours=durations,
        modes=modes,
        suspend_hours=suspend,
        resume_hours=resume,
        predecessors=predecessors,
        coupled=[
            1
            if operation.link is not None
            and operation.link.kind is LinkKind.COUPLED
            else 0
            for operation in operations
        ],
        notes=notes,
    )


@dataclass(frozen=True)
class Percentile:
    """One point of the downtime distribution, with its confidence interval."""

    level: float
    downtime: float
    low: float
    high: float

    def text(self) -> str:
        """``"261 h (168 - 402 h)"`` - what the summary line prints."""
        return f"{self.downtime:.0f} h ({self.low:.0f} - {self.high:.0f} h)"


@dataclass
class DowntimeTable:
    """The downtime table: F(x) and its DKW band."""

    downtime: np.ndarray
    probability: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    n: int
    alpha: float = DEFAULT_ALPHA
    step_hours: float = 1.0
    tight: bool = False

    @property
    def epsilon(self) -> float:
        """Half-width of the band: the DKW form, or Massart's tighter one."""
        denominator = 2.0 * self.n if self.tight else float(self.n)
        return float(np.sqrt(np.log(2.0 / self.alpha) / denominator))

    def at(self, level: float) -> Percentile:
        """The downtime whose cumulative probability reaches ``level`` (in %).

        ``low`` and ``high`` invert the band: ``low`` is the first downtime the
        band still allows to sit below the level, ``high`` the last one it does
        not rule out above it.
        """
        target = float(level) / 100.0
        last = self.downtime.size - 1

        def row(values) -> int:
            index = int(np.searchsorted(values, target, side="left"))
            return min(max(index, 0), last)

        high = int(np.searchsorted(self.lower, target, side="right")) - 1
        return Percentile(
            level=float(level),
            downtime=float(self.downtime[row(self.probability)]),
            low=float(self.downtime[row(self.upper)]),
            high=float(self.downtime[min(max(high, 0), last)]),
        )

    def percentiles(self, levels=REPORTED_PERCENTILES) -> list[Percentile]:
        """The reported percentiles, in the order the tab prints them."""
        return [self.at(level) for level in levels]

    def to_dict(self) -> dict:
        """The table as plain JSON, for a project file (roadmap §2).

        The four columns go in as the numbers the table prints - not as text - so
        a reopened project shows the same rows without the core library and
        without simulating anything. The percentiles are written as they were
        reported, which is the line a reopened summary prints; the band's own
        ``epsilon`` is not stored because it follows from ``n``, ``alpha`` and
        ``tight``.
        """
        return {
            "downtime": [float(value) for value in self.downtime],
            "probability": [float(value) for value in self.probability],
            "lower": [float(value) for value in self.lower],
            "upper": [float(value) for value in self.upper],
            "n": int(self.n),
            "alpha": float(self.alpha),
            "step_hours": float(self.step_hours),
            "tight": bool(self.tight),
            "percentiles": [
                {
                    "level": float(point.level),
                    "downtime": float(point.downtime),
                    "low": float(point.low),
                    "high": float(point.high),
                }
                for point in self.percentiles()
            ],
        }

    @classmethod
    def from_dict(cls, data) -> "DowntimeTable":
        """Rebuild a table written by :meth:`to_dict`, without the core library.

        Raises :class:`ValueError` for a block that is not a table: four columns
        of the same, non-zero length and the sample count behind them are the
        least it can be, and a table without them has nothing to show.
        """
        if not isinstance(data, dict):
            raise ValueError("A downtime table must be a JSON object.")
        columns: dict[str, np.ndarray] = {}
        for name in ("downtime", "probability", "lower", "upper"):
            try:
                columns[name] = np.asarray(data[name], dtype=float)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    f"The downtime table has no usable '{name}' column."
                ) from exc
            if columns[name].ndim != 1:
                raise ValueError(f"The downtime table's '{name}' column is not a list.")
        lengths = {values.size for values in columns.values()}
        if len(lengths) != 1:
            raise ValueError(
                "The four columns of a downtime table must be the same length."
            )
        if not lengths.pop():
            raise ValueError("The downtime table has no rows.")
        try:
            n = int(data["n"])
            alpha = float(data.get("alpha", DEFAULT_ALPHA))
            step_hours = float(data.get("step_hours", 1.0))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(
                f"The downtime table is missing its sample count: {exc}"
            ) from exc
        if n <= 0:
            raise ValueError(
                "The downtime table needs at least one simulated year: its band "
                "has no width without one."
            )
        return cls(
            downtime=columns["downtime"],
            probability=columns["probability"],
            lower=columns["lower"],
            upper=columns["upper"],
            n=n,
            alpha=alpha,
            step_hours=step_hours,
            tight=bool(data.get("tight", False)),
        )


def downtime_table(
    core,
    samples,
    step_hours: float = 1.0,
    alpha: float = DEFAULT_ALPHA,
    tight: bool = False,
) -> DowntimeTable:
    """Build the downtime table from one sample per simulated year."""
    result = core.ecdf_table(samples, step_hours, alpha=alpha, tight=tight)
    return DowntimeTable(
        downtime=result["downtime"],
        probability=result["probability"],
        lower=result["lower"],
        upper=result["upper"],
        n=int(result["n"]),
        alpha=float(alpha),
        step_hours=float(step_hours),
        tight=bool(tight),
    )


def downtime_frame(table: DowntimeTable) -> pd.DataFrame:
    """The downtime table as a DataFrame, ready to be written as a CSV file.

    One row per band of the table, under the tab's own four headers (they are
    :data:`DOWNTIME_HEADERS`, so the file and the table cannot drift apart). The
    three probability columns are written as **percent, two decimals** - the very
    text the table prints, ``100.00`` and not ``1.0`` - so the CSV reads like the
    screen and like the thesis's tables, and no column has to be formatted in a
    spreadsheet before a percentage can be seen. The downtime column keeps its
    numeric value, so it can be summed or plotted as it stands.
    """

    def percent(values) -> list[str]:
        return [f"{float(value) * 100:.2f}" for value in values]

    return pd.DataFrame(
        {
            DOWNTIME_HEADERS[0]: np.asarray(table.downtime, dtype=float),
            DOWNTIME_HEADERS[1]: percent(table.probability),
            DOWNTIME_HEADERS[2]: percent(table.lower),
            DOWNTIME_HEADERS[3]: percent(table.upper),
        }
    )


def monthly_frame(downtime, waiting, workability, points) -> pd.DataFrame:
    """The monthly analysis as a DataFrame, ready to be written as a CSV file.

    One row per **point** of the analysis: ``points`` is the twelve tuples of days
    :func:`~app.analysis.daily.month_points` returns, so the frame has ``12 * n``
    rows - one per day the table samples - and the three value arrays are the
    ``(12, n)`` grids in the same order. Every number is the percentile across
    the years of that one day, not a mean over the month.

    The columns are :data:`MONTHLY_HEADERS`, the tab's own four headers, so the
    file and the table cannot drift apart. The three numbers are written as
    numbers and not as text - a diagnostic CSV is there to be summed and plotted
    - to two decimals, which is every digit the screen shows: the downtime and
    the window waiting time in hours, the workability in **percent**, as its
    header says. A point no year answered is written empty rather than as a zero.
    The month is spelled out (``3 April``, and not a bare ``Apr``): a narrow
    column abbreviates, a data file outlives it.

    ``waiting`` and ``downtime`` are hours: the core counts waiting time in
    timesteps, so the caller scales it by the length of a step.
    """
    months = [
        date_label(number, day)
        for number, days in enumerate(points, start=1)
        for day in days
    ]
    columns = [np.asarray(values, dtype=float).ravel() for values in
               (downtime, waiting, workability)]
    if any(values.size != len(months) for values in columns):
        raise ValueError(
            f"the monthly grids must hold {len(months)} point(s), got "
            f"{[values.size for values in columns]}"
        )

    def rounded(values) -> list:
        return [
            round(float(value), 2) if np.isfinite(value) else None
            for value in values
        ]

    return pd.DataFrame(
        {
            MONTHLY_HEADERS[0]: months,
            MONTHLY_HEADERS[1]: rounded(columns[0]),
            MONTHLY_HEADERS[2]: rounded(columns[1]),
            MONTHLY_HEADERS[3]: rounded(columns[2]),
        }
    )
