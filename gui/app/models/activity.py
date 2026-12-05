"""Activity model: one marine operation of a task sequence, with its limits.

Each activity is workable at a given metocean sample only if, simultaneously:
  * the (Hs, Tp) sea state falls in the activity's Hs-Tp operability table,
  * the wind speed is at or below ``max_wind``,
  * the current speed is at or below ``max_current`` (if current data is present).

``duration_hours`` is the operation's own requirement, read through the task's
:class:`ExecutionMode`:

``UNINTERRUPTIBLE``
    the hours must be met **in one go** - the weather window has to persist for
    the whole duration (this is what the Markov core enforces today).
``CONTINUOUS``
    the hours are *work* hours that may be collected over several attempts. Every
    stop costs ``suspend_hours`` and every restart costs ``resume_hours``; both are
    spent in the same operational limits as the work itself, so a stop that cannot
    be secured in the current weather is not free either.

A task also knows its place in the sequence: ``links`` holds the tasks that must
precede it, each with the kind of relation (see :class:`LinkKind`). The link points
at the predecessor by its ``uid`` and not by its position, so reordering, deleting
or duplicating a task can never silently re-point a relation at its neighbour.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from uuid import uuid4

import numpy as np


def band_edges(low: float, high: float, step: float) -> list[float]:
    """The edges of the consecutive bands of ``step`` that span ``low`` to ``high``.

    The edges run ``low, low + step, ...`` and stop on the first one at or above
    ``high``, so **every band is exactly one step wide** and the range the caller typed
    is covered rather than cut short: 0-4 m at 1 m gives ``0, 1, 2, 3, 4`` (four bands),
    and at 1.5 m it gives ``0, 1.5, 3, 4.5`` (three bands, the last one holding the 4 m
    asked for). A range of a single value is one band, since a band without width could
    hold no sea state at all.
    """
    if step <= 0:
        return []
    low = float(low)
    high = float(max(high, low))
    edges = [round(low, 6)]
    while edges[-1] < high - 1e-9:
        edges.append(round(edges[-1] + step, 6))
    if len(edges) == 1:
        edges.append(round(low + step, 6))
    return edges


def band_centres(edges) -> np.ndarray:
    """The middle of every band these edges make - the value a table stores per cell.

    A centre is what :func:`band_indices` needs: the edge between two bands is half way
    between their centres, so the table's own values carry the edges the grid prints.
    """
    starts = np.asarray([float(value) for value in edges[:-1]], dtype=float)
    ends = np.asarray([float(value) for value in edges[1:]], dtype=float)
    return np.round((starts + ends) / 2.0, 6)


def band_indices(values, thresholds) -> np.ndarray:
    """Index of the band each value falls in, for the band centres in ``thresholds``.

    Half way between two centres is the edge between their bands, so a table stores no
    edge at all: it is recovered here. A value sitting exactly on an edge belongs to the
    band **above** it - the histogram convention the analysis tab follows too - and
    values outside the axis are clamped into the first or last band, so no sample
    disappears for being extreme. A single band has no edge and holds everything.
    """
    values = np.asarray(values, dtype=float)
    centres = np.asarray(thresholds, dtype=float)
    if centres.size < 2:
        return np.zeros(np.shape(values), dtype=int)
    edges = (centres[:-1] + centres[1:]) / 2.0
    index = np.searchsorted(edges, values, side="right")
    return np.clip(index, 0, centres.size - 1)


class HsTpTable:
    """A 2-D operability table over significant wave height (Hs) and wave period (Tp).

    ``workable[j, i]`` tells whether the sea states of Hs band *i* and Tp band *j* are
    workable, and ``hs_thresholds[i]`` / ``tp_thresholds[j]`` are the **centres** of
    those bands. A sea state is matched to the band it falls in - see
    :func:`band_indices` - so the grid widget can print ``0 - 1``, ``1 - 2``, ... as its
    headers and the analysis applies those very bands.
    """

    def __init__(self, hs_thresholds, tp_thresholds, workable) -> None:
        hs = np.asarray(hs_thresholds, dtype=float)
        tp = np.asarray(tp_thresholds, dtype=float)
        wk = np.asarray(workable, dtype=bool)

        if hs.ndim != 1 or tp.ndim != 1:
            raise ValueError("hs_thresholds and tp_thresholds must be 1-D arrays.")
        if hs.size == 0 or tp.size == 0:
            raise ValueError("Hs/Tp thresholds must not be empty.")
        if np.any(np.diff(hs) < 0) or np.any(np.diff(tp) < 0):
            raise ValueError("Hs/Tp thresholds must be sorted in ascending order.")
        if wk.shape != (tp.size, hs.size):
            raise ValueError(
                f"workable must have shape ({tp.size}, {hs.size}), got {wk.shape}."
            )

        self.hs_thresholds = hs
        self.tp_thresholds = tp
        self.workable = wk

    @property
    def shape(self) -> tuple[int, int]:
        return self.workable.shape

    def is_workable(self, hs: float, tp: float) -> bool:
        """Return whether the band this (Hs, Tp) sea state falls in is workable."""
        i = int(band_indices(hs, self.hs_thresholds))
        j = int(band_indices(tp, self.tp_thresholds))
        return bool(self.workable[j, i])

    @classmethod
    def all_workable(
        cls,
        max_hs: float,
        hs_step: float = 0.5,
        max_tp: float = 20.0,
        tp_step: float = 1.0,
    ) -> "HsTpTable":
        """Convenience constructor: every band up to ``max_hs`` is workable.

        The bands are the ones :func:`band_edges` makes from 0 to ``max_hs``, stored as
        their centres like every other table.

        This builds an *axis*, it does not express "Hs at most ``max_hs``": the band
        lookup puts every sample above the last centre in the last band (no sample is
        dropped for being extreme), so a table built this way is workable in any
        weather. To limit Hs, cover the range of the record with the bands and clear
        the cells above the limit - see ``tools/check_downtime_against_record.py``.
        """
        if max_hs <= 0 or hs_step <= 0 or max_tp <= 0 or tp_step <= 0:
            raise ValueError("all_workable requires positive bounds and steps.")
        hs = band_centres(band_edges(0.0, max_hs, hs_step))
        tp = band_centres(band_edges(0.0, max_tp, tp_step))
        return cls(hs, tp, np.ones((tp.size, hs.size), dtype=bool))

    def copy(self) -> "HsTpTable":
        return HsTpTable(
            self.hs_thresholds.copy(), self.tp_thresholds.copy(), self.workable.copy()
        )

    def to_dict(self) -> dict:
        """Plain-JSON form of the table, as the sequence file stores it."""
        return {
            "hs": [float(value) for value in self.hs_thresholds],
            "tp": [float(value) for value in self.tp_thresholds],
            "workable": [[bool(cell) for cell in row] for row in self.workable],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "HsTpTable":
        """Rebuild a table written by :meth:`to_dict`."""
        try:
            return cls(data["hs"], data["tp"], data["workable"])
        except KeyError as exc:
            raise ValueError(f"Hs-Tp table is missing {exc.args[0]!r}.") from exc

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, HsTpTable):
            return NotImplemented
        return (
            np.array_equal(self.hs_thresholds, other.hs_thresholds)
            and np.array_equal(self.tp_thresholds, other.tp_thresholds)
            and np.array_equal(self.workable, other.workable)
        )


class ExecutionMode(str, Enum):
    """How the weather may interrupt a task once it has started.

    The distinction is the one the operation itself makes: a lift that has to be
    finished cannot be left hanging overnight, while a cable-laying campaign can stop
    for a week and start again. Both are "a duration", which is why the mode and not
    a second duration field carries the difference.
    """

    UNINTERRUPTIBLE = "uninterruptible"
    CONTINUOUS = "continuous"

    @property
    def label(self) -> str:
        """Name of the mode as the tab prints it."""
        return "Uninterruptible" if self is ExecutionMode.UNINTERRUPTIBLE else "Continuous"


class LinkKind(str, Enum):
    """How a predecessor constrains the start of its successor.

    No relation carries a lag: the sequence only says *what has to have happened*
    before the successor may go, and the successor then waits for **its own** weather
    window. ``COUPLED`` is the exception: it forbids the wait between the two tasks, so
    the model runs the pair as one chain over their joint workable states (section
    6.4.3) - the successor starts the timestep the predecessor ends, and the pair only
    advances while both are workable, the wait being charged to the predecessor.
    """

    FINISH_TO_START = "fs"
    START_TO_START = "ss"
    FINISH_TO_FINISH = "ff"
    COUPLED = "coupled"

    @property
    def label(self) -> str:
        """Name of the relation as the tab prints it, in planning's own words."""
        return {
            LinkKind.FINISH_TO_START: "Finish to Start",
            LinkKind.START_TO_START: "Start to Start",
            LinkKind.FINISH_TO_FINISH: "Finish to Finish",
            LinkKind.COUPLED: "Finish to Start (Coupled)",
        }[self]

    @property
    def short(self) -> str:
        """Two- or three-letter badge drawn on the connector of the Gantt."""
        return {
            LinkKind.FINISH_TO_START: "FS",
            LinkKind.START_TO_START: "SS",
            LinkKind.FINISH_TO_FINISH: "FF",
            LinkKind.COUPLED: "CO",
        }[self]


@dataclass(frozen=True)
class Link:
    """One predecessor of a task, and the kind of relation it states."""

    predecessor: str
    kind: LinkKind = LinkKind.FINISH_TO_START

    def __post_init__(self) -> None:
        if not isinstance(self.predecessor, str) or not self.predecessor:
            raise ValueError("A link needs the uid of its predecessor.")
        try:
            object.__setattr__(self, "kind", LinkKind(self.kind))
        except ValueError as exc:
            raise ValueError(f"Unknown link kind {self.kind!r}.") from exc

    def to_dict(self) -> dict:
        """Plain-JSON form of the link, as the sequence file stores it."""
        return {"predecessor": self.predecessor, "kind": self.kind.value}


@dataclass
class Activity:
    """A single marine operation with its operational limits and its predecessors."""

    name: str
    hs_tp_table: HsTpTable
    max_current: float
    max_wind: float
    duration_hours: float
    mode: ExecutionMode = ExecutionMode.UNINTERRUPTIBLE
    suspend_hours: float = 0.0
    resume_hours: float = 0.0
    links: list[Link] = field(default_factory=list)
    uid: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Activity name must not be empty.")
        if not isinstance(self.hs_tp_table, HsTpTable):
            raise ValueError("hs_tp_table must be an HsTpTable instance.")
        if self.duration_hours < 1:
            raise ValueError("duration_hours must be >= 1.")
        if self.max_current < 0 or self.max_wind < 0:
            raise ValueError("max_current and max_wind must be non-negative.")
        if self.suspend_hours < 0 or self.resume_hours < 0:
            raise ValueError("suspend_hours and resume_hours must be non-negative.")
        try:
            self.mode = ExecutionMode(self.mode)
        except ValueError as exc:
            raise ValueError(f"Unknown execution mode {self.mode!r}.") from exc
        if not isinstance(self.uid, str) or not self.uid:
            raise ValueError("Activity uid must be a non-empty string.")
        self.links = list(self.links)
        for link in self.links:
            if not isinstance(link, Link):
                raise ValueError("links must hold Link instances.")
            if link.predecessor == self.uid:
                raise ValueError("An activity cannot be its own predecessor.")
        pairs = [link.predecessor for link in self.links]
        if len(set(pairs)) != len(pairs):
            raise ValueError("An activity cannot list the same predecessor twice.")

    @property
    def is_continuous(self) -> bool:
        """Whether the task may stop and resume."""
        return self.mode is ExecutionMode.CONTINUOUS

    @property
    def is_uninterruptible(self) -> bool:
        """Whether the task must run its hours in one go."""
        return self.mode is ExecutionMode.UNINTERRUPTIBLE

    @property
    def effective_suspend_hours(self) -> float:
        """Suspend time actually charged per stop (0 for an uninterruptible task)."""
        return self.suspend_hours if self.is_continuous else 0.0

    @property
    def effective_resume_hours(self) -> float:
        """Resume time actually charged per restart (0 for an uninterruptible task)."""
        return self.resume_hours if self.is_continuous else 0.0

    def link_to(self, predecessor_uid: str) -> Link | None:
        """The link naming ``predecessor_uid``, if this task has one."""
        for link in self.links:
            if link.predecessor == predecessor_uid:
                return link
        return None

    def to_dict(self) -> dict:
        """Plain-JSON form of the task, as the sequence file stores it."""
        return {
            "uid": self.uid,
            "name": self.name,
            "mode": self.mode.value,
            "duration_hours": self.duration_hours,
            "suspend_hours": self.suspend_hours,
            "resume_hours": self.resume_hours,
            "max_wind": self.max_wind,
            "max_current": self.max_current,
            "hs_tp": self.hs_tp_table.to_dict(),
            "links": [link.to_dict() for link in self.links],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Activity":
        """Rebuild a task written by :meth:`to_dict`."""
        try:
            return cls(
                name=data["name"],
                hs_tp_table=HsTpTable.from_dict(data["hs_tp"]),
                max_current=float(data.get("max_current", 0.0)),
                max_wind=float(data.get("max_wind", 0.0)),
                duration_hours=float(data.get("duration_hours", 1.0)),
                mode=ExecutionMode(data.get("mode", ExecutionMode.UNINTERRUPTIBLE.value)),
                suspend_hours=float(data.get("suspend_hours", 0.0)),
                resume_hours=float(data.get("resume_hours", 0.0)),
                links=[Link(item["predecessor"], item.get("kind", "fs")) for item in data.get("links", [])],
                uid=data["uid"],
            )
        except KeyError as exc:
            raise ValueError(f"Task is missing {exc.args[0]!r}.") from exc

    def sample_workable(
        self,
        hs: float,
        tp: float,
        wind_speed: float,
        current_speed: float | None = None,
    ) -> bool:
        """Return whether this activity is workable for a single metocean sample."""
        if not self.hs_tp_table.is_workable(hs, tp):
            return False
        if wind_speed > self.max_wind:
            return False
        if current_speed is not None and current_speed > self.max_current:
            return False
        return True
