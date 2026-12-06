"""Tests of the linked Markov model (thesis section 6.3).

The rules under test are the ones the thesis states, each with a record where
the answer can be counted by hand:

* the influence period D is the number of timesteps between a 1 -> 0 of the
  first operation and the first 0 of the second one, and a second 1 -> 0 of the
  first operation inside that window discards it (section 6.3.2, figure 6.3);
* the first symbol after the influence follows the predecessor's last state
  through equation 6.1, and later symbols through the operation's own chain
  (section 6.3.3);
* a downtime table is the empirical distribution with the DKW band of
  equation 4.3 (section 4.4).

The tests that need the shared library are skipped until it is built.
"""
import numpy as np
import pandas as pd
import pytest

from app.analysis.linked import (
    DOWNTIME_HEADERS,
    MONTHLY_HEADERS,
    MONTH_NAMES,
    DowntimeTable,
    LinkedModelError,
    chain_operations,
    date_label,
    downtime_frame,
    downtime_table,
    hours_label,
    linked_inputs,
    monthly_frame,
    operation_names,
    start_step,
    supported_step,
    sweep_hours,
    sweep_starts,
    timestep_minutes,
    unsupported_couplings,
    unsupported_links,
    year_days,
)
from app.analysis.daily import month_points
from app.analysis.operability import combine_limits, estimate_markov, workable_mask
from app.bridge.markov_core import MarkovCore, MarkovCoreError, locate_library
from app.models.activity import Activity, ExecutionMode, HsTpTable, Link, LinkKind
from app.models.metocean import (
    MetoceanSeries,
    ValidationIssue,
    resample_hourly,
    write_csv_frame,
)
from app.models.sequence import TaskSequence


def _library_available() -> bool:
    try:
        locate_library()
        return True
    except MarkovCoreError:
        return False


needs_core = pytest.mark.skipif(
    not _library_available(), reason="Markov core library not built"
)

#: A table whose last Hs band is not workable, so a 3 m sea state stops the task.
SHALLOW = HsTpTable([0.25, 0.75, 1.25], [5.0], [[True, True, False]])


def _year_series(periods: int = 8784) -> MetoceanSeries:
    """A year of hourly samples with two storms that different limits catch.

    February blows at 25 m/s and April carries the only 3 m sea state: a task
    whose wind limit is 20 m/s cannot work in February, and one whose sea-state
    table stops at 1.5 m cannot work in April. The two storms are therefore
    independent levers, and each task waits in its own month.
    """
    timestamps = pd.date_range("2020-01-01", periods=periods, freq="h")
    month = np.asarray(timestamps.month)
    wind = np.full(periods, 5.0)
    wind[month == 2] = 25.0
    hs = np.full(periods, 0.5)
    hs[month == 4] = 3.0
    return MetoceanSeries(
        timestamps=timestamps,
        hs=hs,
        tp=np.full(periods, 6.0),
        wind_speed=wind,
        current_speed=None,
    )


def _activity(
    name: str = "A",
    *,
    max_wind: float = 30.0,
    table=None,
    duration: float = 1.0,
    mode: ExecutionMode = ExecutionMode.UNINTERRUPTIBLE,
    suspend: float = 0.0,
    resume: float = 0.0,
    links=(),
) -> Activity:
    """One task with sensible limits; the defaults can work all year long."""
    return Activity(
        name,
        HsTpTable.all_workable(5.0) if table is None else table,
        max_current=1.0,
        max_wind=max_wind,
        duration_hours=duration,
        mode=mode,
        suspend_hours=suspend,
        resume_hours=resume,
        links=list(links),
    )


def _short_series(periods: int = 48) -> MetoceanSeries:
    """A short series, for the tests that never reach the core."""
    return MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=periods, freq="h"),
        hs=np.full(periods, 0.5),
        tp=np.full(periods, 6.0),
        wind_speed=np.full(periods, 5.0),
        current_speed=None,
    )


# -- the calendar and the timestep -----------------------------------------


def test_start_step_counts_the_hours_of_a_non_leap_year():
    assert start_step(1, 1, 0, 60) == 0
    assert start_step(1, 1, 23, 60) == 23
    assert start_step(2, 1, 0, 60) == 744  # 31 days of January
    assert start_step(3, 1, 0, 60) == 744 + 672
    assert start_step(7, 1, 12, 60) == 181 * 24 + 12
    assert start_step(12, 31, 23, 60) == 365 * 24 - 1


def test_start_step_refuses_a_date_the_year_does_not_have():
    for arguments in ((13, 1, 0, 60), (0, 1, 0, 60), (2, 29, 0, 60), (1, 1, 24, 60)):
        with pytest.raises(ValueError):
            start_step(*arguments)
    with pytest.raises(ValueError, match="step_minutes must divide 1440"):
        start_step(1, 1, 0, 7)


def test_year_days_walks_the_year_the_model_simulates():
    year = year_days()
    assert len(year) == 365  # the non-leap template the model simulates
    assert year[0] == (1, 1)
    assert year[-1] == (12, 31)
    assert year[59] == (3, 1)  # 31 days of January, then 28 of February
    assert [month for month, _day in year].count(2) == 28  # no 29 February
    # In calendar order, each day once.
    assert year == sorted(year)
    assert len(set(year)) == 365
    assert start_step(*year[0], 0, 60) == 0
    assert start_step(*year[-1], 0, 60) == 364 * 24


def test_sweep_hours_spreads_the_runs_of_a_day_from_midnight():
    assert sweep_hours(1) == [0]
    assert sweep_hours(2) == [0, 12]
    assert sweep_hours(3) == [0, 8, 16]
    assert sweep_hours(4) == [0, 6, 12, 18]
    assert sweep_hours(12) == [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22]
    assert sweep_hours(24) == list(range(24))
    # Every count a day has: that many hours, from midnight, in increasing order
    # and inside the day.
    for runs in range(1, 25):
        hours = sweep_hours(runs)
        assert len(hours) == runs
        assert hours[0] == 0
        assert hours == sorted(hours)
        assert len(set(hours)) == runs
        assert all(0 <= hour < 24 for hour in hours)


def test_sweep_hours_refuses_a_count_a_day_does_not_have():
    for runs in (-1, 0, 25, 100):
        with pytest.raises(ValueError, match="runs_per_day must be 1 ... 24"):
            sweep_hours(runs)


def test_sweep_starts_is_every_day_at_every_hour_of_the_sweep():
    assert sweep_starts(1)[0] == (1, 1, 0)
    assert len(sweep_starts(1)) == 365
    starts = sweep_starts(2)
    assert len(starts) == 730
    assert starts[0] == (1, 1, 0)
    assert starts[1] == (1, 1, 12)
    assert starts[-1] == (12, 31, 12)
    # One start per run, in calendar order, the first one at step 0.
    assert starts == sorted(starts)
    assert len(set(starts)) == 730
    assert start_step(*starts[0], 60) == 0
    assert start_step(*starts[-1], 60) == 364 * 24 + 12
    assert len(sweep_starts(24)) == 365 * 24


def test_the_sweep_names_its_hours_and_its_days():
    assert len(MONTH_NAMES) == 12
    assert hours_label([]) == "no hour"
    assert hours_label([0]) == "00:00"
    assert hours_label([0, 12]) == "00:00 and 12:00"
    assert hours_label([0, 8, 16]) == "00:00, 08:00 and 16:00"
    assert hours_label(sweep_hours(24)).startswith("00:00, 01:00, 02:00, 03:00")
    assert hours_label(sweep_hours(24)).endswith("22:00 and 23:00")
    assert date_label(1, 1) == "1 January"
    assert date_label(4, 30) == "30 April"
    assert date_label(12, 31) == "31 December"


def test_supported_step_keeps_an_interval_that_divides_a_day():
    assert supported_step(60) == 60
    assert supported_step(180) == 180
    assert supported_step(30) == 30
    assert supported_step(1440) == 1440
    # Not a divisor: the nearest one that is, so the arithmetic stays exact.
    assert supported_step(100) == 96
    assert 1440 % supported_step(100) == 0
    assert supported_step(0) == 60
    assert timestep_minutes(_short_series()) == 60


# -- what the sequence can and cannot express ------------------------------


def test_unsupported_links_names_the_relation():
    first = _activity("A")
    second = _activity("B", links=[Link(first.uid, LinkKind.FINISH_TO_FINISH)])
    sequence = TaskSequence([first, second])
    messages = unsupported_links(sequence)
    assert len(messages) == 1
    assert '"B" finishes together with "A"' in messages[0]
    assert "finish-to-finish" in messages[0]
    plain = TaskSequence([first, _activity("C", links=[Link(first.uid)])])
    assert unsupported_links(plain) == []


def test_a_start_to_start_link_is_a_group_and_not_a_refusal():
    """Section 6.4.4, type 1: tasks that start together are one operation."""
    first = _activity("A")
    second = _activity("B", links=[Link(first.uid, LinkKind.START_TO_START)])
    sequence = TaskSequence([first, second])
    assert unsupported_links(sequence) == []
    assert sequence.parallel_group(second.uid) == [first.uid, second.uid]
    assert operation_names(sequence) == ["A + B"]
    assert chain_operations(sequence)[0].uids == (first.uid, second.uid)
    assert chain_operations(sequence)[0].link is None


def test_a_task_with_two_predecessors_is_refused():
    first = _activity("A")
    second = _activity("B")
    third = _activity("C", links=[Link(first.uid), Link(second.uid)])
    messages = unsupported_links(TaskSequence([first, second, third]))
    assert len(messages) == 1
    assert '"C" follows more than one task ("A", "B")' in messages[0]


def test_linked_inputs_reads_the_sequence():
    series = _short_series()
    first = _activity("A", duration=12.0)
    second = _activity("B", duration=4.0, links=[Link(first.uid)])
    inputs = linked_inputs(series, TaskSequence([first, second]))

    assert inputs.names == ["A", "B"]
    assert inputs.predecessors == [-1, 0]
    assert inputs.duration_hours == [12.0, 4.0]
    assert inputs.modes == [0, 0]
    assert inputs.workable.shape == (2, series.timestamps.size)
    assert inputs.workable.dtype == np.uint8
    assert inputs.month.tolist() == list(series.timestamps.month)
    assert inputs.step_minutes == 60
    assert inputs.step_hours == pytest.approx(1.0)
    assert inputs.n_samples == series.timestamps.size
    assert inputs.notes == []


def test_a_coupled_pair_is_one_joint_chain_not_a_refusal():
    first = _activity("A", duration=12.0)
    second = _activity("B", duration=4.0, links=[Link(first.uid, LinkKind.COUPLED)])
    inputs = linked_inputs(_short_series(), TaskSequence([first, second]))
    assert inputs.predecessors == [-1, 0]
    assert inputs.coupled == [0, 1]  # B is the second half of the pair
    assert any("6.4.3" in note for note in inputs.notes)


def test_a_plain_sequence_couples_nothing():
    first = _activity("A")
    second = _activity("B", links=[Link(first.uid)])
    inputs = linked_inputs(_short_series(), TaskSequence([first, second]))
    assert inputs.coupled == [0, 0]
    assert inputs.notes == []


def test_a_chain_of_couplings_is_refused():
    first = _activity("A")
    second = _activity("B", links=[Link(first.uid, LinkKind.COUPLED)])
    third = _activity("C", links=[Link(second.uid, LinkKind.COUPLED)])
    messages = unsupported_couplings(TaskSequence([first, second, third]))
    assert len(messages) == 1
    assert "holds exactly two operations" in messages[0]
    with pytest.raises(LinkedModelError, match="exactly two operations"):
        linked_inputs(_short_series(), TaskSequence([first, second, third]))


def test_a_continuous_member_of_a_coupled_pair_is_refused():
    first = _activity(
        "A", mode=ExecutionMode.CONTINUOUS, suspend=2.0, resume=1.0
    )
    second = _activity("B", links=[Link(first.uid, LinkKind.COUPLED)])
    messages = unsupported_couplings(TaskSequence([first, second]))
    assert len(messages) == 1
    assert '"A" is part of a coupled pair' in messages[0]
    assert "one go" in messages[0]
    with pytest.raises(LinkedModelError, match="part of a coupled pair"):
        linked_inputs(_short_series(), TaskSequence([first, second]))


# -- section 6.4.4, type 1: tasks that start together are one operation -----


def test_a_parallel_group_is_one_operation_under_its_strictest_limits():
    first = _activity("A", max_wind=12.0)
    second = _activity(
        "B", max_wind=18.0, links=[Link(first.uid, LinkKind.START_TO_START)]
    )
    series = _year_series()
    inputs = linked_inputs(series, TaskSequence([first, second]))

    assert inputs.names == ["A + B"]
    assert inputs.n_ops == 1
    assert inputs.predecessors == [-1]
    # The group works only where both members do, so its row is their conjunction.
    rows = [
        workable_mask(series, task).astype(np.uint8) for task in (first, second)
    ]
    assert inputs.workable[0].tolist() == (rows[0] & rows[1]).tolist()
    assert any("6.4.4" in note and "one operation" in note for note in inputs.notes)


def test_a_group_follows_the_task_its_members_name():
    lead = _activity("Lead", duration=8.0)
    first = _activity("A", duration=4.0, links=[Link(lead.uid)])
    second = _activity(
        "B", duration=4.0, links=[Link(first.uid, LinkKind.START_TO_START)]
    )
    sequence = TaskSequence([lead, first, second])
    operations = chain_operations(sequence)
    # The group's own relation is the one link its members carry that is not a
    # start-to-start one; the link from B to A only says they begin together.
    assert [operation.name for operation in operations] == ["Lead", "A + B"]
    assert operations[1].link.predecessor == lead.uid
    assert operations[1].is_group is True
    assert operations[0].is_group is False
    assert linked_inputs(_short_series(), sequence).predecessors == [-1, 0]
    assert operation_names(sequence) == ["Lead", "A + B"]


def test_a_group_has_to_last_one_duration():
    first = _activity("A", duration=4.0)
    second = _activity(
        "B", duration=6.0, links=[Link(first.uid, LinkKind.START_TO_START)]
    )
    messages = unsupported_links(TaskSequence([first, second]))
    assert messages == []
    with pytest.raises(LinkedModelError, match="start together but last 4 h and 6 h") as exc:
        linked_inputs(_short_series(), TaskSequence([first, second]))
    assert '"A"' in str(exc.value) and '"B"' in str(exc.value)


def test_a_group_has_to_run_in_one_mode():
    first = _activity("A")
    second = _activity(
        "B",
        mode=ExecutionMode.CONTINUOUS,
        suspend=1.0,
        links=[Link(first.uid, LinkKind.START_TO_START)],
    )
    with pytest.raises(LinkedModelError, match="same mode"):
        linked_inputs(_short_series(), TaskSequence([first, second]))


def test_a_group_member_following_its_peer_is_a_cycle():
    # A group has one place in the plan because of this: a member that also follows
    # another member closes a cycle, which the sequence refuses before the model.
    first = _activity("A")
    second = _activity("B", links=[Link(first.uid, LinkKind.START_TO_START)])
    first.links = [Link(second.uid)]
    sequence = TaskSequence([first, second])
    assert any("cycle" in problem for problem in sequence.problems())
    with pytest.raises(LinkedModelError, match="cycle"):
        linked_inputs(_short_series(), sequence)


def test_a_group_may_be_the_second_half_of_a_coupled_pair():
    lead = _activity("Lead", duration=8.0)
    first = _activity(
        "A", duration=4.0, links=[Link(lead.uid, LinkKind.COUPLED)]
    )
    second = _activity(
        "B", duration=4.0, links=[Link(first.uid, LinkKind.START_TO_START)]
    )
    sequence = TaskSequence([lead, first, second])
    inputs = linked_inputs(_short_series(), sequence)
    assert inputs.names == ["Lead", "A + B"]
    assert inputs.coupled == [0, 1]
    assert any("6.4.3" in note for note in inputs.notes)


def test_combine_limits_takes_the_strictest_of_the_group():
    wide = _activity(
        "A", max_wind=18.0, table=HsTpTable([0.25, 0.75, 1.25], [5.0], [[True] * 3])
    )
    narrow = _activity(
        "B",
        max_wind=12.0,
        table=HsTpTable([0.25, 0.75, 1.25], [5.0], [[True, False, False]]),
    )
    combined = combine_limits([wide, narrow])
    assert combined.name == "A + B"
    assert combined.max_wind == 12.0  # the lowest of the group
    assert combined.max_current == 1.0
    assert combined.duration_hours == 1.0
    # The group works where both do: the narrow member's own bands are kept.
    assert combined.hs_tp_table.hs_thresholds.tolist() == [0.25, 0.75, 1.25]
    assert combined.hs_tp_table.workable.tolist() == [[True, False, False]]
    assert combine_limits([narrow], name="Alone").name == "Alone"


def test_combine_limits_keeps_every_members_bands():
    coarse = _activity(
        "A", table=HsTpTable([0.5, 1.5], [5.0, 7.0], [[True, True], [True, False]])
    )
    fine = _activity("B", table=HsTpTable([0.5, 1.0, 1.5], [5.0], [[True, True, True]]))
    combined = combine_limits([coarse, fine])
    assert combined.hs_tp_table.hs_thresholds.tolist() == [0.5, 1.0, 1.5]
    assert combined.hs_tp_table.tp_thresholds.tolist() == [5.0, 7.0]
    # The coarse member's last Tp band (7 m and above) is one cell of the joint
    # grid, and it is not workable in its upper half: the group may not work in that
    # cell until every part of it is workable for every member.
    workable = combined.hs_tp_table.workable
    assert workable.shape == (2, 3)
    assert workable[0].tolist() == [True, True, True]
    assert workable[1].tolist() == [True, False, False]


def test_an_unlinked_task_starts_with_the_project():
    first = _activity("A")
    second = _activity("B")
    inputs = linked_inputs(_short_series(), TaskSequence([first, second]))
    assert inputs.predecessors == [-1, -1]
    assert any("has no predecessor" in note for note in inputs.notes)


def test_a_continuous_task_carries_its_suspend_and_resume():
    task = _activity(
        "A", duration=8.0, mode=ExecutionMode.CONTINUOUS, suspend=2.0, resume=1.5
    )
    inputs = linked_inputs(_short_series(), TaskSequence([task]))
    assert inputs.modes == [1]
    assert inputs.suspend_hours == [2.0]
    assert inputs.resume_hours == [1.5]


def test_linked_inputs_keeps_the_timestep_of_the_record():
    series = _short_series()  # hourly
    task = _activity("A")
    assert linked_inputs(series, TaskSequence([task])).step_minutes == 60
    assert linked_inputs(series, TaskSequence([task]), step_minutes=60).step_minutes == 60
    # One sample is one step, so a step the file does not have would run the
    # record's clock at the wrong speed - the answer scales with it (a 3-hourly
    # record read at 60 min reports about half the downtime).
    with pytest.raises(LinkedModelError, match="has to be 60 min"):
        linked_inputs(series, TaskSequence([task]), step_minutes=180)

    three_hourly = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=16, freq="3h"),
        hs=np.full(16, 0.5),
        tp=np.full(16, 6.0),
        wind_speed=np.full(16, 5.0),
    )
    inputs = linked_inputs(three_hourly, TaskSequence([task]))
    assert inputs.step_minutes == 180
    with pytest.raises(LinkedModelError, match="3 h apart") as refused:
        linked_inputs(three_hourly, TaskSequence([task]), step_minutes=60)
    assert "180 min" in str(refused.value)


def test_a_resampled_coarse_record_runs_at_the_hour():
    """Roadmap §4: resampling is what lets a coarse hindcast run at 60 min."""
    three_hourly = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=9, freq="3h"),
        hs=np.full(9, 0.5),
        tp=np.full(9, 6.0),
        wind_speed=np.full(9, 5.0),
    )
    task = _activity("A", duration=4.0)
    # As measured, the record sets the timestep: a 4 h operation is one step of 3 h.
    assert linked_inputs(three_hourly, TaskSequence([task])).step_minutes == 180

    hourly = resample_hourly(three_hourly)
    inputs = linked_inputs(hourly, TaskSequence([task]))
    assert inputs.step_minutes == 60
    assert inputs.step_hours == pytest.approx(1.0)
    assert inputs.n_samples == 25  # 3 (9 - 1) + 1: the record's own span, no more
    # The clock now matches the step, so 60 min is accepted instead of refused.
    assert linked_inputs(hourly, TaskSequence([task]), step_minutes=60).step_minutes == 60
    with pytest.raises(LinkedModelError, match="has to be 60 min"):
        linked_inputs(hourly, TaskSequence([task]), step_minutes=180)


def test_linked_inputs_refuses_what_the_model_cannot_follow():
    series = _short_series()
    with pytest.raises(LinkedModelError, match="Load a metocean series first"):
        linked_inputs(None, TaskSequence())
    with pytest.raises(LinkedModelError, match="The sequence is empty"):
        linked_inputs(series, TaskSequence())

    broken = MetoceanSeries(
        timestamps=series.timestamps,
        hs=series.hs,
        tp=series.tp,
        wind_speed=series.wind_speed,
        issues=[ValidationIssue("error", "a gap")],
    )
    with pytest.raises(LinkedModelError, match="validation errors"):
        linked_inputs(broken, TaskSequence([_activity("A")]))

    first = _activity("A")
    second = _activity("B", links=[Link(first.uid, LinkKind.FINISH_TO_FINISH)])
    with pytest.raises(LinkedModelError, match="finish-to-finish"):
        linked_inputs(series, TaskSequence([first, second]))


# -- sections 6.3.2 and 6.3.3: the rules of the linked model ---------------


def _pair(workable_a, workable_b):
    """A model of two operations, B following A, from a record of 0/1 samples."""
    a = np.asarray(workable_a, dtype=np.uint8)
    b = np.asarray(workable_b, dtype=np.uint8)
    month = np.ones(a.size, dtype=np.int32)
    return MarkovCore().prepare(
        np.vstack([a, b]), month, 60, [1.0, 1.0], predecessor=[-1, 0]
    )


@needs_core
def test_influence_is_the_distance_to_the_next_zero():
    # A stops at sample 1, B's first stop comes at sample 4: two timesteps.
    model = _pair([1, 1, 0, 1, 1, 1, 1], [1, 1, 1, 1, 0, 1, 1])
    try:
        assert model.influence(0, 1).tolist() == [2]
    finally:
        model.close()


@needs_core
def test_a_second_stop_inside_the_period_discards_it():
    # From A's stop at 1 the window would reach B's 0 at 7 (five timesteps), but
    # A stops again at 4, inside that window, so the start is discarded
    # (figure 6.3). A's stop at 3 is the one that counts: three timesteps.
    model = _pair([1, 1, 0, 1, 0, 1, 1, 1, 1], [1, 1, 1, 1, 1, 1, 1, 0, 1])
    try:
        assert model.influence(0, 1).tolist() == [3]
    finally:
        model.close()


@needs_core
def test_the_cross_transition_is_equation_6_1():
    # Seven January samples, A = 1 1 1 1 0 0 0, B = 1 1 1 0 0 0 1:
    #   from a workable A, 3 of 4 stay workable -> P(1 -> 1) = 3/4
    #   from a stopped A,  1 of 3 recovers      -> P(0 -> 1) = 1/3
    model = _pair([1, 1, 1, 1, 0, 0, 0], [1, 1, 1, 0, 0, 0, 1])
    try:
        cross = model.cross(0, 1)
    finally:
        model.close()
    assert cross[0, 1, 1] == pytest.approx(0.75)
    assert cross[0, 1, 0] == pytest.approx(0.25)
    assert cross[0, 0, 1] == pytest.approx(1.0 / 3.0)
    assert cross[0, 0, 0] == pytest.approx(2.0 / 3.0)
    # A month without a sample of its own repeats the pooled record (December).
    assert cross[11, 1, 1] == pytest.approx(0.75)


@needs_core
def test_the_estimator_matches_the_numpy_reference():
    # The core's chain is the same count estimate_markov makes in NumPy: the
    # reference is kept so the C++ estimator cannot drift unnoticed.
    rng = np.random.default_rng(2026)
    periods = 8784
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=periods, freq="h"),
        hs=rng.gamma(2.0, 0.7, periods),
        tp=np.full(periods, 7.0),
        wind_speed=rng.gamma(2.0, 4.0, periods),
        current_speed=None,
    )
    task = _activity("A", max_wind=12.0, duration=6.0)
    inputs = linked_inputs(series, TaskSequence([task]))

    core = MarkovCore()
    with inputs.prepare(core) as model:
        pi1, p01, p11 = model.monthly(0)
    expected_pi1, expected_p01, expected_p11 = estimate_markov(
        series, workable_mask(series, task)
    )
    np.testing.assert_allclose(pi1, expected_pi1, atol=1e-12)
    np.testing.assert_allclose(p01, expected_p01, atol=1e-12)
    np.testing.assert_allclose(p11, expected_p11, atol=1e-12)


# -- section 6.3.4: the worked example of figure 6.6 -----------------------

#: The calendar month (1..12) of every hour of the simulated 365-day year.
_HOUR_MONTHS = np.repeat(
    np.arange(1, 13), [744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744]
).astype(np.int32)


def _chain(workable, durations):
    """A model of a straight sequence of operations from a year of hourly masks."""
    masks = np.vstack([np.asarray(row, dtype=np.uint8) for row in workable])
    return MarkovCore().prepare(
        masks,
        _HOUR_MONTHS,
        60,
        list(durations),
        predecessor=[-1] + list(range(masks.shape[0] - 1)),
    )


def _from_february() -> np.ndarray:
    """A mask that is stopped all January and workable from 1 February on."""
    mask = np.zeros(8760, dtype=np.uint8)
    mask[744:] = 1
    return mask


@needs_core
def test_figure_6_6_the_period_covers_the_next_operations():
    """The example of section 6.3.4 as a record, operation by operation.

    Figure 6.6 runs A -> B -> C -> D and states its four influence periods:
    D(A, B) = 5 covers the 1 h of B, D(A, C) covers the 3 h of C while
    D(B, C) falls inside what is left of it, and D(C, D) = 0. Each of those is
    a figure in the record below, and each of them decides the waiting time:

    * A is workable all January and needs 3 h: it works at once, so its single
      1 -> 0 transition is the turn of the month and every period is counted
      from 1 February;
    * B is stopped all January, so without the link it waits out the month -
      741 h - and with it the 5 h of D(A, B) are enough to finish at once;
    * C is stopped all January too, and the 20 h of D(A, C) cover its 3 h;
      D(B, C) = 15 ends at the same hour, and since B finishes an hour later
      than A, A's period is the longer of the two - figure 6.6's step 4: "the
      influence periods of operation A remain";
    * D collects D(C, D) = 0 and D(A, D) = 20, so it works inside the period
      of A and adds nothing either.
    """
    january = np.zeros(8760, dtype=np.uint8)
    january[:744] = 1  # A: workable in January only
    b = _from_february()
    b[749] = 0  # B: its first stop comes 5 h after A's, D(A, B) = 5
    c = _from_february()
    c[764] = 0  # C: 20 h after A's stop, D(A, C) = 20 and D(B, C) = 15
    d = _from_february()
    d[764] = 0  # D: 20 h after A's stop, and 0 h after C's one, D(C, D) = 0

    core = MarkovCore()
    model = _chain([january, b, c, d], [3.0, 1.0, 3.0, 2.0])
    try:
        assert model.influence(0, 1).tolist() == [5]  # D(A, B)
        assert model.influence(0, 2).tolist() == [20]  # D(A, C)
        assert model.influence(1, 2).tolist() == [15]  # D(B, C), ending with A's
        assert model.influence(2, 3).tolist() == [0]  # D(C, D) = 0
        assert model.influence(0, 3).tolist() == [20]  # D(A, D)
        linked = core.run(model, years=5, start_step=0, seed=17)
        independent = core.run(model, years=5, start_step=0, seed=17, linked=False)
    finally:
        model.close()

    # Every operation works without an hour of waiting, which is the rule the
    # example demonstrates: B, C and D are held inside the periods of A. The
    # 4 h of A and the 2 h of D in figure 6.6 belong to that figure's own draw
    # of symbols; with deterministic chains the sample path is this one.
    np.testing.assert_allclose(linked["downtime"], 0.0)
    np.testing.assert_allclose(linked["total"], 0.0)
    np.testing.assert_allclose(linked["project"], 3.0 + 1.0 + 3.0 + 2.0)
    # Without the link B is stopped all January and waits 741 h for February,
    # which is what the influence period of A removes.
    np.testing.assert_allclose(independent["downtime"][:, 1], 741.0)
    assert linked["total"][0] < independent["total"][0]


@needs_core
def test_figure_6_6_a_period_that_ran_out_leaves_the_cross_transition():
    """Step 6 of the example: "the influence period of D(A, D) had finished".

    D(A, D) is a window in project time, not a budget that waits for D: it
    starts when A stops and runs out five timesteps later, while D only starts
    after the 100 h of B and cannot work in January. D therefore waits until
    1 February - 643 h - exactly as it does without the link, and its first
    symbol comes from the cross-transition P(C -> D) of equation 6.1 rather
    than from an influence period that no longer exists.
    """
    january = np.zeros(8760, dtype=np.uint8)
    january[:744] = 1  # A: workable in January only
    b = np.ones(8760, dtype=np.uint8)  # B: workable all year, 100 h long
    d = _from_february()
    d[749] = 0  # D: its first stop comes 5 h after A's, D(A, D) = 5

    core = MarkovCore()
    model = _chain([january, b, d], [1.0, 100.0, 1.0])
    try:
        assert model.influence(0, 2).tolist() == [5]
        linked = core.run(model, years=3, start_step=0, seed=23)
        independent = core.run(model, years=3, start_step=0, seed=23, linked=False)
    finally:
        model.close()

    # A works at 00:00 for 1 h, B for the next 100 h, so D starts at 05:00 on
    # 2 January, 99 h after the period of A ended, and waits for 1 February:
    # 744 - 101 = 643 h.
    np.testing.assert_allclose(linked["downtime"][:, 2], 744.0 - 101.0)
    np.testing.assert_allclose(linked["downtime"][:, :2], 0.0)
    np.testing.assert_allclose(linked["downtime"], independent["downtime"])
    np.testing.assert_allclose(linked["project"], 1.0 + 100.0 + 1.0 + 643.0)


# -- section 6.4.3: the joint four-state chain of a coupled pair -----------


def _coupled_pair(workable_a, workable_b):
    """A model of a coupled pair: B starts the timestep A ends."""
    a = np.asarray(workable_a, dtype=np.uint8)
    b = np.asarray(workable_b, dtype=np.uint8)
    month = np.ones(a.size, dtype=np.int32)
    return MarkovCore().prepare(
        np.vstack([a, b]), month, 60, [1.0, 1.0], predecessor=[-1, 0], coupled=[0, 1]
    )


@needs_core
def test_the_joint_chain_is_counted_by_hand():
    # A = 1 1 1 0 0 1 1 1, B = 1 1 0 0 1 1 1 1: the joint state 2a + b runs
    # 3 3 2 0 1 3 3 3, so [1 1] -> [1 1] three times and [1 1] -> [1 0] once,
    # and the pair sits in [1 1] in five samples of the eight.
    model = _coupled_pair([1, 1, 1, 0, 0, 1, 1, 1], [1, 1, 0, 0, 1, 1, 1, 1])
    try:
        probabilities, initial = model.coupled(0, 1)
        assert model.n_coupled == 1
    finally:
        model.close()

    assert probabilities.shape == (12, 4, 4)
    assert probabilities[0, 3, 3] == pytest.approx(0.75)
    assert probabilities[0, 3, 2] == pytest.approx(0.25)
    assert probabilities[0, 2, 0] == pytest.approx(1.0)
    assert probabilities[0, 0, 1] == pytest.approx(1.0)
    assert probabilities[0, 1, 3] == pytest.approx(1.0)
    # A month without a sample of its own repeats the pooled record (December).
    assert probabilities[11, 3, 3] == pytest.approx(0.75)
    assert initial[0, 3] == pytest.approx(5.0 / 8.0)
    assert initial[0, 2] == pytest.approx(1.0 / 8.0)


@needs_core
def test_a_pair_the_sequence_does_not_couple_has_no_joint_chain():
    model = _pair([1, 1, 0, 1], [1, 1, 1, 0])
    try:
        with pytest.raises(MarkovCoreError):
            model.coupled(0, 1)
        assert model.n_coupled == 0
    finally:
        model.close()


@needs_core
def test_a_coupled_pair_finishes_back_to_back():
    # A is stopped all January, B is workable all year: the pair waits in [0 1]
    # through January and works from 1 February on. Started on 1 February with
    # 24 h each, the first operation ends on 1 February at 23:00 and the second
    # one on 2 February at 23:00 - 48 timesteps, and neither of them waits.
    masks = np.ones((2, 8760), dtype=np.uint8)
    masks[0, :744] = 0
    core = MarkovCore()
    with core.prepare(
        masks, _HOUR_MONTHS, 60, [24.0, 24.0], predecessor=[-1, 0], coupled=[0, 1]
    ) as model:
        result = core.run(model, years=1, start_step=744, seed=11)
    np.testing.assert_allclose(result["downtime"][0], 0.0, atol=1e-9)
    assert result["project"][0] == pytest.approx(48.0)


@needs_core
def test_linked_inputs_carries_the_coupling_to_the_core():
    series = _short_series()
    first = _activity("A", duration=12.0)
    second = _activity("B", duration=4.0, links=[Link(first.uid, LinkKind.COUPLED)])
    inputs = linked_inputs(series, TaskSequence([first, second]))
    with inputs.prepare(MarkovCore()) as model:
        assert model.n_coupled == 1
        probabilities, initial = model.coupled(0, 1)
    assert probabilities.shape == (12, 4, 4)
    assert initial.shape == (12, 4)


# -- the sequence as a whole -----------------------------------------------


@needs_core
def test_the_link_removes_the_wait_of_the_next_operation():
    # A waits out February (the simulated year has 28 days of it) and cannot fit
    # its 745 h into March either, so it finishes on 1 April at 00:00. B cannot
    # work in April at all: with the link, D(A, B) - 1 February to 1 April,
    # 1440 h - covers April and B finishes at once; without it, B waits out the
    # 719 hours April has left.
    series = _year_series()
    first = _activity("A", max_wind=20.0, duration=745.0)
    second = _activity("B", table=SHALLOW, duration=24.0, links=[Link(first.uid)])
    inputs = linked_inputs(series, TaskSequence([first, second]))
    assert inputs.predecessors == [-1, 0]

    core = MarkovCore()
    with inputs.prepare(core) as model:
        periods = model.influence(0, 1)
        linked = core.run(model, years=10, start_step=0, seed=11)
        independent = core.run(model, years=10, start_step=0, seed=11, linked=False)

    assert periods.min() == 1440
    np.testing.assert_allclose(linked["downtime"][:, 0], 1416.0)
    np.testing.assert_allclose(linked["downtime"][:, 1], 0.0)
    np.testing.assert_allclose(independent["downtime"][:, 1], 719.0)
    assert linked["total"][0] < independent["total"][0]


@needs_core
def test_a_censored_year_is_counted_and_left_out():
    core = MarkovCore()
    month = np.ones(24, dtype=np.int32)
    workable = np.zeros((1, 24), dtype=np.uint8)  # never workable
    with core.prepare(workable, month, 60, [1.0]) as model:
        result = core.run(model, years=3, start_step=0, seed=1)
    assert result["censored"] == 3
    assert np.all(np.isnan(result["total"]))
    assert np.all(np.isnan(result["project"]))
    with pytest.raises(MarkovCoreError):
        downtime_table(core, result["total"], step_hours=1.0)


@needs_core
def test_the_same_seed_repeats_a_stochastic_run():
    rng = np.random.default_rng(7)
    month = np.repeat(np.arange(1, 13), 732).astype(np.int32)
    workable = (rng.random((1, month.size)) < 0.85).astype(np.uint8)
    core = MarkovCore()
    with core.prepare(workable, month, 60, [12.0]) as model:
        first = core.run(model, years=200, start_step=0, seed=99)
        second = core.run(model, years=200, start_step=0, seed=99)
        other = core.run(model, years=200, start_step=0, seed=100)
    np.testing.assert_array_equal(first["total"], second["total"])
    assert not np.allclose(first["total"], other["total"])


@needs_core
def test_the_runtime_budget_is_milliseconds():
    # Three operations, a year of hourly steps, a thousand years: the tab runs
    # this on every click, so it has to stay well inside a second.
    series = _year_series()
    first = _activity("A", max_wind=20.0, duration=120.0)
    second = _activity("B", table=SHALLOW, duration=48.0, links=[Link(first.uid)])
    third = _activity("C", duration=24.0, links=[Link(second.uid)])
    inputs = linked_inputs(series, TaskSequence([first, second, third]))

    core = MarkovCore()
    with inputs.prepare(core) as model:
        result = core.run(
            model, years=1000, start_step=start_step(1, 1, 0, 60), seed=5
        )
    assert result["censored"] == 0
    assert result["steps"] > 100_000
    assert result["elapsed_ms"] < 2000
    assert np.all(np.isfinite(result["total"]))


# -- the table of section 4.4 ----------------------------------------------


@needs_core
def test_downtime_table_dkw_band_matches_equation_4_3():
    core = MarkovCore()
    samples = np.linspace(0.0, 500.0, 1000)
    table = downtime_table(core, samples, step_hours=10.0)
    assert table.n == 1000
    assert table.epsilon == pytest.approx(np.sqrt(np.log(40.0) / 1000), rel=1e-12)

    tight = downtime_table(core, samples, step_hours=10.0, tight=True)
    assert tight.epsilon == pytest.approx(np.sqrt(np.log(40.0) / 2000), rel=1e-12)
    assert tight.epsilon < table.epsilon

    p50 = table.at(50)
    assert p50.low <= p50.downtime <= p50.high
    assert p50.downtime == pytest.approx(250.0, abs=2.0)


def test_percentiles_invert_the_band():
    downtime = np.arange(0, 11, dtype=float)
    probability = np.array([0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
    lower = np.array([0.0, 0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9])
    upper = np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.0])
    table = DowntimeTable(downtime, probability, lower, upper, n=10)

    p50 = table.at(50)
    assert p50.level == 50.0
    assert p50.downtime == 5.0
    assert p50.low == 4.0  # first row whose upper bound reaches 50 %
    assert p50.high == 6.0  # last row whose lower bound does not exceed it
    assert p50.text() == "5 h (4 - 6 h)"
    assert [percentile.level for percentile in table.percentiles()] == [50.0, 80.0, 90.0]
    assert table.epsilon == pytest.approx(np.sqrt(np.log(40.0) / 10))


# -- the table as a file (roadmap §8) ---------------------------------------


def test_the_downtime_table_is_written_as_percentages(tmp_path):
    """The CSV reads like the table: the same four headers, the same two decimals."""
    downtime = np.array([0.0, 1.0, 2.0, 3.0])
    table = DowntimeTable(
        downtime,
        np.array([0.0, 0.25, 0.75, 1.0]),
        np.array([0.0, 0.1, 0.5, 0.9]),
        np.array([0.1, 0.5, 0.9, 1.0]),
        n=1000,
        step_hours=1.0,
    )

    frame = downtime_frame(table)
    assert list(frame.columns) == list(DOWNTIME_HEADERS)
    assert len(frame) == table.downtime.size  # one row per band, no index column

    target = write_csv_frame(frame, tmp_path / "downtime_total.csv")
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[0] == (
        "Downtime (h),Cumulative probability,95 % lower bound,95 % upper bound"
    )
    # Percent, two decimals - the text on screen, not the 0 ... 1 of the samples.
    assert lines[1] == "0.0,0.00,0.00,10.00"
    assert lines[-1] == "3.0,100.00,90.00,100.00"

    back = pd.read_csv(target)
    np.testing.assert_allclose(back["Downtime (h)"], table.downtime)
    np.testing.assert_allclose(
        back["Cumulative probability"], table.probability * 100.0
    )
    np.testing.assert_allclose(back["95 % lower bound"], table.lower * 100.0)
    np.testing.assert_allclose(back["95 % upper bound"], table.upper * 100.0)


def test_the_monthly_analysis_is_written_one_row_per_point(tmp_path):
    """The CSV of the monthly frame: a row per point, the table's headers and digits."""
    points = month_points(3)  # 1st, 11th and 21st of a 31-day month
    downtime = np.linspace(0.0, 35.0, 36).reshape(12, 3)
    waiting = np.linspace(0.0, 11.0, 36).reshape(12, 3)
    workability = np.full((12, 3), 87.5)

    frame = monthly_frame(downtime, waiting, workability, points)
    assert list(frame.columns) == list(MONTHLY_HEADERS)
    assert len(frame) == 36  # twelve months of three points each
    # The point is spelled out in the file: a data file outlives an abbreviation.
    assert list(frame[MONTHLY_HEADERS[0]])[:3] == [
        "1 January",
        "11 January",
        "21 January",
    ]
    assert frame[MONTHLY_HEADERS[0]].iloc[3] == "1 February"  # 28 days: 1, 10, 19
    assert frame[MONTHLY_HEADERS[1]].iloc[0] == pytest.approx(0.0)
    assert frame[MONTHLY_HEADERS[1]].iloc[-1] == pytest.approx(35.0)
    assert frame[MONTHLY_HEADERS[2]].iloc[0] == pytest.approx(0.0)
    # The workability is written in percent, as its header says.
    assert frame[MONTHLY_HEADERS[3]].iloc[0] == pytest.approx(87.5)
    # A point no year answered is an empty cell, not a zero.
    blank = downtime.copy()
    blank[0, 0] = np.nan
    gap = monthly_frame(blank, waiting, workability, points)
    assert gap[MONTHLY_HEADERS[1]].isna().iloc[0]

    target = write_csv_frame(frame, tmp_path / "monthly_project.csv")
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "Month,Downtime (h),Window Waiting (h),Workability (%)"
    assert lines[1] == "1 January,0.0,0.0,87.5"
    assert lines[-1] == "21 December,35.0,11.0,87.5"

    # The columns are numbers, not text: a diagnostic file is read to be summed
    # and plotted, and every digit the table shows survives the round trip.
    back = pd.read_csv(target)
    np.testing.assert_allclose(back[MONTHLY_HEADERS[1]], downtime.ravel(), atol=5e-3)
    np.testing.assert_allclose(back[MONTHLY_HEADERS[2]], waiting.ravel(), atol=5e-3)
    assert back[MONTHLY_HEADERS[1]].dtype.kind == "f"
    # A grid whose point count does not match the days is refused by name.
    with pytest.raises(ValueError):
        monthly_frame(downtime[:, :2], waiting, workability, points)
