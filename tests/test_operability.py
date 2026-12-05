import numpy as np
import pandas as pd
import pytest

from app.analysis.operability import estimate_markov, workable_mask
from app.models.activity import Activity, HsTpTable
from app.models.metocean import MetoceanSeries


def _series(hs, tp, wind, current=None, start="2020-01-01", freq="h"):
    n = len(hs)
    timestamps = pd.date_range(start, periods=n, freq=freq)
    return MetoceanSeries(
        timestamps=timestamps,
        hs=np.asarray(hs, dtype=float),
        tp=np.asarray(tp, dtype=float),
        wind_speed=np.asarray(wind, dtype=float),
        current_speed=None if current is None else np.asarray(current, dtype=float),
    )


def _activity(max_wind=10.0, max_current=1.0):
    table = HsTpTable([0.0, 2.0], [5.0, 10.0], np.array([[True, True], [True, True]]))
    return Activity("t", table, max_current=max_current, max_wind=max_wind, duration_hours=1)


def test_workable_mask_wind_limit():
    series = _series([0.5, 0.5, 0.5], [6, 6, 6], [5, 20, 5])
    mask = workable_mask(series, _activity())
    assert mask.tolist() == [True, False, True]


def test_workable_mask_current_limit():
    series = _series([0.5, 0.5, 0.5], [6, 6, 6], [5, 5, 5], current=[0.5, 2.0, 0.5])
    mask = workable_mask(series, _activity())
    assert mask.tolist() == [True, False, True]


def test_estimate_markov_all_true():
    series = _series(np.ones(48), np.ones(48) * 6, np.ones(48))
    mask = np.ones(48, dtype=bool)
    pi1, p01, p11 = estimate_markov(series, mask)
    assert pi1.shape == (12,) and p01.shape == (12,) and p11.shape == (12,)
    assert pi1[0] == pytest.approx(1.0)
    assert p11[0] == pytest.approx(1.0)
    assert p01[0] == pytest.approx(0.0)
    # Months other than January have no samples.
    assert np.all(pi1[1:] == 0.0)


def test_estimate_markov_length_mismatch():
    series = _series(np.ones(5), np.ones(5) * 6, np.ones(5))
    with pytest.raises(ValueError):
        estimate_markov(series, np.ones(4, dtype=bool))


def test_workable_mask_ignores_not_available_variables():
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
        hs=None,
        tp=None,
        wind_speed=None,
        current_speed=None,
    )
    mask = workable_mask(series, _activity(max_wind=0.0, max_current=0.0))
    assert mask.tolist() == [True, True, True]


def test_workable_mask_applies_wind_when_hs_and_tp_absent():
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
        hs=None,
        tp=None,
        wind_speed=np.array([5.0, 20.0, 5.0]),
        current_speed=None,
    )
    mask = workable_mask(series, _activity(max_wind=10.0))
    assert mask.tolist() == [True, False, True]


def test_workable_mask_skips_sea_state_when_tp_missing():
    table = HsTpTable(
        [0.0, 2.0], [5.0, 10.0], np.array([[False, False], [True, True]])
    )
    activity = Activity(
        "t", table, max_current=1.0, max_wind=10.0, duration_hours=1
    )
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
        hs=np.array([100.0, 100.0]),  # beyond all thresholds: would be False
        tp=None,
        wind_speed=np.array([5.0, 5.0]),
    )
    mask = workable_mask(series, activity)
    assert mask.tolist() == [True, True]
