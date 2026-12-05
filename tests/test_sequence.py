"""Semantics of the task sequence: uids, relations, cycles and the plan file."""
import json

import numpy as np
import pytest

from app.models.activity import Activity, ExecutionMode, HsTpTable, Link, LinkKind
from app.models.sequence import TaskSequence


def _table(workable=True):
    flags = np.full((2, 2), bool(workable))
    return HsTpTable([0.0, 2.0], [5.0, 10.0], flags)


def _task(name="task", duration=8, **kwargs):
    return Activity(
        name,
        _table(),
        max_current=kwargs.pop("max_current", 1.0),
        max_wind=kwargs.pop("max_wind", 12.0),
        duration_hours=duration,
        **kwargs,
    )


def _three():
    a, b, c = _task("A", 8), _task("B", 6), _task("C", 4)
    return TaskSequence([a, b, c]), a, b, c


def test_mode_is_read_as_an_enum_and_decides_the_effective_overheads():
    task = _task("Lay cable", 30, mode="continuous", suspend_hours=2.0, resume_hours=1.5)
    assert task.mode is ExecutionMode.CONTINUOUS
    assert task.is_continuous is True
    assert task.is_uninterruptible is False
    assert task.effective_suspend_hours == pytest.approx(2.0)
    assert task.effective_resume_hours == pytest.approx(1.5)

    # The values are kept but not charged on an uninterruptible task: the tab disables
    # the two fields rather than clearing them, so switching back restores them.
    task.mode = ExecutionMode.UNINTERRUPTIBLE
    assert task.effective_suspend_hours == 0.0
    assert task.effective_resume_hours == 0.0
    assert task.suspend_hours == pytest.approx(2.0)

    with pytest.raises(ValueError):
        _task("x", mode="sometimes")
    with pytest.raises(ValueError):
        _task("x", suspend_hours=-1.0)
    with pytest.raises(ValueError):
        _task("x", resume_hours=-0.5)


def test_a_task_cannot_link_to_itself_or_repeat_a_link():
    task = _task("A", 4)
    with pytest.raises(ValueError):
        Link("")
    with pytest.raises(ValueError):
        Link("uid", "sometimes")
    with pytest.raises(ValueError):
        Activity("A", _table(), 1.0, 12.0, 4, links=[Link(task.uid)], uid=task.uid)
    with pytest.raises(ValueError):
        Activity(
            "A",
            _table(),
            1.0,
            12.0,
            4,
            links=[Link("other"), Link("other", LinkKind.START_TO_START)],
            uid=task.uid,
        )


def test_link_records_a_predecessor_and_can_be_replaced():
    sequence, a, b, _c = _three()
    sequence.link(a.uid, b.uid)
    assert b.links == [Link(a.uid, LinkKind.FINISH_TO_START)]
    assert [(task.name, kind) for task, kind in sequence.predecessors(b.uid)] == [
        ("A", LinkKind.FINISH_TO_START)
    ]
    assert [(task.name, kind) for task, kind in sequence.successors(a.uid)] == [
        ("B", LinkKind.FINISH_TO_START)
    ]

    # The same pair holds one relation: linking again changes it, never stacks it.
    sequence.link(a.uid, b.uid, LinkKind.COUPLED)
    assert b.links == [Link(a.uid, LinkKind.COUPLED)]

    sequence.unlink(a.uid, b.uid)
    assert b.links == []
    assert sequence.successors(a.uid) == []


def test_a_link_that_would_close_a_cycle_is_refused_and_changes_nothing():
    sequence, a, b, c = _three()
    sequence.link(a.uid, b.uid)
    sequence.link(b.uid, c.uid)

    with pytest.raises(ValueError, match="cannot also precede"):
        sequence.link(c.uid, a.uid)
    assert a.links == []  # nothing was written
    assert sequence.problems() == []

    with pytest.raises(ValueError):
        sequence.link(a.uid, a.uid)


def test_topological_order_puts_every_predecessor_first():
    sequence, a, b, c = _three()
    sequence.link(a.uid, c.uid)
    sequence.link(b.uid, c.uid)
    order = sequence.topological_order()
    assert order.index(a.uid) < order.index(c.uid)
    assert order.index(b.uid) < order.index(c.uid)
    assert sorted(order) == sorted(sequence.uids)


def test_relations_survive_reordering_and_deletion_of_other_tasks():
    sequence, a, b, c = _three()
    sequence.link(a.uid, c.uid)
    sequence.move(0, 2)  # A now reads last; the relation follows the uid, not the row

    assert [task.name for task in sequence.tasks] == ["B", "C", "A"]
    assert sequence.index_of(a.uid) == 2
    assert c.links == [Link(a.uid, LinkKind.FINISH_TO_START)]

    # Deleting a task drops the relations that named it, and nothing else.
    sequence.link(b.uid, c.uid)
    sequence.remove(a.uid)
    assert c.links == [Link(b.uid, LinkKind.FINISH_TO_START)]

    # A link whose predecessor has gone is reported, not silently repaired.
    orphan = TaskSequence([_task("X", 2)])
    orphan[0].links = [Link("missing-uid")]
    assert orphan.problems() and "no longer in the sequence" in orphan.problems()[0]


def test_duplicate_copies_limits_and_follows_its_source():
    sequence, a, _b, _c = _three()
    a.mode = ExecutionMode.CONTINUOUS
    a.suspend_hours = 3.0
    copy = sequence.duplicate(a.uid)

    assert copy.uid != a.uid
    assert copy.name.endswith("(copy)")
    assert copy.mode is ExecutionMode.CONTINUOUS
    assert copy.suspend_hours == pytest.approx(3.0)
    assert copy.links == [Link(a.uid, LinkKind.FINISH_TO_START)]
    # The table is copied, not shared: editing one grid cannot touch the other.
    assert copy.hs_tp_table is not a.hs_tp_table
    assert sequence.index_of(copy.uid) == sequence.index_of(a.uid) + 1


def test_sequence_round_trips_through_json_and_a_file(tmp_path):
    sequence, a, b, c = _three()
    b.mode = ExecutionMode.CONTINUOUS
    b.suspend_hours = 1.5
    b.resume_hours = 0.5
    sequence.link(a.uid, b.uid)
    sequence.link(b.uid, c.uid, LinkKind.COUPLED)

    target = sequence.save(tmp_path / "plan.json")
    assert json.loads(target.read_text(encoding="utf-8"))["version"] == 1

    reloaded = TaskSequence.load(target)
    assert [task.uid for task in reloaded] == [a.uid, b.uid, c.uid]
    assert [task.name for task in reloaded] == ["A", "B", "C"]
    assert reloaded.get(b.uid).mode is ExecutionMode.CONTINUOUS
    assert reloaded.get(b.uid).suspend_hours == pytest.approx(1.5)
    assert reloaded.get(c.uid).links == [Link(b.uid, LinkKind.COUPLED)]
    assert reloaded.get(a.uid).hs_tp_table == a.hs_tp_table
    assert reloaded.problems() == []


def test_loading_refuses_a_file_it_cannot_plan(tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        TaskSequence.load(broken)

    a = _task("A", 4)
    b = _task("B", 4, links=[Link(a.uid)])
    a.links = [Link(b.uid)]
    path = tmp_path / "cycle.json"
    path.write_text(json.dumps(TaskSequence.to_dict(TaskSequence([a, b]))), encoding="utf-8")
    with pytest.raises(ValueError, match="cycle"):
        TaskSequence.load(path)

    with pytest.raises(ValueError, match="tasks"):
        TaskSequence.from_dict({"nope": []})


def test_two_tasks_cannot_share_a_uid():
    task = _task("A", 4)
    with pytest.raises(ValueError, match="share the uid"):
        TaskSequence([task, task])
