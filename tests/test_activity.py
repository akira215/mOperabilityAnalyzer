import numpy as np
import pytest

from app.models.activity import Activity, HsTpTable, band_centres, band_edges


def test_hstp_rejects_wrong_shape():
    with pytest.raises(ValueError):
        HsTpTable([0.0, 1.0], [5.0, 10.0], np.zeros((3, 2), dtype=bool))


def test_hstp_rejects_unsorted():
    with pytest.raises(ValueError):
        HsTpTable([1.0, 0.0], [5.0, 10.0], np.zeros((2, 2), dtype=bool))


def test_hstp_band_lookup():
    # The thresholds are band centres, so the edge between two of them sits half way and
    # a sea state is answered by the band it falls in.
    table = HsTpTable(
        [0.0, 1.0, 2.0],
        [5.0, 10.0],
        np.array([[True, True, False], [True, False, False]]),
    )
    assert table.is_workable(0.1, 5.2) is True  # hs in band 0, tp in band 0 -> True
    assert table.is_workable(2.0, 9.9) is False  # hs in band 2, tp in band 1 -> False
    assert table.is_workable(0.9, 5.1) is True  # hs in band 1, tp in band 0 -> True
    assert table.is_workable(1.9, 5.1) is False  # hs in band 2, tp in band 0 -> False


def test_hstp_band_edges_are_one_step_apart():
    assert band_edges(0.0, 4.0, 1.0) == [0.0, 1.0, 2.0, 3.0, 4.0]
    # A step that does not divide the range still gets bands of one width, the last one
    # covering the maximum instead of being cut to it.
    assert band_edges(0.0, 4.0, 1.5) == [0.0, 1.5, 3.0, 4.5]
    assert band_edges(0.5, 0.5, 1.0) == [0.5, 1.5]  # a single value is one band
    assert band_centres(band_edges(0.0, 4.0, 1.0)).tolist() == [0.5, 1.5, 2.5, 3.5]


def test_a_sea_state_on_an_edge_belongs_to_the_band_above():
    table = HsTpTable([0.5, 1.5, 2.5], [7.0], np.array([[False, True, False]]))
    assert table.is_workable(0.99, 7.0) is False
    assert table.is_workable(1.0, 7.0) is True  # the 1 - 2 m band starts here
    assert table.is_workable(1.99, 7.0) is True
    assert table.is_workable(2.0, 7.0) is False  # the next band starts here


def every_sea_state():
    return HsTpTable.all_workable(1.0, hs_step=0.25, max_tp=20.0, tp_step=1.0)


def up_to_one_metre():
    hs = band_centres(band_edges(0.0, 5.5, 0.25))
    tp = band_centres(band_edges(0.0, 20.0, 1.0))
    workable = np.ones((tp.size, hs.size), dtype=bool)
    workable[:, hs >= 1.0] = False
    return HsTpTable(hs, tp, workable)


def test_all_workable():
    table = HsTpTable.all_workable(2.0, hs_step=0.5)
    assert table.shape[0] > 0
    assert table.is_workable(0.0, 0.0) is True
    assert table.is_workable(2.0, 20.0) is True


def test_all_workable_is_not_an_hs_limit():
    # all_workable() stops its bands at max_hs and the lookup clamps everything above
    # the last centre into the last band, so it is workable in any sea state: it builds
    # an axis, not an "Hs at most max_hs" limit. A limit needs bands that cover the
    # record, with the cells above it cleared - otherwise a 40 m/s wind and a 6 h task
    # would come out as no downtime at all.
    assert every_sea_state().is_workable(4.0, 12.0) is True
    assert up_to_one_metre().is_workable(0.9, 12.0) is True
    assert up_to_one_metre().is_workable(1.1, 12.0) is False
    assert up_to_one_metre().is_workable(4.0, 12.0) is False  # and it does not vanish


def test_activity_validation():
    table = HsTpTable.all_workable(2.0)
    activity = Activity(
        "Boat transfer", table, max_current=1.0, max_wind=10.0, duration_hours=6
    )
    assert activity.duration_hours == 6
    with pytest.raises(ValueError):
        Activity("", table, 1.0, 10.0, 6)
    with pytest.raises(ValueError):
        Activity("x", table, 1.0, 10.0, 0)
    with pytest.raises(ValueError):
        Activity("x", table, -1.0, 10.0, 6)


def test_activity_sample_workable():
    table = HsTpTable([0.0, 2.0], [5.0, 10.0], np.array([[True, True], [True, True]]))
    activity = Activity("x", table, max_current=1.0, max_wind=10.0, duration_hours=1)
    assert activity.sample_workable(0.5, 6.0, 5.0) is True
    assert activity.sample_workable(0.5, 6.0, 20.0) is False
    assert activity.sample_workable(0.5, 6.0, 5.0, current_speed=2.0) is False
