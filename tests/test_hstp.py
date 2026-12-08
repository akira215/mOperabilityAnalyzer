import numpy as np
import pandas as pd
import pytest

from app.analysis.exceedance import FULL_YEAR_BEGIN, FULL_YEAR_END
from app.analysis.hstp import (
    HS_STEP,
    TP_STEP,
    hs_tp_table,
    hstp_frame,
)
from app.models.metocean import MetoceanSeries


def _series(hs=None, tp=None):
    """Hourly series holding only the arrays that are given."""
    arrays = [values for values in (hs, tp) if values is not None]
    count = len(arrays[0]) if arrays else 1
    return MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=count, freq="h"),
        hs=None if hs is None else np.asarray(hs, dtype=float),
        tp=None if tp is None else np.asarray(tp, dtype=float),
        wind_speed=None,
    )


def test_the_defaults_are_the_hs_step_of_the_exceedance_tab_and_one_second():
    assert (HS_STEP, TP_STEP) == (0.25, 1.0)
    table = hs_tp_table(_series([1.0], [6.0]))
    assert table.hs_step == 0.25
    assert table.tp_step == 1.0


def test_a_cell_is_the_share_of_the_record_in_that_pair_of_bands():
    table = hs_tp_table(_series([1.0, 1.0, 2.0, 2.0], [6.0, 7.0, 6.0, 7.0]))
    assert table.sample_count == 4
    assert table.hs_count == 9  # 0-0.25 ... 2-2.25
    assert table.tp_count == 8  # 0-1 ... 7-8
    assert table.hs_labels[4] == "1-1.25"
    assert table.tp_labels[6] == "6-7"
    # The four samples sit one in each corner of the 1-2 m / 6-8 s block.
    assert table.percentages[4, 6] == 25.0
    assert table.percentages[4, 7] == 25.0
    assert table.percentages[8, 6] == 25.0
    assert table.percentages[8, 7] == 25.0
    assert table.percentages.sum() == pytest.approx(100.0)
    # A row adds up to its total: the share of the whole Hs band, any period.
    np.testing.assert_allclose(table.percentages.sum(axis=1), table.hs_totals)
    np.testing.assert_allclose(table.hs_totals, [0, 0, 0, 0, 50, 0, 0, 0, 50])
    np.testing.assert_allclose(table.tp_totals[6:8], [50, 50])
    assert "4 sample(s) with both values" in table.summary()


def test_samples_missing_one_of_the_two_values_are_left_out():
    table = hs_tp_table(
        _series([1.0, np.nan, 2.0, 3.0], [6.0, 6.0, np.nan, 7.0])
    )
    assert table.sample_count == 2
    assert table.ignored == 2
    assert table.hs_maximum == 3.0
    assert table.tp_maximum == 7.0
    assert table.percentages[4, 6] == 50.0  # 1.0 m / 6.0 s
    assert table.percentages[12, 7] == 50.0  # 3.0 m / 7.0 s
    assert "2 sample(s) without both values ignored" in table.summary()


def test_a_sample_on_a_boundary_belongs_to_the_upper_bands():
    table = hs_tp_table(_series([0.25, 0.5], [6.0, 7.0]))
    assert table.percentages[1, 6] == 50.0  # Hs 0.25-0.5, Tp 6-7
    assert table.percentages[2, 7] == 50.0  # Hs 0.5-0.75, Tp 7-8


def test_the_steps_change_the_grid():
    series = _series([1.0, 2.0], [6.0, 8.0])
    table = hs_tp_table(series, hs_step=1.0, tp_step=2.0)
    assert table.hs_count == 3  # 0-1, 1-2, 2-3
    assert table.tp_count == 5  # 0-2 ... 8-10
    assert table.hs_labels == ("0-1", "1-2", "2-3")
    assert table.percentages[1, 3] == 50.0  # Hs 1-2, Tp 6-8
    assert table.percentages[2, 4] == 50.0  # Hs 2-3, Tp 8-10

    # The exceedance tab's Hs default gives the same rows for the same data.
    assert hs_tp_table(series, hs_step=HS_STEP).hs_count == 9


@pytest.mark.parametrize("step", [0.0, -1.0, float("nan")])
def test_a_non_positive_step_is_rejected(step):
    series = _series([1.0], [6.0])
    with pytest.raises(ValueError, match="Hs range step must be a positive"):
        hs_tp_table(series, hs_step=step)
    with pytest.raises(ValueError, match="Tp range step must be a positive"):
        hs_tp_table(series, tp_step=step)


def test_both_quantities_are_needed():
    with pytest.raises(ValueError, match="both"):
        hs_tp_table(_series([1.0]))
    with pytest.raises(ValueError, match="both"):
        hs_tp_table(_series(tp=[6.0]))
    with pytest.raises(ValueError, match="both"):
        hs_tp_table(None)


def test_an_empty_table_has_no_band():
    table = hs_tp_table(_series([np.nan], [np.nan]))
    assert table.sample_count == 0
    assert table.hs_count == 0
    assert table.tp_count == 0
    assert table.percentages.size == 0
    assert table.hs_labels == ()
    assert table.tp_labels == ()
    assert table.summary() == (
        "No sample carries both Hs and Tp. "
        "1 sample(s) without both values ignored."
    )


def test_the_frame_holds_the_table_as_it_is_displayed():
    table = hs_tp_table(_series([1.0, 2.0], [6.0, 8.0]), hs_step=1.0, tp_step=2.0)
    frame = hstp_frame(table)
    assert list(frame.columns) == [
        "Hs (m) lower",
        "Hs (m) upper",
        "Tp (s) 0-2",
        "Tp (s) 2-4",
        "Tp (s) 4-6",
        "Tp (s) 6-8",
        "Tp (s) 8-10",
        "Total",
    ]
    assert frame["Hs (m) lower"].tolist() == [0.0, 1.0, 2.0]
    assert frame["Hs (m) upper"].tolist() == [1.0, 2.0, 3.0]
    assert frame["Tp (s) 6-8"].tolist() == [0.0, 50.0, 0.0]
    assert frame["Total"].tolist() == [0.0, 50.0, 50.0]


def test_the_frame_of_an_empty_table_has_no_row():
    frame = hstp_frame(hs_tp_table(_series([np.nan], [np.nan])))
    assert len(frame) == 0
    assert list(frame.columns) == ["Hs (m) lower", "Hs (m) upper", "Total"]


def _dated(hs, tp, stamps):
    """Series with the timestamps given, so a period can pick days of a year."""
    return MetoceanSeries(
        timestamps=pd.to_datetime(stamps),
        hs=np.asarray(hs, dtype=float),
        tp=np.asarray(tp, dtype=float),
        wind_speed=None,
    )


def test_a_period_picks_the_same_days_of_every_year():
    """The range is a month/day one: 15 March of *every* year of the record."""
    series = _dated(
        [1.0, 2.0, 9.0, 4.0],
        [6.0, 7.0, 8.0, 9.0],
        [
            "2020-03-15 06:00",
            "2021-03-15 06:00",
            "2020-07-01 00:00",
            "2021-03-16 00:00",
        ],
    )
    table = hs_tp_table(series, begin=(3, 15), end=(3, 15))
    assert table.sample_count == 2
    assert table.period_count == 2
    assert (table.hs_maximum, table.tp_maximum) == (2.0, 7.0)
    assert (table.begin, table.end) == ((3, 15), (3, 15))
    assert table.is_full_year is False
    assert table.period_label == "15 March"
    assert "2 sample(s) with both values on 15 March of every year" in table.summary()
    # The cells are relative to the two samples the period kept.
    assert table.percentages.sum() == pytest.approx(100.0)


def test_a_period_keeps_both_of_its_ends():
    series = _dated(
        [4.0, 1.0, 2.0, 3.0],
        [9.0, 6.0, 7.0, 8.0],
        [
            "2019-12-31 23:00",
            "2020-01-01 00:00",
            "2020-01-15 23:00",
            "2020-01-16 00:00",
        ],
    )
    table = hs_tp_table(series, begin=(1, 1), end=(1, 15))
    assert table.sample_count == 2  # the 1st and the 15th, not the 16th nor December
    assert (table.hs_maximum, table.tp_maximum) == (2.0, 7.0)
    assert "from 1 January to 15 January of every year" in table.summary()


def test_the_full_year_is_the_default_and_spells_itself_out():
    series = _series([1.0, 2.0], [6.0, 7.0])
    default = hs_tp_table(series)
    spelled = hs_tp_table(series, begin=FULL_YEAR_BEGIN, end=FULL_YEAR_END)
    np.testing.assert_allclose(default.percentages, spelled.percentages)
    np.testing.assert_allclose(default.hs_totals, spelled.hs_totals)
    assert default.summary() == spelled.summary()
    assert default.is_full_year is True
    assert "of every year" not in default.summary()


def test_a_leap_day_is_a_day_of_the_year():
    series = _dated([1.0, 3.0], [6.0, 7.0], ["2020-02-29 00:00", "2021-02-28 00:00"])
    only_leap = hs_tp_table(series, begin=(2, 29), end=(2, 29))
    assert (only_leap.sample_count, only_leap.hs_maximum) == (1, 1.0)
    # A period that stops on 28 February leaves the leap day out.
    short_february = hs_tp_table(series, begin=(1, 1), end=(2, 28))
    assert (short_february.sample_count, short_february.hs_maximum) == (1, 3.0)


def test_a_period_that_is_not_two_days_in_order_is_refused():
    series = _series([1.0], [6.0])
    with pytest.raises(ValueError, match="ends before it begins"):
        hs_tp_table(series, begin=(5, 1), end=(4, 30))
    with pytest.raises(ValueError, match="not a day of the year"):
        hs_tp_table(series, begin=(2, 30), end=(3, 1))


def test_a_sample_without_a_readable_date_belongs_to_no_period():
    series = MetoceanSeries(
        timestamps=pd.DatetimeIndex(["2020-01-05 00:00", None, "2020-01-06 00:00"]),
        hs=np.array([1.0, 2.0, np.nan]),
        tp=np.array([6.0, 7.0, 8.0]),
        wind_speed=None,
    )
    table = hs_tp_table(series)
    assert table.sample_count == 1
    assert table.ignored == 1  # the 6th carries no Hs
    assert table.period_count == 2


def test_the_bands_follow_the_period():
    series = _dated(
        [1.0, 1.5, 2.0],
        [6.0, 6.0, 6.0],
        ["2020-05-01 00:00", "2020-05-02 00:00", "2020-09-01 00:00"],
    )
    whole = hs_tp_table(series, hs_step=1.0, tp_step=2.0)
    assert whole.hs_count == 3  # 0-1, 1-2, 2-3
    narrow = hs_tp_table(series, hs_step=1.0, tp_step=2.0, begin=(1, 1), end=(6, 30))
    assert narrow.hs_count == 2  # 2 m is out of the period
    assert narrow.hs_maximum == 1.5
    assert narrow.tp_totals.sum() == pytest.approx(100.0)
