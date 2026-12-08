import numpy as np
import pandas as pd
import pytest

from app.models.metocean import (
    DEFAULT_LAYOUT,
    NOT_AVAILABLE,
    SMALL_GAP_HOURS,
    CsvLayout,
    Gap,
    MetoceanFormatError,
    MetoceanSeries,
    ValidationIssue,
    available_value_fields,
    can_fill_gaps,
    can_resample_hourly,
    expected_interval,
    fill_gaps,
    find_gaps,
    gap_fill_refusal,
    interp_spline,
    interval_text,
    numeric_statistics,
    _tangential_floor,
    read_columns,
    read_csv_frame,
    read_head_lines,
    regular_grid,
    remove_above_refusal,
    remove_negatives_refusal,
    resample_hourly,
    save_series_csv,
    suggest_column_map,
    value_field_spec,
)


def _write(path, df):
    df.to_csv(path, index=False)
    return path


def test_load_valid_csv(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=4, freq="h"),
            "hs": [1.0, 1.2, 1.1, 1.3],
            "tp": [6, 7, 6, 8],
            "wind": [5, 6, 5, 7],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "ok.csv", df))
    assert len(series) == 4
    assert series.has_errors is False
    assert series.sampling_interval == pd.Timedelta(hours=1)
    np.testing.assert_allclose(series.hs, [1.0, 1.2, 1.1, 1.3])
    assert series.has_current is False


def test_gap_is_flagged(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(
                ["2020-01-01 00:00", "2020-01-01 01:00", "2020-01-01 04:00"]
            ),
            "hs": [1, 1, 1],
            "tp": [6, 6, 6],
            "wind": [5, 5, 5],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "gap.csv", df))
    assert series.has_errors is True
    assert any("gap" in issue.message.lower() for issue in series.issues)


def test_missing_values_flagged(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=3, freq="h"),
            "hs": [1, None, 1],
            "tp": [6, 6, 6],
            "wind": [5, 5, 5],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "nan.csv", df))
    assert series.has_errors is True


def test_missing_wind_is_not_available(tmp_path):
    """A variable the file does not contain must not block loading."""
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "hs": [1, 1],
            "tp": [6, 6],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "nowind.csv", df))
    assert series.wind_speed is None
    assert series.has_wind_speed is False
    assert series.has_errors is False
    assert any(
        issue.severity == "warning" and "not available" in issue.message.lower()
        for issue in series.issues
    )
    assert "Wind data: not available" in series.summary()


def test_missing_timestamp_raises(tmp_path):
    df = pd.DataFrame({"hs": [1, 1], "tp": [6, 6], "wind": [5, 5]})
    with pytest.raises(MetoceanFormatError, match="Timestamp"):
        MetoceanSeries.from_csv(_write(tmp_path / "notime.csv", df))


def test_column_binding_not_available(tmp_path):
    df = pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=2, freq="h"),
            "swh": [1.0, 1.2],
            "tp": [6, 7],
            "wind": [5, 6],
            "current": [0.2, 0.3],
        }
    )
    path = _write(tmp_path / "bind.csv", df)
    series = MetoceanSeries.from_csv(
        path,
        column_map={
            "timestamp": "time",
            "hs": "swh",
            "tp": NOT_AVAILABLE,
            "wind_speed": NOT_AVAILABLE,
            "current_speed": NOT_AVAILABLE,
        },
    )
    assert series.has_hs is True
    np.testing.assert_allclose(series.hs, [1.0, 1.2])
    assert series.tp is None
    assert series.wind_speed is None
    assert series.current_speed is None
    assert series.has_errors is False
    assert "Tp data: not available" in series.summary()


def test_none_is_equivalent_to_not_available(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "hs": [1, 1],
            "tp": [6, 6],
            "wind": [5, 5],
        }
    )
    series = MetoceanSeries.from_csv(
        _write(tmp_path / "none.csv", df),
        column_map={"timestamp": "timestamp", "hs": None, "tp": None, "wind_speed": None},
    )
    assert series.hs is None
    assert series.tp is None
    assert series.wind_speed is None


def test_unknown_bound_column_raises(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "hs": [1, 1],
            "tp": [6, 6],
            "wind": [5, 5],
        }
    )
    with pytest.raises(MetoceanFormatError, match="was not found"):
        MetoceanSeries.from_csv(
            _write(tmp_path / "bogus.csv", df), column_map={"hs": "nope"}
        )


def test_read_columns_and_suggest_column_map(tmp_path):
    df = pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=2, freq="h"),
            "SWH": [1, 1],
            "Tp": [6, 6],
            "wind": [5, 5],
        }
    )
    path = _write(tmp_path / "suggest.csv", df)

    columns = read_columns(path)
    assert columns == ["time", "SWH", "Tp", "wind"]

    suggestions = suggest_column_map(columns)
    assert suggestions["timestamp"] == "time"
    assert suggestions["hs"] == "SWH"
    assert suggestions["tp"] == "Tp"
    assert suggestions["wind_speed"] == "wind"
    assert suggestions["current_speed"] is None


def test_suggest_column_map_ignores_case_and_separators(tmp_path):
    df = pd.DataFrame(
        {
            "Timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "Wave Height": [1, 1],
            "PeakPeriod": [6, 6],
            "Wind Speed": [5, 5],
            "Current-Speed": [0.2, 0.3],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "loose.csv", df))
    assert series.has_hs is True
    assert series.has_tp is True
    assert series.has_wind_speed is True
    assert series.has_current is True


def test_meds_buoy_headers_are_detected(tmp_path):
    """Column names from the Environment Canada moored-buoy export."""
    columns = [
        "STN_ID", "DATE", "Q_FLAG", "LATITUDE", "LONGITUDE", "DEPTH",
        "VCAR", "VTPK", "VWH$", "VCMX", "VTP$", "WDIR", "WSPD", "WSS$",
        "GSPD", "WDIR.1", "WSPD.1", "WSS$.1", "GSPD.1", "ATMS", "ATMS.1",
        "DRYT", "SSTP",
    ]
    suggestions = suggest_column_map(columns)
    assert suggestions["timestamp"] == "DATE"
    assert suggestions["hs"] == "VWH$"
    assert suggestions["tp"] == "VTPK"
    assert suggestions["wind_speed"] == "WSPD"  # sustained wind, not the gust GSPD
    assert suggestions["current_speed"] == "VCAR"


def test_read_columns_missing_file(tmp_path):
    with pytest.raises(MetoceanFormatError, match="File not found"):
        read_columns(tmp_path / "does-not-exist.csv")


def test_current_column_optional(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "hs": [1, 1],
            "tp": [6, 6],
            "wind": [5, 5],
            "current": [0.3, 0.4],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "cur.csv", df))
    assert series.has_current is True
    np.testing.assert_allclose(series.current_speed, [0.3, 0.4])


def test_column_override(tmp_path):
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
            "Hm0": [1, 2],
            "tp": [6, 6],
            "wind": [5, 5],
        }
    )
    series = MetoceanSeries.from_csv(
        _write(tmp_path / "hm0.csv", df), column_map={"hs": "Hm0"}
    )
    np.testing.assert_allclose(series.hs, [1, 2])


def test_from_frame_matches_from_csv(tmp_path):
    """The frame split must not change the result of loading a file."""
    df = pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=3, freq="h"),
            "hs": [1.0, 1.5, 2.0],
            "tp": [6, 7, 8],
            "wind": [5, 6, 7],
        }
    )
    path = _write(tmp_path / "same.csv", df)
    from_file = MetoceanSeries.from_csv(path)
    from_memory = MetoceanSeries.from_frame(read_csv_frame(path))

    assert len(from_memory) == len(from_file)
    np.testing.assert_array_equal(from_memory.hs, from_file.hs)
    np.testing.assert_array_equal(from_memory.tp, from_file.tp)
    np.testing.assert_array_equal(from_memory.wind_speed, from_file.wind_speed)
    assert from_memory.current_speed is None
    assert [i.message for i in from_memory.issues] == [i.message for i in from_file.issues]


def test_from_frame_applies_new_mapping_without_reloading(tmp_path):
    """Rebinding a quantity on a cached frame replaces the old array."""
    df = pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=2, freq="h"),
            "SWH": [1.0, 1.2],
            "Hm0": [3.0, 3.4],
            "Tp": [6, 7],
        }
    )
    frame = read_csv_frame(_write(tmp_path / "rebind.csv", df))

    first = MetoceanSeries.from_frame(frame, {"hs": "SWH"})
    second = MetoceanSeries.from_frame(frame, {"hs": "Hm0", "tp": NOT_AVAILABLE})

    np.testing.assert_allclose(first.hs, [1.0, 1.2])
    np.testing.assert_allclose(second.hs, [3.0, 3.4])
    assert second.tp is None
    assert second.has_warnings is True


def test_from_frame_records_source_columns(tmp_path):
    """Each loaded field remembers the CSV column it came from (shown in the UI)."""
    df = pd.DataFrame(
        {
            "DATE": pd.date_range("2020-01-01", periods=2, freq="h"),
            "VWH$": [1.0, 1.2],
            "VTPK": [6, 7],
            "WSPD": [5, 6],
            "VCAR": [1, 2],
        }
    )
    series = MetoceanSeries.from_frame(read_csv_frame(_write(tmp_path / "src.csv", df)))

    assert series.column_names["timestamp"] == "DATE"
    assert series.source_column("hs") == "VWH$"
    assert series.source_column("tp") == "VTPK"
    assert series.source_column("wind_speed") == "WSPD"
    assert series.source_column("current_speed") == "VCAR"

    # A variable that is not bound must not claim a source column.
    partial = MetoceanSeries.from_frame(
        read_csv_frame(_write(tmp_path / "src2.csv", df)),
        {"hs": "VWH$", "wind_speed": NOT_AVAILABLE},
    )
    assert partial.source_column("hs") == "VWH$"
    assert partial.source_column("wind_speed") is None


def test_read_csv_frame_missing_file(tmp_path):
    with pytest.raises(MetoceanFormatError, match="File not found"):
        read_csv_frame(tmp_path / "does-not-exist.csv")


def test_read_csv_frame_rejects_empty_file(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("timestamp,hs\n", encoding="utf-8")
    with pytest.raises(MetoceanFormatError, match="no data rows"):
        read_csv_frame(path)


def test_csv_layout_validates_its_rows():
    """The layout refuses a header that sits below its first data row."""
    assert DEFAULT_LAYOUT.header_row == 0
    assert DEFAULT_LAYOUT.first_data_row == 1
    assert CsvLayout(header_row=None, first_data_row=0).header_row is None

    with pytest.raises(ValueError, match="cannot be negative"):
        CsvLayout(first_data_row=-1)
    with pytest.raises(ValueError, match="cannot be negative"):
        CsvLayout(header_row=-2, first_data_row=1)
    with pytest.raises(ValueError, match="before the first data row"):
        CsvLayout(header_row=3, first_data_row=3)


def test_read_head_lines_shows_the_opening_lines(tmp_path):
    path = tmp_path / "head.csv"
    path.write_text("Loc. P9\nTime,Hs\n[hh],[m]\n1,0.5\n2,0.6\n", encoding="utf-8")
    assert read_head_lines(path, 3) == ["Loc. P9", "Time,Hs", "[hh],[m]"]
    assert len(read_head_lines(path)) == 5  # fewer lines than HEAD_LINE_COUNT

    # Windows line endings and a Latin-1 byte must not stop the preview.
    latin = tmp_path / "latin.csv"
    latin.write_bytes(b"Site: C\xf4te\r\nTime,Hs\r\n1,0.5\r\n")
    assert read_head_lines(latin, 2) == ["Site: Côte", "Time,Hs"]


def test_read_csv_frame_with_preamble_and_trailing_comma(tmp_path):
    """Header on line 2, units on line 3, data from line 4 (real export layout)."""
    path = tmp_path / "point.csv"
    path.write_text(
        "Loc. P9, Lon.=55.4degE, Lat.=-20.9degN\n"
        "Time,Hs,Tp,U10,U10 dir.\n"
        "yyyy/mm/dd HH:mm,[m],[s],[m/s],[from N]\n"
        "1979/01/16 00:00,0.66,7.62,7.03,123.5,\n"
        "1979/01/16 03:00,0.70,7.50,6.72,98.6,\n",
        encoding="utf-8",
    )
    layout = CsvLayout(header_row=1, first_data_row=3)
    frame = read_csv_frame(path, layout)

    # The trailing comma is not a column, and neither is the preamble.
    assert list(frame.columns) == ["Time", "Hs", "Tp", "U10", "U10 dir."]
    assert len(frame) == 2

    series = MetoceanSeries.from_frame(frame)
    assert len(series) == 2
    assert series.has_errors is False
    np.testing.assert_allclose(series.hs, [0.66, 0.70])
    np.testing.assert_allclose(series.tp, [7.62, 7.50])
    np.testing.assert_allclose(series.wind_speed, [7.03, 6.72])
    assert series.source_column("timestamp") == "Time"
    assert series.source_column("wind_speed") == "U10"
    assert series.timestamps[0] == pd.Timestamp("1979-01-16 00:00")


def test_read_csv_frame_without_a_header_row(tmp_path):
    """A headerless file is numbered instead of losing its first sample."""
    path = tmp_path / "noheader.csv"
    path.write_text(
        "2020-01-01 00:00,1.0,6.0\n2020-01-01 01:00,1.2,6.5\n", encoding="utf-8"
    )
    layout = CsvLayout(header_row=None, first_data_row=0)
    frame = read_csv_frame(path, layout)
    assert list(frame.columns) == ["Column 1", "Column 2", "Column 3"]
    assert len(frame) == 2  # the first line is data, not names

    series = MetoceanSeries.from_frame(
        frame, {"timestamp": "Column 1", "hs": "Column 2", "tp": "Column 3"}
    )
    assert len(series) == 2
    np.testing.assert_allclose(series.hs, [1.0, 1.2])


def test_read_columns_matches_the_loaded_frame(tmp_path):
    """The combos and the loaded frame must agree on the column names."""
    path = tmp_path / "preamble.csv"
    path.write_text(
        "Site P9\nTime,Hs,Tp\n1,0.5,6\n2,0.6,6\n", encoding="utf-8"
    )
    layout = CsvLayout(header_row=1, first_data_row=2)
    assert read_columns(path, layout) == list(read_csv_frame(path, layout).columns)
    # Without the layout the preamble is taken for the names, and the data's extra
    # fields show up as numbered columns - on both sides, so they still agree.
    assert read_columns(path) == ["Site P9", "Column 2", "Column 3"]
    assert list(read_csv_frame(path).columns) == read_columns(path)


def test_missing_header_line_is_reported(tmp_path):
    path = tmp_path / "short.csv"
    path.write_text("Time,Hs\n1,0.5\n", encoding="utf-8")
    with pytest.raises(MetoceanFormatError, match="Line 4 does not exist"):
        read_columns(path, CsvLayout(header_row=3, first_data_row=4))


def test_duplicate_column_names_are_made_unique(tmp_path):
    """A repeated header name must stay bindable (the combos select by name)."""
    path = tmp_path / "dupes.csv"
    path.write_text("Time,Hs,Hs\n1,0.5,0.6\n", encoding="utf-8")
    frame = read_csv_frame(path)
    assert list(frame.columns) == ["Time", "Hs", "Hs.1"]
    assert list(frame["Hs"]) == [0.5]
    assert list(frame["Hs.1"]) == [0.6]


def test_export_frame_uses_canonical_headers(tmp_path):
    """A saved series is written with timestamp/Hs/Tp/Windspeed/Current."""
    df = pd.DataFrame(
        {
            "DATE": pd.date_range("2020-01-01", periods=3, freq="h"),
            "VWH$": [1.0, 1.2, 1.4],
            "VTPK": [6.0, 6.5, 7.0],
            "WSPD": [5.0, 5.5, 6.0],
            "VCAR": [0.1, 0.2, 0.3],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "native.csv", df))

    frame = series.to_frame()
    assert list(frame.columns) == ["timestamp", "Hs", "Tp", "Windspeed", "Current"]
    assert len(frame) == 3
    np.testing.assert_allclose(frame["Hs"], series.hs)

    target = save_series_csv(series, tmp_path / "native_rd.csv")
    assert target == tmp_path / "native_rd.csv"
    assert list(read_columns(target)) == [
        "timestamp",
        "Hs",
        "Tp",
        "Windspeed",
        "Current",
    ]

    # The written file loads back into the same series, without gaps or warnings.
    reloaded = MetoceanSeries.from_csv(target)
    assert reloaded.has_errors is False
    assert list(reloaded.timestamps) == list(series.timestamps)
    np.testing.assert_allclose(reloaded.hs, series.hs)
    np.testing.assert_allclose(reloaded.tp, series.tp)
    np.testing.assert_allclose(reloaded.wind_speed, series.wind_speed)
    np.testing.assert_allclose(reloaded.current_speed, series.current_speed)


def test_export_skips_missing_quantities(tmp_path):
    """Only the quantities that are available become columns."""
    df = pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=2, freq="h"),
            "swh": [1.0, 1.2],
            "tp": [6.0, 7.0],
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "partial.csv", df))
    assert list(series.to_frame().columns) == ["timestamp", "Hs", "Tp"]

    target = save_series_csv(series, tmp_path / "partial_rd.csv")
    assert list(read_columns(target)) == ["timestamp", "Hs", "Tp"]


def test_export_reports_unwritable_target(tmp_path):
    series = MetoceanSeries.from_csv(
        _write(
            tmp_path / "ok.csv",
            pd.DataFrame(
                {
                    "timestamp": pd.date_range("2020-01-01", periods=2, freq="h"),
                    "hs": [1.0, 1.2],
                }
            ),
        )
    )
    with pytest.raises(MetoceanFormatError, match="Unable to write"):
        save_series_csv(series, tmp_path / "missing-dir" / "out.csv")


# -- the average interval, and resampling to the model's 1 h grid (roadmap §4) --


def _coarse_series(interval_hours=6, periods=5, values=None) -> MetoceanSeries:
    """A regular record ``interval_hours`` apart: five samples by default."""
    timestamps = pd.date_range("2020-01-01", periods=periods, freq=f"{interval_hours}h")
    hs = np.arange(periods, dtype=float) if values is None else values
    return MetoceanSeries(
        timestamps=timestamps, hs=hs, tp=None, wind_speed=None, column_names={"hs": "Hs"}
    )


def test_average_interval_is_the_mean_spacing():
    """The mean of the steps, so an irregular record still has one interval."""
    regular = _coarse_series(6, 5)
    assert regular.average_interval == pd.Timedelta(hours=6)
    assert regular.sampling_interval == pd.Timedelta(hours=6)

    # 2 h, 4 h and 2 h apart: the mode names 2 h, the average says 2 h 40 min - the
    # average is the spacing a 4 h operation really has to step on.
    uneven = MetoceanSeries(
        timestamps=pd.to_datetime(
            [
                "2020-01-01 00:00",
                "2020-01-01 02:00",
                "2020-01-01 06:00",
                "2020-01-01 08:00",
            ]
        ),
        hs=np.zeros(4),
        tp=None,
        wind_speed=None,
    )
    assert uneven.average_interval == (uneven.timestamps[-1] - uneven.timestamps[0]) / 3

    # Fewer than two samples: there is no interval between samples yet.
    single = _coarse_series(1, 1)
    assert single.average_interval is None
    assert single.sampling_interval is None


def test_interval_text_reads_like_a_person():
    assert interval_text(pd.Timedelta(hours=6)) == "6 h"
    assert interval_text(pd.Timedelta(hours=1)) == "1 h"
    assert interval_text(pd.Timedelta(minutes=90)) == "1 h 30 min"
    assert interval_text(pd.Timedelta(minutes=45)) == "45 min"
    assert interval_text(None) == "unknown"


def test_interp_spline_reproduces_a_cubic_exactly():
    """The not-a-knot condition: a cubic through the samples has to come back.

    This is what a polyfit or a straight line would not do, and it is why the ends
    of a resampled hindcast are not flattened.
    """
    cubic = lambda t: 1.0 - 0.4 * t + 0.03 * t**2 - 0.002 * t**3  # noqa: E731
    for x in (
        np.arange(0.0, 30.0, 6.0),
        np.array([0.0, 1.5, 7.0, 8.0, 19.0, 30.0]),
        np.array([0.0, 0.5, 2.0, 2.7, 5.0, 9.0, 9.4, 15.0, 22.0]),
    ):
        xi = np.linspace(x[0], x[-1], 101)
        np.testing.assert_allclose(interp_spline(x, cubic(x), xi), cubic(xi), atol=1e-9)

    # It interpolates its own samples, and a lone knot is a constant.
    x = np.array([0.0, 2.0, 3.0, 7.5, 8.0, 13.0])
    y = np.sin(x)
    np.testing.assert_allclose(interp_spline(x, y, x), y, atol=1e-12)
    np.testing.assert_allclose(
        interp_spline(np.array([4.0]), [2.5], [0.0, 4.0]), [2.5, 2.5]
    )


def test_interp_spline_falls_back_to_a_line_and_a_parabola():
    """Two and three samples cannot carry a not-a-knot spline; MATLAB's rules apply."""
    np.testing.assert_allclose(
        interp_spline(np.array([0.0, 2.0]), np.array([1.0, 3.0]), np.array([1.0, 5.0])),
        [2.0, 6.0],  # the straight line, extrapolated as such
    )
    x = np.array([0.0, 1.0, 3.0])
    np.testing.assert_allclose(interp_spline(x, x**2, np.array([0.5, 2.0])), [0.25, 4.0])


def test_interp_spline_checks_its_arguments():
    with pytest.raises(ValueError, match="at least one sample"):
        interp_spline(np.array([]), np.array([]), np.array([0.5]))
    with pytest.raises(ValueError, match="same length"):
        interp_spline(np.array([0.0, 1.0]), np.array([1.0]), np.array([0.5]))
    with pytest.raises(ValueError, match="strictly increasing"):
        interp_spline(np.array([0.0, 1.0, 1.0]), np.zeros(3), np.array([0.5]))
    with pytest.raises(ValueError, match="one-dimensional"):
        interp_spline(np.zeros((2, 2)), np.zeros((2, 2)), np.array([0.5]))


def test_the_tangential_floor_reaches_zero_without_a_kink():
    """An invented value below zero is eased onto 0, not cut off on the line.

    The floor leaves a value at or above the band exactly as it is, turns a negative
    one into 0, and joins the two with a cubic shoulder that leaves 0 with a zero
    slope - so a calm stretch touches the axis and comes back up without a corner.
    """
    width = 0.5
    values = np.array([-3.0, -0.1, 0.0, 0.05, 0.25, 0.5, 0.9, 4.0])
    floored = _tangential_floor(values, width)
    assert floored.min() >= 0.0
    # Negative and exactly-zero samples sit on the floor; a value at or above the
    # band is untouched.
    np.testing.assert_array_equal(floored[:3], 0.0)
    np.testing.assert_allclose(floored[values >= width], values[values >= width])
    # The shoulder is monotonic and leaves 0 with a zero slope: near the floor the
    # curve grows quadratically, so f(2 d) / f(d) -> 4 as d -> 0.
    shoulder = _tangential_floor(np.linspace(0.0, width, 21), width)
    assert np.all(np.diff(shoulder) >= 0.0)
    d = 1e-4
    small = _tangential_floor(np.array([d, 2.0 * d]), width)
    assert small[0] >= 0.0 and small[1] / small[0] == pytest.approx(4.0, rel=1e-3)
    # A NaN (a missing measurement) is a hole, not a negative, and a band of 0 width
    # is just max(value, 0).
    assert np.isnan(_tangential_floor(np.array([np.nan]), width)[0])
    np.testing.assert_array_equal(
        _tangential_floor(values, 0.0), np.maximum(values, 0.0)
    )


def test_resample_hourly_puts_a_coarse_record_on_the_hourly_grid():
    """Five six-hourly samples become the 25 hours they span, on the same curve."""
    cubic = lambda t: 1.0 + 0.5 * t - 0.01 * t**2 + 0.001 * t**3  # noqa: E731
    series = _coarse_series(6, 5, cubic(np.arange(0.0, 30.0, 6.0)))
    assert can_resample_hourly(series) is True

    hourly = resample_hourly(series)
    assert len(hourly) == 25  # 6 (n - 1) + 1: nothing extrapolated past the record
    assert hourly.sampling_interval == pd.Timedelta(hours=1)
    assert hourly.average_interval == pd.Timedelta(hours=1)
    assert hourly.timestamps[0] == series.timestamps[0]
    assert hourly.timestamps[-1] == series.timestamps[-1]
    # The six-hourly samples are still there, with their measured values...
    np.testing.assert_allclose(hourly.hs[::6], series.hs, atol=1e-12)
    # ...and the hours in between lie on the curve the samples came from.
    np.testing.assert_allclose(hourly.hs, cubic(np.arange(25.0)), atol=1e-9)
    assert hourly.tp is None and hourly.wind_speed is None  # absent stays absent
    assert hourly.column_names == {"hs": "Hs"}  # the source column is still named

    # Invented samples are reported where every other finding is, and only as a
    # warning: resampling a sound record does not make it unusable.
    assert hourly.has_errors is False
    assert hourly.has_warnings is True
    message = hourly.issues[-1].message
    assert "6 h record" in message and "1 h grid" in message
    assert "20 of the 25 samples are interpolated" in message
    assert "source file is unchanged" in message

    # The input is not touched.
    assert len(series) == 5
    assert series.sampling_interval == pd.Timedelta(hours=6)
    assert series.has_warnings is False


def test_resample_hourly_interpolates_every_quantity():
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="2h"),
        hs=np.array([1.0, 2.0, 3.0]),
        tp=np.array([6.0, 7.0, 8.0]),
        wind_speed=np.array([10.0, 12.0, 14.0]),
        current_speed=np.array([0.1, 0.3, 0.5]),
    )
    hourly = resample_hourly(series)
    assert len(hourly) == 5
    np.testing.assert_allclose(hourly.hs, [1.0, 1.5, 2.0, 2.5, 3.0], atol=1e-9)
    np.testing.assert_allclose(hourly.tp, [6.0, 6.5, 7.0, 7.5, 8.0], atol=1e-9)
    np.testing.assert_allclose(
        hourly.wind_speed, [10.0, 11.0, 12.0, 13.0, 14.0], atol=1e-9
    )
    np.testing.assert_allclose(
        hourly.current_speed, [0.1, 0.2, 0.3, 0.4, 0.5], atol=1e-9
    )


def test_resample_hourly_leaves_a_fine_record_alone():
    """Already hourly or finer: returned unchanged, so calling it is always safe."""
    hourly_record = _coarse_series(1, 4)
    assert can_resample_hourly(hourly_record) is False
    assert resample_hourly(hourly_record) is hourly_record

    finer = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="30min"),
        hs=np.arange(4.0),
        tp=None,
        wind_speed=None,
    )
    assert can_resample_hourly(finer) is False
    assert resample_hourly(finer) is finer


def test_resample_hourly_refuses_what_it_cannot_do():
    """Each refusal is a different decision for the user, so each says which."""
    assert can_resample_hourly(None) is False
    single = _coarse_series(6, 1)
    assert can_resample_hourly(single) is False
    with pytest.raises(MetoceanFormatError, match="at least two samples"):
        resample_hourly(single)

    # A gap is an error to settle first: interpolating across it would invent the
    # very samples the user has to decide about.
    gapped = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-01 00:00", "2020-01-01 06:00", "2020-01-01 18:00"]
        ),
        hs=np.zeros(3),
        tp=None,
        wind_speed=None,
        issues=[ValidationIssue("error", "1 gap of 12 h (6 samples missing).")],
    )
    assert can_resample_hourly(gapped) is False
    with pytest.raises(MetoceanFormatError, match="validation errors"):
        resample_hourly(gapped)

    # 90 min does not divide into hours: an hourly grid would move the samples.
    ninety = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="90min"),
        hs=np.arange(4.0),
        tp=None,
        wind_speed=None,
    )
    assert ninety.sampling_interval == pd.Timedelta(minutes=90)
    assert can_resample_hourly(ninety) is False
    with pytest.raises(MetoceanFormatError, match="not a whole number of hours"):
        resample_hourly(ninety)


def test_resample_hourly_never_invents_a_negative_value():
    """A spline through a calm rings below zero; the invented hours are floored.

    Hs, Tp, wind and current cannot be negative, but a not-a-knot cubic between two
    heavier seas and a flat calm overshoots under the still-water line. The invented
    hours are eased onto 0 (a tangential floor); the measured ones stay exact.
    """
    values = np.array([6.0, 6.0, 0.0, 0.0, 6.0, 6.0])
    series = _coarse_series(6, 6, values)
    # The spline by itself dips below zero - which is what must not reach the grid.
    raw = interp_spline(np.arange(0.0, 36.0, 6.0), values, np.arange(0.0, 31.0))
    assert raw.min() < 0.0

    hourly = resample_hourly(series)
    assert hourly.hs.min() >= 0.0
    # The measured samples are still reproduced exactly, negatives or not.
    np.testing.assert_allclose(hourly.hs[::6], values, atol=1e-12)
    # The calm touches the floor rather than stopping short of it.
    assert hourly.hs.min() == pytest.approx(0.0, abs=1e-12)


# -- filling the gaps in a record (roadmap §3) --------------------------------


def _gapped_series():
    """Hourly samples of a cubic over 10 h, with 4 h 00:00 and 07:00-08:00 missing."""
    hours = np.arange(10, dtype=float)
    values = 2.0 + 0.3 * hours - 0.05 * hours**2 + 0.01 * hours**3
    keep = [0, 1, 2, 3, 5, 6, 9]  # 4 h and 7 h-8 h are missing
    timestamps = pd.date_range("2020-01-01", periods=10, freq="h")
    series = MetoceanSeries(
        timestamps=timestamps[keep],
        hs=values[keep],
        tp=None,
        wind_speed=None,
        column_names={"hs": "Hs"},
    )
    return series, values


def test_find_gaps_names_each_hole_once():
    """A solid block of missing samples is one gap, counting what should be there."""
    series, _ = _gapped_series()
    gaps = find_gaps(series)
    assert gaps == [
        Gap(
            position=4,
            before=pd.Timestamp("2020-01-01 03:00"),
            after=pd.Timestamp("2020-01-01 05:00"),
            missing=1,
        ),
        Gap(
            position=6,
            before=pd.Timestamp("2020-01-01 06:00"),
            after=pd.Timestamp("2020-01-01 09:00"),
            missing=2,
        ),
    ]
    assert gaps[1].span == pd.Timedelta(hours=3)
    assert gaps[1].interval == pd.Timedelta(hours=1)
    # The gap is what is *missing*, not the step the table shows between its two
    # observed neighbours: two samples of an hourly record are 2 h of missing time.
    assert gaps[1].missing == 2
    assert gaps[1].duration == pd.Timedelta(hours=2)
    assert gaps[1].hours == 2.0
    # The grid the filler works on: the record's own span, one sample per step.
    assert list(regular_grid(series)) == list(
        pd.date_range("2020-01-01", periods=10, freq="h")
    )

    assert find_gaps(_coarse_series(6, 5)) == []
    assert can_fill_gaps(_coarse_series(6, 5)) is False
    assert can_fill_gaps(series) is True
    assert can_fill_gaps(None) is False


def test_filling_a_gap_puts_the_missing_samples_back_on_the_grid():
    """The spline reproduces a cubic, so the filled samples are the missing ones."""
    series, values = _gapped_series()
    filled, report = fill_gaps(series)

    assert len(filled) == 10
    assert list(filled.timestamps) == list(
        pd.date_range("2020-01-01", periods=10, freq="h")
    )
    assert filled.hs == pytest.approx(values, rel=0, abs=1e-9)
    assert filled.tp is None and filled.wind_speed is None
    assert filled.column_names == {"hs": "Hs"}
    # What the fill invented is said where every other finding is said - as a
    # warning, never as a clean record, so it cannot pass for measurements.
    assert filled.has_errors is False
    assert filled.has_warnings is True
    assert filled.issues[0].severity == "warning"
    assert "interpolated by cubic spline" in filled.issues[0].message
    assert "the added samples are not measured" in filled.issues[0].message
    assert report == (
        "Filled 2 gap(s): 3 sample(s) on the record's own 1 h grid - 3 "
        "interpolated by spline."
    )

    # The measured record is untouched, and the file behind it is not rewritten.
    assert len(series) == 7
    assert can_fill_gaps(filled) is False



def _three_year_series(*holes):
    """6-hourly record over three years, with the given ``(start, end)`` holes.

    ``Hs`` is a function of the day of the year, the hour and the year's own level,
    so the record's *other* years hold exactly what a wide hole is missing: borrowed
    and shifted onto the measured ends, the fill gives the truth back sample for
    sample - while the other years' mean alone would sit a level below 2020.
    """
    grid = pd.date_range("2019-01-01", "2021-12-31 18:00", freq="6h")
    month = grid.month.to_numpy()
    day = grid.day.to_numpy()
    hour = grid.hour.to_numpy()
    level = {2019: 0.0, 2020: 1.0, 2021: -1.0}
    values = (
        1.0
        + (month + day) / 100.0
        + hour / 1000.0
        + np.array([level[year] for year in grid.year], dtype=float)
    )
    hole = np.zeros(len(grid), dtype=bool)
    for start, end in holes:
        hole |= (grid >= pd.Timestamp(start)) & (grid < pd.Timestamp(end))
    series = MetoceanSeries(
        timestamps=grid[~hole], hs=values[~hole], tp=None, wind_speed=None
    )
    return series, grid, values


def test_a_wide_hole_is_taken_from_the_records_other_years():
    """More than a day of missing time: the same day and hour of the other years.

    The spline is not asked: a not-a-knot cubic over days of missing time takes its
    curvature from samples far outside the hole, and the 1743 h hole of the NOAA
    record came out at 14 099 m of Hs. Another year's sample at the same day and
    hour is a sample of the same season, which is what keeps a filled record a
    hindcast.
    """
    series, grid, values = _three_year_series(("2020-06-01", "2020-06-04"))
    (gap,) = find_gaps(series)
    assert gap.missing == 12  # three days of a 6 h step
    assert gap.hours == 72.0
    assert gap.duration == pd.Timedelta(hours=72)
    assert gap.is_wide is True

    filled, report = fill_gaps(series)

    assert len(filled) == len(grid)  # the whole span, one sample per 6 h
    assert filled.sampling_interval == pd.Timedelta(hours=6)
    assert filled.has_errors is False
    # 2020 sits a level below the two-year mean: the mean alone would be a step at
    # the seams, so the straddle is shifted onto the measured ends and the truth
    # comes back, the level included.
    assert filled.hs == pytest.approx(values, rel=0, abs=1e-12)
    assert report == (
        "Filled 1 gap(s): 12 sample(s) on the record's own 6 h grid - 12 taken "
        "from the record's other years (same day and hour)."
    )
    assert [issue.severity for issue in filled.issues] == ["warning"]
    assert "at the same day of the year and the same hour" in filled.issues[0].message


def test_a_borrowed_wide_hole_never_invents_a_negative_value():
    """The other-years method can sum below zero; the fill floors it there too.

    A borrowed sample is the other years' mean for the slot plus a ramp between the
    two measured ends' anomalies. Where that slot mean is small and the seam
    anomalies are strongly negative the sum runs below zero - here to -0.7 m under a
    0.9 m climatology - and must reach the grid as 0, never a negative Hs.
    """
    grid = pd.date_range("2019-01-01", "2021-12-31 18:00", freq="6h")
    keep = ~((grid >= pd.Timestamp("2020-06-01")) & (grid < pd.Timestamp("2020-06-04")))
    before = pd.Timestamp("2020-06-01") - pd.Timedelta(hours=6)
    after = pd.Timestamp("2020-06-04")
    seams = {
        (before.month, before.day, before.hour),
        (after.month, after.day, after.hour),
    }
    values = np.array(
        [0.9 if (t.year != 2020 and (t.month, t.day, t.hour) in seams) else 0.1 for t in grid],
        dtype=float,
    )
    series = MetoceanSeries(
        timestamps=grid[keep], hs=values[keep], tp=None, wind_speed=None
    )
    (gap,) = find_gaps(series)
    assert gap.is_wide is True

    filled, report = fill_gaps(series)
    assert "taken from the record's other years" in report
    # Without the floor the interior would be the borrow's -0.7 m; it is 0 instead.
    in_hole = (filled.timestamps >= pd.Timestamp("2020-06-01")) & (
        filled.timestamps < pd.Timestamp("2020-06-04")
    )
    assert filled.hs[in_hole].min() == 0.0
    assert filled.hs.min() >= 0.0
    # The measured samples are untouched.
    assert filled.hs[0] == values[keep][0]


def test_a_wide_hole_no_other_year_covers_is_a_straight_line():
    """A record shorter than a year has no other years to borrow: a line joins it."""
    stamps = pd.DatetimeIndex(
        [
            pd.Timestamp("2020-01-01") + pd.Timedelta(hours=hour)
            for hour in (0, 1, 2, 74, 75)
        ]
    )
    series = MetoceanSeries(
        timestamps=stamps,
        hs=np.array([1.0, 2.0, 3.0, 5.0, 6.0]),
        tp=None,
        wind_speed=None,
    )
    (gap,) = find_gaps(series)
    assert gap.hours == 71.0
    assert gap.is_wide is True

    filled, report = fill_gaps(series)

    assert len(filled) == 76  # 0 h to 75 h, one sample an hour
    assert filled.has_errors is False
    hole = filled.hs[3:74]  # the 71 samples between the two measured ends
    assert hole.min() >= 3.0 and hole.max() <= 5.0
    assert hole[0] == pytest.approx(3.0 + 2.0 / 72, rel=0, abs=1e-12)
    assert hole[-1] == pytest.approx(5.0 - 2.0 / 72, rel=0, abs=1e-12)
    assert "bridged by a line" in report
    assert [issue.severity for issue in filled.issues] == ["warning"]
    assert "that no other year of the record covers" in filled.issues[0].message


def test_one_press_fills_every_hole_whatever_its_width():
    """Small and wide holes of one record come back together, on its own interval."""
    series, grid, _ = _three_year_series(
        ("2020-03-01 06:00", "2020-03-01 12:00"),  # 1 sample: interpolated
        ("2020-08-01", "2020-08-02"),  # 24 h: still read out of its neighbours
        ("2020-11-01", "2020-11-05"),  # 96 h: taken from the other years
    )
    gaps = find_gaps(series)
    assert [gap.hours for gap in gaps] == [6.0, 24.0, 96.0]
    assert [gap.is_wide for gap in gaps] == [False, False, True]

    filled, report = fill_gaps(series)

    assert len(filled) == len(grid)  # the whole three-year span, one per 6 h
    assert filled.timestamps[0] == grid[0]
    assert filled.timestamps[-1] == grid[-1]
    assert filled.sampling_interval == pd.Timedelta(hours=6)
    assert filled.has_errors is False  # no hole is left for the user to answer
    assert "5 interpolated by spline" in report
    assert "16 taken from the record's other years" in report
    assert [issue.severity for issue in filled.issues] == ["warning", "warning"]


def test_a_two_hour_step_is_one_hour_of_missing_time():
    """The hole is what is missing, not the step the table shows around it.

    An hourly record with one sample gone shows a 2 h step between its two observed
    neighbours, and the hour that is gone is what the fill puts back.
    """
    series = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-01 00:00", "2020-01-01 01:00", "2020-01-01 03:00"]
        ),
        hs=np.array([1.0, 2.0, 4.0]),
        tp=None,
        wind_speed=None,
    )
    (gap,) = find_gaps(series)
    assert gap.missing == 1
    assert gap.span == pd.Timedelta(hours=2)
    assert gap.duration == pd.Timedelta(hours=1)
    assert gap.is_wide is False

    filled, report = fill_gaps(series)

    assert len(filled) == 4  # the three of the file, plus the hour put back
    assert filled.has_errors is False
    assert "Filled 1 gap(s)" in report
    assert filled.hs[2] == pytest.approx(3.0)  # the quadratic through the samples


def test_filling_a_small_gap_never_invents_a_negative_value():
    """The fill floors its invented samples at 0, even beside a negative end.

    A negative measured sample is left for *Remove Negatives*, but the samples the
    fill invents may never go below zero: here the spline rings to about -5.5 m
    beside a -1.0 m measured sample, and the invented hour is floored to 0 instead.
    """
    values = np.array([6.0, 6.0, -1.0, 6.0, 6.0, 6.0])
    timestamps = pd.date_range("2020-01-01", periods=6, freq="h")
    keep = [0, 2, 3, 4, 5]  # hour 1 is missing, between a 6.0 and a -1.0 sample
    series = MetoceanSeries(
        timestamps=timestamps[keep], hs=values[keep], tp=None, wind_speed=None
    )
    (gap,) = find_gaps(series)
    assert gap.missing == 1 and gap.is_wide is False
    # The spline alone would dip well below zero here.
    raw = interp_spline(np.array(keep, dtype=float), values[keep], np.array([1.0]))
    assert raw[0] < -1.0

    filled, _ = fill_gaps(series)
    assert filled.hs[1] == 0.0                    # the invented hour is floored
    assert filled.hs[0] == 6.0 and filled.hs[2] == -1.0  # measurements untouched


def test_the_expected_interval_is_the_records_own_step():
    """The grid the fill lands on is the record's own interval, read off its samples.

    Nothing else can be the answer: a record that is 6 h apart has to stay 6 h
    apart, one sample per step, and a record whose steps are not a whole number of
    its interval has no step to fill on at all.
    """
    hourly, _ = _gapped_series()
    assert expected_interval(hourly) == pd.Timedelta(hours=1)
    assert expected_interval(_coarse_series(6, 5)) == pd.Timedelta(hours=6)
    assert expected_interval(None) is None

    ninety = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=5, freq="90min"),
        hs=np.arange(5.0),
        tp=None,
        wind_speed=None,
    )
    assert expected_interval(ninety) == pd.Timedelta(minutes=90)

    uneven = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-01 00:00", "2020-01-01 01:00", "2020-01-01 02:30"]
        ),
        hs=np.arange(3.0),
        tp=None,
        wind_speed=None,
    )
    assert expected_interval(uneven) is None
    # A day of missing time is the most the neighbours are trusted with.
    assert SMALL_GAP_HOURS == 24


def test_a_record_with_holes_of_many_lengths_is_cleaned_in_one_call():
    """Every hole comes back in one call - there is no limit to step up to.

    The case study's NOAA record holds 68 gaps in 68 lengths: a fill that answered
    one length at a time could not clean it, and one that left the longest hole
    behind would leave the analysis refused.
    """
    # Gaps of 1 h, 3 h and 20 h of missing time in one hourly record.
    keep = [0, 1, 3, 4, 5, 9, 10, 11, *range(32, 35)]
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=48, freq="h")[keep],
        hs=np.arange(len(keep), dtype=float),
        tp=None,
        wind_speed=None,
    )
    assert [gap.hours for gap in find_gaps(series)] == [1.0, 3.0, 20.0]

    filled, report = fill_gaps(series)

    assert len(filled) == 35  # the whole 0-34 h span, one sample an hour
    assert filled.has_errors is False
    assert filled.sampling_interval == pd.Timedelta(hours=1)
    assert [issue.severity for issue in filled.issues] == ["warning"]
    assert "Filled 3 gap(s): 24 sample(s)" in report
    assert "left as they are" not in report


def test_fill_gaps_refuses_what_it_cannot_bridge():
    """Each refusal is a different decision, so each one says which."""
    regular = _coarse_series(6, 5)
    assert fill_gaps(regular) == (regular, "")

    # A quantity the fill cannot read from: it needs a value per measured sample.
    holed = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=6, freq="h")[[0, 1, 3, 4, 5]],
        hs=np.array([0.0, 1.0, 3.0, 4.0, 5.0]),
        tp=np.array([5.0, 5.0, np.nan, 5.0, 5.0]),
        wind_speed=None,
    )
    with pytest.raises(MetoceanFormatError, match="'tp' have no value"):
        fill_gaps(holed)

    # Samples not a whole number of steps apart: filling would move them.
    uneven = MetoceanSeries(
        timestamps=pd.to_datetime(
            ["2020-01-01 00:00", "2020-01-01 01:00", "2020-01-01 02:30"]
        ),
        hs=np.arange(3.0),
        tp=None,
        wind_speed=None,
    )
    with pytest.raises(
        MetoceanFormatError, match="not a whole number of the record's 1 h interval"
    ):
        fill_gaps(uneven)


def test_gap_fill_refusal_names_why_the_button_cannot_act():
    """The tab's greyed *Fill gaps* has a reason - one of three, never a guess."""
    assert gap_fill_refusal(None) == "Load a metocean file before filling its gaps."

    record, _ = _gapped_series()
    assert gap_fill_refusal(record) == ""
    assert can_fill_gaps(record) is True

    regular = _coarse_series(6, 5)
    assert gap_fill_refusal(regular) == (
        "This record has no gaps to fill: its samples are already one "
        "interval apart."
    )

    # The shape the NOAA hindcast had before it was merged onto the hour: an hour
    # that carries two rows, the second at ``:30``, so a 30 min step sits beside
    # the 1 h ones. There is no grid to put a missing sample back on, and the
    # sentence says how many steps are the odd ones.
    uneven = MetoceanSeries(
        timestamps=pd.to_datetime(
            [
                "2020-01-01 00:00",
                "2020-01-01 01:00",
                "2020-01-01 02:00",
                "2020-01-01 02:30",
                "2020-01-01 03:00",
                "2020-01-01 04:00",
                "2020-01-01 07:00",
            ]
        ),
        hs=np.arange(7.0),
        tp=None,
        wind_speed=None,
    )
    refusal = gap_fill_refusal(uneven)
    assert can_fill_gaps(uneven) is False
    assert refusal == (
        "The samples are not evenly spaced: 2 of the 6 step(s) are not a whole "
        "number of the record's 1 h interval (the shortest is 30 min), so filling "
        "the gaps would have to move the samples."
    )


def test_a_filled_record_can_be_resampled_to_the_hour(tmp_path):
    """Roadmap §3 before §4: an error cannot be resampled, a filled gap can."""
    stamps = pd.date_range("2020-01-01", periods=12, freq="3h")
    keep = [0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11]  # 09:00 is missing
    df = pd.DataFrame(
        {
            "timestamp": stamps[keep],
            "hs": np.arange(len(keep), dtype=float),
            "tp": np.full(len(keep), 6.0),
        }
    )
    series = MetoceanSeries.from_csv(_write(tmp_path / "gap_3h.csv", df))
    assert series.has_errors is True  # the import calls the gap an error...
    assert can_fill_gaps(series) is True
    assert can_resample_hourly(series) is False  # ...so the grid is refused

    filled, _ = fill_gaps(series)
    assert len(filled) == 12
    assert filled.has_errors is False
    assert can_resample_hourly(filled) is True
    hourly = resample_hourly(filled)
    assert hourly.sampling_interval == pd.Timedelta(hours=1)
    assert len(hourly) == 34  # the record's own span (33 h), nothing extrapolated


def test_negative_mask_flags_a_row_for_any_value_below_zero():
    """The mask behind *Remove Negatives*: any bound quantity, and never a NaN."""
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="h"),
        hs=np.array([1.0, -0.1, 1.2, np.nan]),
        tp=np.array([6.0, 6.1, 6.2, 6.3]),
        wind_speed=np.array([5.0, 5.1, 5.2, -3.0]),
    )
    # A negative Hs and a negative wind each flag their whole row; the NaN of the
    # last sample is a missing measurement, not a value below zero.
    assert series.negative_mask().tolist() == [False, True, False, True]

    # A current is a quantity like the others, and a zero is a measurement.
    with_current = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
        hs=np.array([0.0, 1.0, 2.0]),
        tp=None,
        wind_speed=None,
        current_speed=np.array([0.0, -0.5, 0.0]),
    )
    assert with_current.negative_mask().tolist() == [False, True, False]

    # A quantity the file does not carry cannot flag anything, and an empty
    # record has nothing to flag.
    assert MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
        hs=np.array([0.0, 3.0]),
        tp=None,
        wind_speed=None,
    ).negative_mask().tolist() == [False, False]
    empty = MetoceanSeries(
        timestamps=pd.DatetimeIndex([]),
        hs=np.array([]),
        tp=None,
        wind_speed=None,
    )
    assert empty.negative_mask().tolist() == []


def test_remove_negatives_refusal_names_the_record_and_the_reason():
    """The gate on *Remove Negatives*: a record with nothing below zero waits."""
    assert remove_negatives_refusal(None) == (
        "Load a metocean file before cleaning it."
    )

    clean = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
        hs=np.array([0.0, 1.0, 2.0]),
        tp=np.array([6.0, np.nan, 6.2]),
        wind_speed=np.array([5.0, 5.1, 5.2]),
    )
    # A zero is a measurement and a NaN is a missing one: neither is below zero.
    assert remove_negatives_refusal(clean) == (
        "This record holds no value below zero in Hs, Tp, wind speed or current, "
        "so there is nothing to remove."
    )

    # One value below zero - in any bound quantity - is enough to clean.
    assert remove_negatives_refusal(
        MetoceanSeries(
            timestamps=pd.date_range("2020-01-01", periods=3, freq="h"),
            hs=np.array([0.0, 1.0, 2.0]),
            tp=None,
            wind_speed=None,
            current_speed=np.array([0.1, 0.2, -0.1]),
        )
    ) == ""


def test_threshold_mask_flags_the_rows_at_or_above_the_value():
    """The mask behind *Remove above*: one quantity, ``>=``, and never a NaN."""
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="h"),
        hs=np.array([1.0, 2.0, 2.5, np.nan]),
        tp=np.array([6.0, 7.0, 8.0, 6.5]),
        wind_speed=np.array([5.0, 15.0, 5.2, 5.3]),
    )
    # The sample sitting exactly on the value counts as above it - the value is the
    # limit the user named - and the NaN is a missing measurement, not a height.
    assert series.threshold_mask("hs", 2.0).tolist() == [False, True, True, False]

    # Each quantity reads its own column: a high wind leaves the waves alone.
    assert series.threshold_mask("wind_speed", 10.0).tolist() == [
        False,
        True,
        False,
        False,
    ]
    assert series.threshold_mask("tp", 8.0).tolist() == [False, False, True, False]

    # A value above every sample, a quantity the file does not carry and an empty
    # record flag nothing.
    assert not series.threshold_mask("hs", 99.0).any()
    assert not series.threshold_mask("current_speed", 0.0).any()
    empty = MetoceanSeries(
        timestamps=pd.DatetimeIndex([]),
        hs=np.array([]),
        tp=None,
        wind_speed=None,
    )
    assert empty.threshold_mask("hs", 0.0).tolist() == []


def test_a_threshold_is_compared_with_a_quantity_not_with_the_time_axis():
    """``value_field_spec`` names what a value can be compared with, and nothing else."""
    assert value_field_spec("hs") == ("Hs", "m")
    assert value_field_spec("tp") == ("Tp", "s")
    assert value_field_spec("wind_speed") == ("wind speed", "m/s")
    assert value_field_spec("current_speed") == ("current speed", "m/s")
    # The timestamp holds a date, so it has no value to compare with - and a name
    # that is no field at all is refused just the same, listing what there is.
    for field_name in ("timestamps", "hs_measured", ""):
        with pytest.raises(ValueError) as refusal:
            value_field_spec(field_name)
        assert "No value can be compared with" in str(refusal.value)
        assert "hs, tp, wind_speed, current_speed" in str(refusal.value)

    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
        hs=np.array([1.0, 2.0]),
        tp=None,
        wind_speed=None,
    )
    with pytest.raises(ValueError):
        series.threshold_mask("timestamps", 1.0)


def test_available_value_fields_lists_the_quantities_the_record_carries():
    """The dialog offers the record's own quantities, in the tab's order."""
    assert available_value_fields(None) == []
    series = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
        hs=np.array([1.0, 2.0]),
        tp=None,
        wind_speed=np.array([5.0, 6.0]),
        current_speed=np.array([0.1, 0.2]),
    )
    assert available_value_fields(series) == ["hs", "wind_speed", "current_speed"]

    # A wave-only file offers Hs alone; a record with nothing bound offers none.
    assert available_value_fields(
        MetoceanSeries(
            timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
            hs=np.array([1.0, 2.0]),
            tp=None,
            wind_speed=None,
        )
    ) == ["hs"]
    assert available_value_fields(
        MetoceanSeries(
            timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
            hs=None,
            tp=None,
            wind_speed=None,
        )
    ) == []


def test_remove_above_refusal_names_the_choice_and_the_reason():
    """The gate on *Remove above*: a button without a record, a dialog without rows."""
    assert remove_above_refusal(None) == (
        "Load a metocean file before removing its rows."
    )

    waves = MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="h"),
        hs=np.array([1.0, 2.0, 2.5, 3.0]),
        tp=np.array([6.0, 7.0, 8.0, 6.5]),
        wind_speed=None,
    )
    # Without a choice it is the gate on the button, and this record can act.
    assert remove_above_refusal(waves) == ""
    assert remove_above_refusal(waves, "hs") == ""  # no value yet: nothing to judge

    # A record with nothing bound has no quantity to compare a value with.
    assert remove_above_refusal(
        MetoceanSeries(
            timestamps=pd.date_range("2020-01-01", periods=2, freq="h"),
            hs=None,
            tp=None,
            wind_speed=None,
        )
    ) == (
        "This record holds no Hs, Tp, wind speed or current, so no value can be "
        "compared with a threshold."
    )

    # The gate on the choice itself, in the words the dialog prints: nothing above a
    # value of 99 m, and nothing left if every sample is at or above 1 m.
    assert remove_above_refusal(waves, "hs", 99.0) == (
        "No sample holds Hs at or above 99 m, so there is nothing to remove."
    )
    assert remove_above_refusal(waves, "hs", 1.0) == (
        "Every sample holds Hs at or above 1 m - at least one sample must remain."
    )
    # A deletion is what lies between the two, and a whole unit and a fraction are
    # spelled as they were typed.
    assert remove_above_refusal(waves, "hs", 2.0) == ""
    assert remove_above_refusal(waves, "tp", 8.0) == ""
    assert remove_above_refusal(waves, "tp", 8.5) == (
        "No sample holds Tp at or above 8.5 s, so there is nothing to remove."
    )


    """The four numbers the import tab prints beside the preview, and how many."""
    stats = numeric_statistics([1.0, 1.2, 1.4])
    assert stats.count == 3
    assert stats.maximum == pytest.approx(1.4)
    assert stats.minimum == pytest.approx(1.0)
    assert stats.mean == pytest.approx(1.2)
    # Population standard deviation (ddof=0), not the sample one.
    assert stats.std == pytest.approx(np.std([1.0, 1.2, 1.4]))


def test_numeric_statistics_leaves_missing_measurements_out():
    """A NaN is no measurement: it neither lowers a minimum nor counts as a zero."""
    stats = numeric_statistics(np.array([2.0, np.nan, 4.0, np.inf, -np.inf]))
    assert stats.count == 2
    assert stats.maximum == pytest.approx(4.0)
    assert stats.minimum == pytest.approx(2.0)
    assert stats.mean == pytest.approx(3.0)
    assert stats.std == pytest.approx(1.0)


def test_numeric_statistics_of_a_column_without_values_is_empty():
    """Nothing loaded, an empty column and an all-NaN one all read ``-``."""
    for no_values in (None, [], np.array([np.nan, np.nan])):
        stats = numeric_statistics(no_values)
        assert stats.count == 0
        assert stats.maximum is None
        assert stats.minimum is None
        assert stats.mean is None
        assert stats.std is None

