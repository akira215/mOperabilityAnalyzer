import numpy as np
import pandas as pd
import pytest

from app.analysis.exceedance import (
    EXCEEDANCE_FIELDS,
    FULL_YEAR_BEGIN,
    FULL_YEAR_END,
    available_fields,
    band_indices,
    band_percentages,
    checked_period,
    day_key,
    day_label,
    exceedance_frame,
    exceeding_percentages,
    field_spec,
    monthly_exceedance,
    period_label,
    period_mask,
    range_edges,
    range_labels,
)
from app.models.metocean import MetoceanSeries


def _series(hs=None, wind=None, current=None, start="2020-01-01", freq="h"):
    """Hourly series (January) holding only the arrays that are given."""
    arrays = [values for values in (hs, wind, current) if values is not None]
    n = len(arrays[0])
    return MetoceanSeries(
        timestamps=pd.date_range(start, periods=n, freq=freq),
        hs=None if hs is None else np.asarray(hs, dtype=float),
        tp=None,
        wind_speed=None if wind is None else np.asarray(wind, dtype=float),
        current_speed=None if current is None else np.asarray(current, dtype=float),
    )


def test_each_variable_has_its_own_default_step():
    assert [name for name, _l, _u, _s in EXCEEDANCE_FIELDS] == [
        "hs",
        "wind_speed",
        "current_speed",
    ]
    assert field_spec("hs") == ("Hs", "m", 0.25)
    assert field_spec("wind_speed") == ("Windspeed", "m/s", 0.5)
    assert field_spec("current_speed") == ("Current", "m/s", 0.5)


def test_wave_period_has_no_exceedance_definition():
    with pytest.raises(ValueError, match="exceedance"):
        field_spec("tp")


def test_range_edges_cover_the_maximum_and_stop_above_it():
    assert range_edges(0.62, 0.25).tolist() == [0.0, 0.25, 0.5, 0.75]
    assert range_edges(4.0, 0.25).size == 18  # 17 bands, the last one 4-4.25
    assert range_edges(4.0, 0.25)[-2:].tolist() == [4.0, 4.25]
    # 15 / 0.05 is 299.99999999999994 in binary floating point.
    assert range_edges(15.0, 0.05)[-2:].tolist() == [15.0, 15.05]
    assert range_edges(0.0, 0.5).tolist() == [0.0, 0.5]


def test_range_edges_are_empty_without_a_finite_maximum_or_step():
    assert range_edges(float("nan"), 0.25).size == 0
    assert range_edges(-1.0, 0.25).size == 0
    assert range_edges(1.0, 0.0).size == 0
    assert range_edges(1.0, -0.25).size == 0


def test_range_labels_name_the_bands():
    assert range_labels(np.array([0.0, 0.25, 0.5, 1.0])) == (
        "0-0.25",
        "0.25-0.5",
        "0.5-1",
    )
    assert range_labels([]) == ()


def test_a_sample_on_a_boundary_belongs_to_the_upper_band():
    edges = np.array([0.0, 0.25, 0.5, 0.75])
    # Only the last band is closed on both ends, so 0.75 and anything above stays
    # in the table instead of falling out of it.
    assert band_indices([0.0, 0.24, 0.25, 0.5, 0.75, 9.9], edges).tolist() == [
        0,
        0,
        1,
        2,
        2,
        2,
    ]
    # Dirty negative values land in the first band rather than disappearing.
    assert band_indices([-3.0], edges).tolist() == [0]
    assert band_indices([1.0], np.array([])).size == 0


def test_band_percentages_count_the_samples_of_each_band():
    edges = np.array([0.0, 0.25, 0.5, 0.75])
    values = [0.0, 0.1, 0.3, 0.7, np.nan]  # four samples, one without a value
    assert band_percentages(values, edges).tolist() == [50.0, 25.0, 25.0]
    assert band_percentages([np.nan], edges).tolist() == [0.0, 0.0, 0.0]
    assert band_percentages([1.0], np.array([])).size == 0


def test_monthly_table_of_a_single_month_file():
    table = monthly_exceedance(_series(hs=[0.0, 1.0, 2.0, 3.0]), "hs")
    assert table.field_name == "hs"
    assert table.label == "Hs"
    assert table.unit == "m"
    assert table.step == 0.25
    assert table.sample_count == 4
    assert table.ignored == 0
    assert table.maximum == 3.0
    assert table.edges[0] == 0.0
    assert table.edges[-1] == 3.25
    assert table.band_count == 13
    assert table.labels[0] == "0-0.25"
    assert table.labels[-1] == "3-3.25"
    assert table.percentages.shape == (12, 13)
    # All four samples are in January: 25 % in the bands holding 0, 1, 2 and 3 m.
    january = table.percentages[0]
    assert january[[0, 4, 8, 12]].tolist() == [25.0, 25.0, 25.0, 25.0]
    assert np.count_nonzero(january) == 4
    # A single-month file leaves the year column equal to that month.
    np.testing.assert_allclose(table.percentages[0], table.year_percentages)
    # The other months have no sample at all, which is not the same as 0 %.
    assert np.isnan(table.percentages[1]).all()
    assert table.month_counts.tolist() == [4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    assert table.months_with_samples == 1
    assert "4 sample(s) in 1 month(s)" in table.summary()
    assert "ranges of 0.25 m from 0 to 3.25" in table.summary()


def test_months_use_their_own_samples_and_the_year_all_of_them():
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-05 00:00", "2020-01-06 00:00", "2020-02-10 00:00"]
        ),
        hs=np.array([0.1, 0.2, 5.0]),
        tp=None,
        wind_speed=None,
    )
    table = monthly_exceedance(series, "hs", step=1.0)
    assert table.step == 1.0
    assert table.band_count == 6  # 0-1, 1-2, ..., 5-6
    assert table.month_counts.tolist() == [2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    # January holds both of its samples in 0-1, February its 5.0 m in 5-6.
    np.testing.assert_allclose(table.percentages[0][:6], [100, 0, 0, 0, 0, 0])
    np.testing.assert_allclose(table.percentages[1][:6], [0, 0, 0, 0, 0, 100])
    # The year column mixes the two months according to their sample counts, so it
    # is not the plain average of the month columns.
    np.testing.assert_allclose(
        table.year_percentages[:6], [200 / 3, 0, 0, 0, 0, 100 / 3]
    )
    assert np.isclose(table.year_percentages.sum(), 100.0)


def test_the_year_column_is_the_weighted_total_of_the_months():
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            [
                "2020-01-05 00:00",
                "2020-01-06 00:00",
                "2020-01-07 00:00",
                "2020-02-10 00:00",
            ]
        ),
        hs=np.array([0.1, 0.1, 0.1, 2.5]),
        tp=None,
        wind_speed=None,
    )
    table = monthly_exceedance(series, "hs", step=0.5)
    counts = table.month_counts[:, None]
    weighted = (np.nan_to_num(table.percentages) * counts).sum(axis=0)
    np.testing.assert_allclose(weighted / counts.sum(), table.year_percentages)
    # Same ranges whatever the sample counts: 0-0.5 holds 3 of the 4 samples.
    assert table.year_percentages.tolist() == [75.0, 0.0, 0.0, 0.0, 0.0, 25.0]


def test_a_custom_step_changes_the_number_of_bands():
    series = _series(hs=[0.0, 0.5, 1.0, 1.5])
    fine = monthly_exceedance(series, "hs")  # the 0.25 m default
    coarse = monthly_exceedance(series, "hs", step=0.5)
    assert fine.step == 0.25
    assert fine.band_count == 7  # 0-0.25 ... 1.5-1.75
    assert coarse.step == 0.5
    assert coarse.band_count == 4  # 0-0.5 ... 1.5-2
    assert coarse.labels == ("0-0.5", "0.5-1", "1-1.5", "1.5-2")
    assert coarse.percentages[0].tolist() == [25.0, 25.0, 25.0, 25.0]


def test_a_non_positive_step_is_rejected():
    series = _series(hs=[1.0])
    with pytest.raises(ValueError, match="positive"):
        monthly_exceedance(series, "hs", 0.0)
    with pytest.raises(ValueError, match="positive"):
        monthly_exceedance(series, "hs", -0.25)


def test_samples_without_a_value_are_reported():
    table = monthly_exceedance(_series(current=[0.1, np.nan, 0.3]), "current_speed")
    assert table.sample_count == 2
    assert table.ignored == 1
    assert table.maximum == 0.3
    assert table.step == 0.5  # the current default
    assert table.band_count == 1  # 0-0.5 holds both samples
    assert table.percentages[0].tolist() == [100.0]
    assert "1 sample(s) without a value ignored" in table.summary()


def test_absent_quantity_cannot_be_analysed():
    series = _series(hs=[1.0])
    with pytest.raises(ValueError, match="not available"):
        monthly_exceedance(series, "current_speed")


def test_available_fields_lists_only_what_the_file_has():
    assert available_fields(None) == []
    assert available_fields(_series(hs=[1.0])) == ["hs"]
    assert available_fields(
        _series(hs=[1.0], wind=[2.0], current=[0.1])
    ) == ["hs", "wind_speed", "current_speed"]
    assert available_fields(_series(current=[0.1])) == ["current_speed"]


def test_exceedance_is_the_sum_of_the_band_and_every_band_above_it():
    """A band table becomes an "at or above" curve by summing from the top down."""
    np.testing.assert_allclose(exceeding_percentages([50.0, 30.0, 20.0]), [100, 50, 20])
    # One row per month: the sum runs along the bands, never across the months.
    curves = exceeding_percentages([[60.0, 40.0], [10.0, 90.0]])
    np.testing.assert_allclose(curves, [[100, 40], [100, 90]])
    # A month without samples stays NaN instead of turning into a 0 % curve.
    hollow = exceeding_percentages([[np.nan, np.nan], [60.0, 40.0]])
    assert np.isnan(hollow[0]).all()
    np.testing.assert_allclose(hollow[1], [100, 40])
    assert exceeding_percentages(np.zeros(0)).size == 0


def test_the_curves_of_a_table_read_the_columns_from_the_top_down():
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-05 00:00", "2020-01-06 00:00", "2020-02-10 00:00"]
        ),
        hs=np.array([0.1, 0.2, 5.0]),
        tp=None,
        wind_speed=None,
    )
    table = monthly_exceedance(series, "hs", step=1.0)
    # x axis: the lower bound of each band.
    assert table.thresholds.tolist() == table.edges[:-1].tolist()
    assert table.thresholds.tolist() == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]

    # January's two samples are both under 1 m: its curve is 100 % up to 5 m.
    np.testing.assert_allclose(table.month_exceedance()[0], [100, 0, 0, 0, 0, 0])
    # February's single sample is 5 m: its curve stays at 100 % everywhere.
    np.testing.assert_allclose(
        table.month_exceedance()[1], [100, 100, 100, 100, 100, 100]
    )
    # The other months have no sample at all, so they have no curve.
    assert np.isnan(table.month_exceedance()[2:]).all()

    # The year mixes both: nothing exceeds 5 m, so 5 m is the last non-zero step.
    np.testing.assert_allclose(
        table.year_exceedance(), [100, 100 / 3, 100 / 3, 100 / 3, 100 / 3, 100 / 3]
    )


def test_exceedance_frame_holds_the_table_as_it_is_displayed():
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-05 00:00", "2020-01-06 00:00", "2020-02-10 00:00"]
        ),
        hs=np.array([0.1, 0.2, 5.0]),
        tp=None,
        wind_speed=None,
    )
    frame = exceedance_frame(monthly_exceedance(series, "hs", step=1.0))

    # Two bounds, then the twelve months under their full name, then the year.
    assert list(frame.columns) == [
        "Hs (m) lower",
        "Hs (m) upper",
        *[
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
        ],
        "Year",
    ]
    assert len(frame) == 6  # 0-1 ... 5-6
    assert frame["Hs (m) lower"].tolist() == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    assert frame["Hs (m) upper"].tolist() == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    assert frame["January"].tolist() == [100.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    # February has one sample (5 m); the other months have none and stay empty so
    # the column keeps a numeric type.
    assert frame["February"].tolist() == [0.0, 0.0, 0.0, 0.0, 0.0, 100.0]
    assert frame["March"].isna().all()
    assert frame["Year"].tolist() == [66.67, 0.0, 0.0, 0.0, 0.0, 33.33]


def test_exceedance_frame_of_an_empty_table_has_no_row():
    frame = exceedance_frame(monthly_exceedance(_series(hs=[np.nan]), "hs"))
    assert len(frame) == 0
    assert len(frame.columns) == 15  # two bounds + twelve months + the year


def test_the_days_of_a_year_are_ordered_by_one_number():
    """A period is compared without a year, so a day of the year needs one key."""
    assert day_key(1, 1) < day_key(1, 31) < day_key(2, 1)
    # The leap day sorts inside February instead of after March.
    assert day_key(2, 29) < day_key(3, 1)
    assert day_key(12, 31) == 1231
    assert day_label((3, 15)) == "15 March"
    assert period_label((3, 1), (5, 15)) == "1 March to 15 May"
    # A one-day period names its day once.
    assert period_label((3, 15), (3, 15)) == "15 March"


def test_a_period_picks_the_same_days_of_every_year():
    """The range is a month/day one: 15 March of *every* year of the record."""
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            [
                "2020-03-15 06:00",
                "2021-03-15 06:00",
                "2020-07-01 00:00",
                "2021-03-16 00:00",
            ]
        ),
        hs=np.array([1.0, 2.0, 9.0, 4.0]),
        tp=None,
        wind_speed=None,
    )
    table = monthly_exceedance(series, "hs", step=1.0, begin=(3, 15), end=(3, 15))
    assert table.sample_count == 2
    assert table.period_count == 2
    assert table.maximum == 2.0  # July's 9 m and 16 March's 4 m are outside
    assert table.month_counts.tolist() == [0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    assert (table.begin, table.end) == ((3, 15), (3, 15))
    assert table.is_full_year is False
    assert table.period_label == "15 March"
    assert "2 sample(s) on 15 March of every year" in table.summary()


def test_a_period_keeps_both_of_its_ends():
    """Midnight of the first day and 23:59:59 of the last one both count."""
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            [
                "2019-12-31 23:00",
                "2020-01-01 00:00",
                "2020-01-15 23:00",
                "2020-01-16 00:00",
            ]
        ),
        hs=np.array([4.0, 1.0, 2.0, 3.0]),
        tp=None,
        wind_speed=None,
    )
    table = monthly_exceedance(series, "hs", begin=(1, 1), end=(1, 15))
    assert table.sample_count == 2  # the 1st and the 15th, not the 16th nor December
    assert table.maximum == 2.0
    assert "from 1 January to 15 January of every year" in table.summary()


def test_the_full_year_is_the_default_and_spells_itself_out():
    series = MetoceanSeries(
        timestamps=pd.to_datetime(["2020-01-05 00:00", "2020-07-06 00:00"]),
        hs=np.array([0.1, 5.0]),
        tp=None,
        wind_speed=None,
    )
    default = monthly_exceedance(series, "hs", step=1.0)
    spelled = monthly_exceedance(
        series, "hs", step=1.0, begin=FULL_YEAR_BEGIN, end=FULL_YEAR_END
    )
    np.testing.assert_allclose(default.percentages, spelled.percentages)
    np.testing.assert_allclose(default.year_percentages, spelled.year_percentages)
    assert default.summary() == spelled.summary()
    assert default.is_full_year is True
    assert "of every year" not in default.summary()


def test_a_leap_day_is_a_day_of_the_year():
    series = MetoceanSeries(
        timestamps=pd.to_datetime(["2020-02-29 00:00", "2021-02-28 00:00"]),
        hs=np.array([1.0, 3.0]),
        tp=None,
        wind_speed=None,
    )
    assert checked_period((2, 29), (2, 29)) == ((2, 29), (2, 29))
    only_leap = monthly_exceedance(series, "hs", begin=(2, 29), end=(2, 29))
    assert (only_leap.sample_count, only_leap.maximum) == (1, 1.0)
    # A period that stops on 28 February leaves the leap day out.
    short_february = monthly_exceedance(series, "hs", begin=(1, 1), end=(2, 28))
    assert (short_february.sample_count, short_february.maximum) == (1, 3.0)


def test_a_period_that_is_not_two_days_in_order_is_refused():
    series = _series(hs=[1.0])
    with pytest.raises(ValueError, match="ends before it begins"):
        monthly_exceedance(series, "hs", begin=(5, 1), end=(4, 30))
    with pytest.raises(ValueError, match="not a day of the year"):
        monthly_exceedance(series, "hs", begin=(2, 30), end=(3, 1))
    with pytest.raises(ValueError, match="not a day of the year"):
        monthly_exceedance(series, "hs", begin=(0, 1), end=(3, 1))
    with pytest.raises(ValueError, match=r"not a \(month, day\) pair"):
        monthly_exceedance(series, "hs", begin=(1,), end=(3, 1))


def test_a_sample_without_a_readable_date_belongs_to_no_period():
    """``NaT`` has no month, so it is in no period - and must not break the count."""
    series = MetoceanSeries(
        timestamps=pd.DatetimeIndex(["2020-01-05 00:00", None, "2020-01-06 00:00"]),
        hs=np.array([1.0, 2.0, np.nan]),
        tp=None,
        wind_speed=None,
    )
    table = monthly_exceedance(series, "hs")
    assert table.sample_count == 1
    assert table.ignored == 1  # the 6th holds no value
    assert table.period_count == 2  # the undateable sample is in neither count
    assert table.month_counts.tolist()[0] == 1


def test_the_period_mask_counts_the_days_inside_it():
    stamps = pd.to_datetime(
        ["2020-03-14 23:00", "2020-03-15 00:00", "2021-03-15 23:59", "2020-03-16 00:00"]
    )
    assert period_mask(stamps, (3, 15), (3, 15)).tolist() == [
        False,
        True,
        True,
        False,
    ]
    assert period_mask(stamps).all()  # the whole year is the default

