"""The planned, weather-blind timeline the Activities Gantt is drawn from."""
import numpy as np
import pytest

from app.analysis.schedule import coupled_gaps, plan_span, planned_schedule
from app.models.activity import Activity, HsTpTable, Link, LinkKind
from app.models.sequence import TaskSequence


def _task(name, duration, **kwargs):
    table = HsTpTable([0.0, 2.0], [5.0, 10.0], np.ones((2, 2), dtype=bool))
    return Activity(name, table, 1.0, 12.0, duration, **kwargs)


def _place(sequence):
    """``{name: (start, end)}`` of a planned sequence."""
    return {
        sequence.get(item.uid).name: (item.start_hours, item.end_hours)
        for item in planned_schedule(sequence)
    }


def test_independent_tasks_all_start_at_zero_so_they_are_drawn_in_parallel():
    a, b = _task("A", 8), _task("B", 6)
    sequence = TaskSequence([a, b])
    assert _place(sequence) == {"A": (0.0, 8.0), "B": (0.0, 6.0)}
    assert plan_span(sequence) == pytest.approx(8.0)
    assert [item.index for item in planned_schedule(sequence)] == [0, 1]


def test_fs_chain_starts_each_task_when_the_previous_one_ends():
    a, b, c = _task("A", 8), _task("B", 6), _task("C", 4)
    sequence = TaskSequence([a, b, c])
    sequence.link(a.uid, b.uid)
    sequence.link(b.uid, c.uid)

    assert _place(sequence) == {"A": (0.0, 8.0), "B": (8.0, 14.0), "C": (14.0, 18.0)}
    assert plan_span(sequence) == pytest.approx(18.0)


def test_ss_runs_with_the_start_of_the_predecessor_and_ff_with_its_finish():
    a, b, c = _task("A", 8), _task("B", 12), _task("C", 16)
    sequence = TaskSequence([a, b, c])
    sequence.link(a.uid, b.uid, LinkKind.START_TO_START)  # both begin at 0
    sequence.link(a.uid, c.uid, LinkKind.FINISH_TO_FINISH)  # C ends with A

    placed = _place(sequence)
    assert placed["B"] == (0.0, 12.0)
    # C has to finish when A finishes (8), so it starts 16 h earlier: 8 - 16 = -8,
    # and the plan cannot start before 0 - the whole sequence shifts later instead.
    assert placed["C"] == (0.0, 16.0)
    assert plan_span(sequence) == pytest.approx(16.0)


def test_coupled_leaves_no_gap_at_all():
    a, b = _task("A", 8), _task("B", 6)
    sequence = TaskSequence([a, b])
    sequence.link(a.uid, b.uid, LinkKind.COUPLED)

    placed = _place(sequence)
    assert placed["A"] == (0.0, 8.0)
    assert placed["B"] == (8.0, 14.0)  # starts the instant A ends
    assert placed["A"][1] == placed["B"][0]
    assert coupled_gaps(sequence) == []


def test_a_coupled_pair_is_kept_touching_inside_a_longer_chain():
    a, b, c = _task("A", 4), _task("B", 10), _task("C", 6)
    sequence = TaskSequence([a, b, c])
    sequence.link(a.uid, b.uid, LinkKind.COUPLED)  # B hangs off A momentarily
    sequence.link(b.uid, c.uid)  # C follows B normally

    placed = _place(sequence)
    assert placed["B"][0] == placed["A"][1] == 4.0
    assert placed["C"][0] == placed["B"][1] == 14.0


def test_fan_in_starts_at_the_latest_predecessor():
    a, b, c = _task("A", 8), _task("B", 20), _task("Join", 2)
    sequence = TaskSequence([a, b, c])
    sequence.link(a.uid, c.uid)
    sequence.link(b.uid, c.uid)

    assert _place(sequence)["Join"] == (20.0, 22.0)


def test_a_second_link_that_forbids_the_coupling_is_reported_as_a_gap():
    a, b, c = _task("A", 4), _task("B", 12), _task("C", 2)
    sequence = TaskSequence([a, b, c])
    sequence.link(a.uid, c.uid, LinkKind.COUPLED)  # C wants to touch A
    sequence.link(b.uid, c.uid)  # ... but cannot start before B is over

    assert _place(sequence)["C"] == (12.0, 14.0)
    gaps = coupled_gaps(sequence)
    assert len(gaps) == 1
    predecessor_uid, task_uid, gap = gaps[0]
    assert (predecessor_uid, task_uid) == (a.uid, c.uid)
    assert gap == pytest.approx(8.0)


def test_the_plan_follows_the_links_and_not_the_row_order():
    a, b = _task("A", 8), _task("B", 6)
    sequence = TaskSequence([a, b])
    sequence.link(b.uid, a.uid)  # B reads second but comes first
    sequence.move(0, 1)  # now B reads first, A second

    assert _place(sequence) == {"B": (0.0, 6.0), "A": (6.0, 14.0)}
    # The rows come back in reading order, whatever the topological walk produced.
    assert [item.index for item in planned_schedule(sequence)] == [0, 1]


def test_an_empty_sequence_plans_to_nothing():
    assert planned_schedule(TaskSequence([])) == []
    assert plan_span(TaskSequence([])) == 0.0
    assert coupled_gaps(TaskSequence([])) == []


def test_a_cyclic_sequence_cannot_be_planned():
    a, b = _task("A", 4), _task("B", 4)
    a.links = [Link(b.uid)]
    b.links = [Link(a.uid)]
    with pytest.raises(ValueError):
        planned_schedule(TaskSequence([a, b]))


def test_a_continuous_task_plans_its_work_hours_only():
    """Suspend and resume are the cost of a weather stop, not of the plan."""
    a, b = _task("A", 8), _task("B", 6, mode="continuous", suspend_hours=2, resume_hours=1)
    sequence = TaskSequence([a, b])
    sequence.link(a.uid, b.uid)

    assert _place(sequence)["B"] == (8.0, 14.0)
    assert plan_span(sequence) == pytest.approx(14.0)
