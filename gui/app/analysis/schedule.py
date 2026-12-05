"""Planned timeline of a task sequence - the weather taken out of the picture.

The Gantt of the Activities tab has to draw *something* before a single metocean
sample is consulted, and that something is this module: a forward pass over the
sequence that lays every task end to end according to its links. The axis it produces
is therefore **planned elapsed hours**, not calendar time and not an operability
result: it says "this chain takes 96 h if nothing waits", which is exactly what the
author needs to see while building the chain. The waiting for weather is what tab 5
computes, and the two are never mixed in one number.

The pass walks the sequence in topological order (so a predecessor is always placed
before its successors) and gives each task the earliest start its links allow:

============================  ==================================================
relation                      constraint on the successor's start ``S``
============================  ==================================================
``FINISH_TO_START`` (FS)      ``S >= end of the predecessor``
``START_TO_START`` (SS)       ``S >= start of the predecessor``
``FINISH_TO_FINISH`` (FF)     ``S + duration >= end of the predecessor``
``COUPLED``                   ``S == end of the predecessor``
============================  ==================================================

The start of the whole sequence is 0, a task without predecessors starts at 0 (so
independent tasks are drawn in parallel, which is what they are), and a ``COUPLED``
link is honoured to the hour: the successor's bar begins exactly where its
predecessor's ends. When *another* link of the same task ends later than the coupled
predecessor, the plan puts the task where the other link demands and
:func:`coupled_gaps` reports the pair, so the tab can say out loud that the coupling
cannot be met instead of drawing a touching bar that is a lie.

Suspend and resume hours are deliberately not in this pass: they are the cost of a
stop the *weather* causes, and the weather is not in this module. ``duration_hours``
is the work, and the plan is made of work.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..models.activity import LinkKind
from ..models.sequence import TaskSequence

#: Tolerance under which two hour marks count as the same instant (floats, not money).
EPSILON = 1e-9


@dataclass(frozen=True)
class PlannedTask:
    """One task placed on the planned timeline, in hours from the start of the plan."""

    uid: str
    index: int
    start_hours: float
    end_hours: float

    @property
    def duration_hours(self) -> float:
        """Length of the segment, which is the task's own duration."""
        return self.end_hours - self.start_hours


def planned_schedule(sequence: TaskSequence) -> list[PlannedTask]:
    """Every task of ``sequence`` with its planned start and end, in reading order.

    Raises :class:`ValueError` when the sequence holds a cycle, because such a
    sequence has no earliest start to speak of.
    """
    order = sequence.topological_order()
    starts: dict[str, float] = {}
    ends: dict[str, float] = {}

    for uid in order:
        task = sequence.get(uid)
        start = 0.0
        for link in task.links:
            if link.predecessor not in ends:
                continue
            predecessor_start = starts[link.predecessor]
            predecessor_end = ends[link.predecessor]
            if link.kind is LinkKind.START_TO_START:
                start = max(start, predecessor_start)
            elif link.kind is LinkKind.FINISH_TO_FINISH:
                start = max(start, predecessor_end - float(task.duration_hours))
            else:  # FS and COUPLED both begin when the predecessor is over
                start = max(start, predecessor_end)
        starts[uid] = start
        ends[uid] = start + float(task.duration_hours)

    planned = [
        PlannedTask(uid, sequence.index_of(uid), starts[uid], ends[uid]) for uid in order
    ]
    planned.sort(key=lambda item: item.index)
    return planned


def plan_span(sequence: TaskSequence) -> float:
    """Planned length of the whole sequence in hours (``0.0`` when it is empty)."""
    if not len(sequence):
        return 0.0
    planned = planned_schedule(sequence)
    return max(item.end_hours for item in planned) if planned else 0.0


def coupled_gaps(
    sequence: TaskSequence, planned: list[PlannedTask] | None = None
) -> list[tuple[str, str, float]]:
    """Coupled pairs the plan cannot keep touching, as ``(predecessor, task, gap)``.

    A gap appears when a second link pushes the successor later than the predecessor
    it is coupled to - the author asked for "no gap" *and* for a wait, and the plan can
    only honour the later of the two. Reporting the pair is how the tab stays honest
    about the arrows it draws.
    """
    if planned is None:
        planned = planned_schedule(sequence)
    placed = {item.uid: item for item in planned}
    found: list[tuple[str, str, float]] = []
    for predecessor_uid, task_uid in sequence.coupled_pairs():
        if predecessor_uid not in placed or task_uid not in placed:
            continue
        gap = placed[task_uid].start_hours - placed[predecessor_uid].end_hours
        if gap > EPSILON:
            found.append((predecessor_uid, task_uid, gap))
    return found
