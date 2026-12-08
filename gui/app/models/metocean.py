"""Metocean time-series model: CSV loading and data-quality validation.

A metocean series is one sample per timestamp holding significant wave height
(Hs), wave period (Tp), wind speed and, optionally, current speed. Timestamps are
assumed to be evenly spaced; this module validates that assumption and reports
gaps / missing values.

Columns are auto-detected from a list of common aliases, but callers may bind each
quantity explicitly through ``column_map``. A quantity that the file does not
contain can be marked :data:`NOT_AVAILABLE`: the corresponding sample array is then
``None``, a warning is recorded, and the operational limit that uses it is ignored
downstream.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

# Accepted (case-insensitive) column aliases for each quantity. Comparison ignores
# spaces, '_' and '-' (see suggest_column_map), and "vwh"/"vtpk"/"wspd"/"vcar" are
# the MEDS / Environment Canada moored-buoy mnemonics used by
# testfiles/c45159.csv.
_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "timestamp": (
        "timestamp", "time", "datetime", "date", "date_time", "date-time", "datetime_utc",
    ),
    "hs": ("hs", "swh", "significant_wave_height", "wave_height", "hsig", "vwh"),
    "tp": ("tp", "tp_s", "wave_period", "peak_period", "tpeak", "vtpk"),
    "wind_speed": ("wind", "wind_speed", "windspeed", "ws", "u10", "wind10", "wspd"),
    "current_speed": (
        "current", "current_speed", "currentspeed", "cs", "curr", "vcar",
    ),
}

#: Sentinel value for ``column_map`` meaning "this variable is not available".
#: ``None`` is accepted as an equivalent shorthand.
NOT_AVAILABLE = "__not_available__"

# Only the time axis is mandatory; every physical variable may be marked
# "Not available" when the file does not contain it.
REQUIRED_FIELDS = ("timestamp",)
OPTIONAL_FIELDS = ("hs", "tp", "wind_speed", "current_speed")

#: Logical fields offered by the column-binding UI, in display order.
BINDABLE_FIELDS = ("timestamp", "hs", "tp", "wind_speed", "current_speed")

#: Human-readable labels used in the UI and in validation messages.
FIELD_LABELS: dict[str, str] = {
    "timestamp": "Timestamp",
    "hs": "Hs - wave height (m)",
    "tp": "Tp - wave period (s)",
    "wind_speed": "Wind speed (m/s)",
    "current_speed": "Current speed (m/s)",
}


#: Header used for each quantity when a series is written back to a CSV file: the
#: file keeps the logical meaning of the columns, not the source column names.
EXPORT_LABELS: dict[str, str] = {
    "timestamp": "timestamp",
    "hs": "Hs",
    "tp": "Tp",
    "wind_speed": "Windspeed",
    "current_speed": "Current",
}


class MetoceanFormatError(ValueError):
    """Raised when a metocean file cannot be parsed into a usable series."""


#: How many raw lines the import dialog shows when the layout is chosen.
HEAD_LINE_COUNT = 10


@dataclass(frozen=True)
class CsvLayout:
    """Where a CSV file keeps its column names and where its data starts.

    ``header_row`` and ``first_data_row`` are 0-based line numbers in the file.
    ``header_row=None`` marks a file without a header line: its columns are then
    named ``Column 1``, ``Column 2``, ... and ``first_data_row`` also gives the
    column count. Hindcast exports often start with a preamble (site, units, export
    date), so the names and the data rarely sit on the first two lines.
    """

    header_row: Optional[int] = 0
    first_data_row: int = 1

    def __post_init__(self) -> None:
        if self.first_data_row < 0:
            raise ValueError("The first data row cannot be negative.")
        if self.header_row is None:
            return
        if self.header_row < 0:
            raise ValueError("The header row cannot be negative.")
        if self.header_row >= self.first_data_row:
            raise ValueError("The header row must come before the first data row.")


#: Layout of a plain export: names on the first line, data from the second.
DEFAULT_LAYOUT = CsvLayout()


@dataclass
class ValidationIssue:
    """A single data-quality finding."""

    severity: str  # "error" | "warning"
    message: str


@dataclass(frozen=True)
class ColumnStatistics:
    """The range of one numeric column: what the import tab prints beside it.

    ``count`` is the number of finite samples the four numbers were read from;
    the others are ``None`` when the column has no finite value at all (an empty
    record, or a column of missing measurements).
    """

    count: int
    maximum: Optional[float] = None
    minimum: Optional[float] = None
    mean: Optional[float] = None
    std: Optional[float] = None


def numeric_statistics(values) -> ColumnStatistics:
    """Maximum, minimum, mean and standard deviation of ``values``.

    Non-finite samples (NaN) are missing measurements, not values, so they are
    left out of every number - exactly as the analyses treat them. A ``None``
    array, an empty one or a column of nothing but NaN gives :class:`ColumnStatistics`
    with ``count == 0`` and all four numbers ``None``.

    The standard deviation is the **population** one (``numpy``'s default,
    ``ddof=0``): the record on screen is the whole population being described,
    not a sample drawn from a larger one.
    """
    if values is None:
        return ColumnStatistics(count=0)
    data = np.asarray(values, dtype=float)
    data = data[np.isfinite(data)]
    if data.size == 0:
        return ColumnStatistics(count=0)
    return ColumnStatistics(
        count=int(data.size),
        maximum=float(data.max()),
        minimum=float(data.min()),
        mean=float(data.mean()),
        std=float(data.std()),
    )


@dataclass
class MetoceanSeries:
    """A metocean hindcast series, one sample per timestamp.

    ``hs``, ``tp``, ``wind_speed`` and ``current_speed`` are ``None`` when the
    corresponding data is not available in the source file.
    """

    timestamps: pd.DatetimeIndex
    hs: Optional[np.ndarray]
    tp: Optional[np.ndarray]
    wind_speed: Optional[np.ndarray]
    current_speed: Optional[np.ndarray] = None
    issues: list[ValidationIssue] = field(default_factory=list)
    #: Logical field -> source CSV column, for display purposes (e.g. Hs <- "VWH$").
    column_names: dict[str, str] = field(default_factory=dict)
    #: CSV file the series was read from, ``None`` when it was built in memory.
    #: Provenance only: the export dialogs propose to write beside it.
    source_path: Optional[Path] = None

    def __len__(self) -> int:
        return len(self.timestamps)

    def source_column(self, field_name: str) -> Optional[str]:
        """CSV column that supplied ``field_name``, or ``None`` if unknown."""
        return self.column_names.get(field_name)

    @property
    def has_errors(self) -> bool:
        return any(issue.severity == "error" for issue in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(issue.severity == "warning" for issue in self.issues)

    @property
    def has_hs(self) -> bool:
        return self.hs is not None

    @property
    def has_tp(self) -> bool:
        return self.tp is not None

    @property
    def has_wind_speed(self) -> bool:
        return self.wind_speed is not None

    @property
    def has_current(self) -> bool:
        return self.current_speed is not None

    @property
    def sampling_interval(self) -> Optional[pd.Timedelta]:
        """The most common (modal) interval between consecutive timestamps."""
        if len(self.timestamps) < 2:
            return None
        diffs = pd.Series(self.timestamps).diff().dropna()
        if diffs.empty:
            return None
        mode = diffs.mode()
        if mode.empty:
            return None
        return mode.iloc[0]

    @property
    def average_interval(self) -> Optional[pd.Timedelta]:
        """Mean interval between consecutive samples: the record's average spacing.

        The mean of the differences is the span divided by the number of steps, so it
        is read in one subtraction however long the record is. It is what a coarse
        hindcast is judged by - a record whose samples are 2 h and 4 h apart in turn
        averages 3 h - while :attr:`sampling_interval` (the mode) still names the
        spacing most of its steps use. ``None`` when there are fewer than two samples
        or a timestamp is missing.
        """
        if len(self.timestamps) < 2:
            return None
        span = self.timestamps[-1] - self.timestamps[0]
        if pd.isna(span):
            return None
        return span / (len(self.timestamps) - 1)

    def summary(self) -> str:
        """Human-readable one-block summary for the UI."""
        lines = [f"Samples: {len(self)}"]
        interval = self.sampling_interval
        if interval is not None:
            lines.append(f"Sampling interval: {interval}")
        else:
            lines.append("Sampling interval: unknown")
        if len(self.timestamps):
            lines.append(f"First timestamp: {self.timestamps[0]}")
            lines.append(f"Last timestamp:  {self.timestamps[-1]}")
        lines.append("Hs data: " + ("present" if self.has_hs else "not available"))
        lines.append("Tp data: " + ("present" if self.has_tp else "not available"))
        lines.append(
            "Wind data: " + ("present" if self.has_wind_speed else "not available")
        )
        lines.append(
            "Current data: " + ("present" if self.has_current else "not available")
        )
        if self.issues:
            lines.append("Issues:")
            for issue in self.issues:
                lines.append(f"  [{issue.severity}] {issue.message}")
        else:
            lines.append("Issues: none")
        return "\n".join(lines)

    def negative_mask(self) -> np.ndarray:
        """Boolean mask of the samples that hold a negative value.

        A row is flagged when **any** bound quantity is below zero - Hs, Tp, wind
        speed or current: a negative height, period or speed is not a measurement
        (the NOAA hindcast carries a handful of negative waves, which is what the
        import tab's *Remove Negatives* is for). A quantity the file does not carry
        cannot flag anything, and a non-finite sample (NaN) is a missing
        measurement, not a negative one, so it is left alone.
        """
        mask = np.zeros(len(self), dtype=bool)
        for field_name in OPTIONAL_FIELDS:
            values = getattr(self, field_name)
            if values is not None:
                mask |= np.asarray(values, dtype=float) < 0
        return mask

    def threshold_mask(self, field_name: str, threshold: float) -> np.ndarray:
        """Boolean mask of the samples whose ``field_name`` is at or above a value.

        The rule behind the import tab's *Remove above*: a sample sitting exactly on
        the value typed counts as above it, because that value is the limit the user
        named rather than a measurement to keep. A ``NaN`` - a missing measurement -
        is never at or above a value, and a quantity the file does not carry flags
        nothing, exactly as in :meth:`negative_mask`.

        Raises ``ValueError`` for a field that is not one of the bound quantities
        (:data:`VALUE_FIELDS`): the timestamp holds a date, not a value to compare.
        """
        value_field_spec(field_name)  # a quantity, never the time axis
        values = getattr(self, field_name, None)
        if values is None:
            return np.zeros(len(self), dtype=bool)
        return np.asarray(values, dtype=float) >= float(threshold)

    def to_frame(self) -> pd.DataFrame:
        """The samples as a DataFrame with the canonical :data:`EXPORT_LABELS`.

        Only the quantities that are available become columns, in the order
        ``timestamp``, ``Hs``, ``Tp``, ``Windspeed``, ``Current``; the source column
        names of the imported file are not reused. Timestamps are left as datetimes
        so pandas writes ISO values that reload without a parsing surprise.
        """
        data: dict[str, object] = {EXPORT_LABELS["timestamp"]: self.timestamps}
        for field_name in OPTIONAL_FIELDS:
            values = getattr(self, field_name)
            if values is not None:
                data[EXPORT_LABELS[field_name]] = values
        return pd.DataFrame(data)

    @classmethod
    def from_csv(
        cls,
        path: str | Path,
        column_map: Optional[dict[str, Optional[str]]] = None,
        layout: Optional[CsvLayout] = None,
    ) -> "MetoceanSeries":
        """Load and validate a metocean CSV file.

        ``column_map`` optionally binds a logical field to a CSV column, e.g.
        ``{"hs": "Hm0"}``. Pass :data:`NOT_AVAILABLE` (or ``None``) to declare that
        a variable is absent from the file; its array is then ``None`` and a
        warning is recorded. ``timestamp`` is always required. ``layout`` says
        where the column names and the data start (see :class:`CsvLayout`); by
        default the names are on the first line and the data from the second.
        """
        return cls.from_frame(
            read_csv_frame(path, layout), column_map, source_path=path
        )

    @classmethod
    def from_frame(
        cls,
        frame: pd.DataFrame,
        column_map: Optional[dict[str, Optional[str]]] = None,
        source_path: str | Path | None = None,
    ) -> "MetoceanSeries":
        """Build and validate a series from an already-read CSV frame.

        Splitting this from :meth:`from_csv` lets the UI keep the parsed file and
        re-apply a different ``column_map`` without reading it again. ``source_path``
        records where the frame came from, as provenance only.
        """
        if frame.empty:
            raise MetoceanFormatError("The file contains no data rows.")

        mapping = _resolve_columns(list(frame.columns), column_map)
        issues: list[ValidationIssue] = []

        # Variables the caller marked "Not available" (or that could not be
        # detected) are loaded as None and reported as warnings so the analysis
        # can still run, ignoring the corresponding operational limit.
        for field_name in OPTIONAL_FIELDS:
            if field_name not in mapping:
                issues.append(
                    ValidationIssue(
                        "warning",
                        f"'{FIELD_LABELS[field_name]}' is not available; the limit "
                        "that uses it will be ignored.",
                    )
                )

        raw_ts = pd.to_datetime(frame[mapping["timestamp"]], errors="coerce")
        timestamps = pd.DatetimeIndex(raw_ts)

        hs = _optional_numeric_array(frame, mapping, "hs", issues)
        tp = _optional_numeric_array(frame, mapping, "tp", issues)
        wind = _optional_numeric_array(frame, mapping, "wind_speed", issues)
        current = _optional_numeric_array(frame, mapping, "current_speed", issues)

        time_issues, _ = _validate_time_axis(timestamps)
        issues.extend(time_issues)

        for field_name, arr in (("hs", hs), ("tp", tp), ("wind_speed", wind)):
            if arr is not None and np.any(arr < 0):
                issues.append(
                    ValidationIssue(
                        "warning",
                        f"{int(np.sum(arr < 0))} negative value(s) in '{field_name}'.",
                    )
                )

        return cls(
            timestamps=timestamps,
            hs=hs,
            tp=tp,
            wind_speed=wind,
            current_speed=current,
            issues=issues,
            column_names={field: column for field, column in mapping.items()},
            source_path=Path(source_path) if source_path else None,
        )


def write_csv_frame(frame: pd.DataFrame, path: str | Path) -> Path:
    """Write ``frame`` to ``path`` as a CSV file (no index), returning the path."""
    path = Path(path)
    try:
        frame.to_csv(path, index=False, encoding="utf-8")
    except OSError as exc:
        raise MetoceanFormatError(f"Unable to write '{path}': {exc}") from exc
    return path


def save_series_csv(series: "MetoceanSeries", path: str | Path) -> Path:
    """Save ``series`` as a CSV file with the canonical :data:`EXPORT_LABELS`.

    What is written is the *edited* series: the quantities that are available
    (renamed ``timestamp``, ``Hs``, ``Tp``, ``Windspeed``, ``Current``) and only
    the samples the user kept, so reloading the file gives the analysed data back.
    """
    return write_csv_frame(series.to_frame(), path)


def read_head_lines(path: str | Path, count: int = HEAD_LINE_COUNT) -> list[str]:
    """Return the first ``count`` raw lines of a file, line endings stripped.

    Used to show a file's opening lines to the user, so the header line and the
    first data row can be placed by looking at the file itself. Decoding is lenient
    (UTF-8 when possible, Latin-1 otherwise), so an odd byte cannot stop the
    preview: what matters here is recognising the layout, not the exact bytes.
    """
    path = Path(path)
    if not path.is_file():
        raise MetoceanFormatError(f"File not found: {path}")
    lines: list[str] = []
    try:
        with path.open("rb") as handle:
            for raw in handle:
                lines.append(_decode_line(raw))
                if len(lines) >= count:
                    break
    except OSError as exc:  # pragma: no cover - depends on the file system
        raise MetoceanFormatError(f"Unable to read '{path}': {exc}") from exc
    return lines


def read_csv_frame(
    path: str | Path, layout: Optional[CsvLayout] = None
) -> pd.DataFrame:
    """Read a metocean CSV into a DataFrame without interpreting its columns.

    ``layout`` says which line holds the column names and where the data starts
    (see :class:`CsvLayout`). Everything before the first data line is skipped -
    including the header line, whose names are read separately - so a preamble, a
    units line, or a header that is narrower than the data (a trailing comma on
    every data line is common) cannot confuse the parser.

    Kept separate from :meth:`MetoceanSeries.from_csv` so the UI can cache the
    parsed file and re-apply a different ``column_map`` without touching the disk.
    """
    path = Path(path)
    layout = layout or DEFAULT_LAYOUT
    if not path.is_file():
        raise MetoceanFormatError(f"File not found: {path}")
    skip = list(range(layout.first_data_row))
    try:
        frame = pd.read_csv(path, header=None, skiprows=skip or None)
    except pd.errors.EmptyDataError as exc:
        raise MetoceanFormatError("The file contains no data rows.") from exc
    except Exception as exc:  # pragma: no cover - depends on file contents
        raise MetoceanFormatError(f"Unable to read CSV: {exc}") from exc
    if frame.empty:
        raise MetoceanFormatError("The file contains no data rows.")
    names = _header_names(path, layout)
    if len(names) > frame.shape[1]:
        names = names[: frame.shape[1]]
    elif len(names) < frame.shape[1]:
        names += [
            f"Column {index + 1}" for index in range(len(names), frame.shape[1])
        ]
    frame = frame.iloc[:, : len(names)]
    frame.columns = names
    frame = _drop_trailing_empty_columns(frame)
    if frame.shape[1] == 0:
        raise MetoceanFormatError("The file contains no data rows.")
    return frame


def read_columns(
    path: str | Path, layout: Optional[CsvLayout] = None
) -> list[str]:
    """Column names of a CSV file, for the given layout, without its data rows."""
    path = Path(path)
    if not path.is_file():
        raise MetoceanFormatError(f"File not found: {path}")
    return _header_names(path, layout or DEFAULT_LAYOUT)


def _decode_line(raw: bytes) -> str:
    """One physical line of a file as text, without its line ending."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return text.rstrip("\r\n")


def _header_names(path: Path, layout: CsvLayout) -> list[str]:
    """Column names implied by ``layout``, from the header and first data line.

    The header line gives the names; without a header line the first data line only
    gives the number of columns, which are then numbered. Both lines are measured
    because a header may be narrower than the data (a trailing comma on the data
    lines adds a field the header does not have), and the wider one wins.
    """
    values: list = []
    width = 0
    if layout.header_row is not None:
        values = _read_line(path, layout.header_row)
        if values is None:
            raise MetoceanFormatError(
                f"Line {layout.header_row + 1} does not exist in the file, so it "
                "cannot hold the column names."
            )
        width = _text_width(values)
    data = _read_line(path, layout.first_data_row)
    if data is not None:
        width = max(width, _text_width(data))
    if width == 0:
        raise MetoceanFormatError("The file contains no data rows.")
    return column_names(values, width)


def _read_line(path: Path, index: int) -> Optional[list]:
    """Values of line ``index`` (0-based), or ``None`` when the file is shorter."""
    try:
        frame = pd.read_csv(
            path, header=None, skiprows=list(range(index)) or None, nrows=1
        )
    except pd.errors.EmptyDataError:
        return None
    except Exception as exc:  # pragma: no cover - depends on file contents
        raise MetoceanFormatError(f"Unable to read CSV: {exc}") from exc
    if frame.empty:
        return None
    return list(frame.iloc[0])


def _text_width(values: list) -> int:
    """Number of values up to the last one that is not blank (a trailing comma)."""
    width = len(values)
    while width and _is_blank_value(values[width - 1]):
        width -= 1
    return width


def _is_blank_value(value: object) -> bool:
    """True for a missing value or for text that is empty once stripped."""
    if value is None:
        return True
    if not isinstance(value, str) and pd.isna(value):
        return True
    return not str(value).strip()


def column_names(values: list, count: int) -> list[str]:
    """Names for ``count`` columns: ``values`` cleaned, missing/blank ones numbered.

    Blank names (a trailing comma leaves one) and duplicate names (a file may repeat
    a column) are made unique, because the column combos select a column by name.
    Shared with the import dialog, which shows the names before the file is read.
    """
    names: list[str] = []
    for index in range(count):
        value = values[index] if index < len(values) else None
        text = "" if value is None else str(value).strip()
        if not text or text.lower() == "nan":
            text = f"Column {index + 1}"
        names.append(text)
    seen: dict[str, int] = {}
    unique: list[str] = []
    for name in names:
        if name in seen:
            seen[name] += 1
            unique.append(f"{name}.{seen[name]}")
        else:
            seen[name] = 0
            unique.append(name)
    return unique


def _drop_trailing_empty_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Drop the columns on the right that hold no value at all.

    A trailing comma on every data line makes pandas add an empty extra column (all
    blanks), and a provider may leave a whole quantity blank; neither is data, so
    neither is offered as a column to bind.
    """
    last = frame.shape[1] - 1
    while last >= 0 and _is_blank_column(frame.iloc[:, last]):
        last -= 1
    return frame.iloc[:, : last + 1]


def _is_blank_column(column: pd.Series) -> bool:
    """True when every value of ``column`` is missing or empty text."""
    if column.isna().all():
        return True
    if column.dtype.kind in "biufcM":  # a number or a date is data
        return False
    text = column.astype("string").str.strip()
    return bool((text.isna() | text.eq("")).all())


def _normalize_column(name: object) -> str:
    """Lowercase ``name`` and drop everything that is not alphanumeric.

    Lets ``WaveHeight``, ``Wave Height`` and ``wave-height`` all match the
    ``wave_height`` alias.
    """
    return "".join(ch for ch in str(name).strip().lower() if ch.isalnum())


def suggest_column_map(columns: list) -> dict[str, Optional[str]]:
    """Best-guess mapping of logical fields to columns.

    Returns one entry per bindable field; the value is the detected column name or
    ``None`` when no known alias matched (the UI offers "Not available" then).
    An exact (case-insensitive) alias match wins; otherwise separators and casing
    are ignored so ``Wave Height`` still maps to Hs.
    """
    exact = {str(col).strip().lower(): str(col) for col in columns}
    loose = {_normalize_column(col): str(col) for col in columns}

    suggestions: dict[str, Optional[str]] = {}
    for field_name, aliases in _COLUMN_ALIASES.items():
        match = next((exact[alias] for alias in aliases if alias in exact), None)
        if match is None:
            match = next(
                (
                    loose[normalized]
                    for normalized in (_normalize_column(a) for a in aliases)
                    if normalized in loose
                ),
                None,
            )
        suggestions[field_name] = match
    return suggestions


def _is_not_available(choice: object) -> bool:
    return choice is None or choice == NOT_AVAILABLE


def _resolve_columns(
    columns: list, override: Optional[dict[str, Optional[str]]] = None
) -> dict[str, str]:
    """Map logical field names to actual DataFrame column names.

    Fields that the caller marked :data:`NOT_AVAILABLE` (or ``None``), and fields
    where no alias matched, are omitted from the result. Only ``timestamp`` is
    mandatory and raises :class:`MetoceanFormatError` when it cannot be resolved.
    """
    override = override or {}
    suggestions = suggest_column_map(columns)
    mapping: dict[str, str] = {}

    for field_name in _COLUMN_ALIASES:
        if field_name in override:
            chosen = override[field_name]
            if _is_not_available(chosen):
                continue
            chosen = str(chosen)
            if chosen not in [str(col) for col in columns]:
                raise MetoceanFormatError(
                    f"Overridden column '{chosen}' for '{field_name}' was not found."
                )
            mapping[field_name] = chosen
            continue

        suggested = suggestions[field_name]
        if suggested is not None:
            mapping[field_name] = suggested

    missing = [name for name in REQUIRED_FIELDS if name not in mapping]
    if missing:
        raise MetoceanFormatError(
            "Missing required column(s): "
            + ", ".join(FIELD_LABELS.get(name, name) for name in missing)
            + ". Available columns: "
            + ", ".join(str(col) for col in columns)
        )
    return mapping


def _optional_numeric_array(
    frame: pd.DataFrame,
    mapping: dict[str, str],
    field_name: str,
    issues: list[ValidationIssue],
) -> Optional[np.ndarray]:
    """Numeric values for ``field_name``, or ``None`` when it is not available."""
    if field_name not in mapping:
        return None
    return _numeric_array(frame[mapping[field_name]], field_name, issues)


def _numeric_array(
    series: pd.Series, field_name: str, issues: list[ValidationIssue]
) -> np.ndarray:
    values = pd.to_numeric(series, errors="coerce")
    n_missing = int(values.isna().sum())
    if n_missing:
        issues.append(
            ValidationIssue(
                "error", f"{n_missing} missing/invalid value(s) in '{field_name}'."
            )
        )
    return values.to_numpy(dtype=float)


def _validate_time_axis(
    timestamps: pd.DatetimeIndex,
) -> tuple[list[ValidationIssue], Optional[int]]:
    """Validate ordering and sampling interval; return issues and expected step (s)."""
    issues: list[ValidationIssue] = []
    if len(timestamps) == 0:
        issues.append(ValidationIssue("error", "The series has no samples."))
        return issues, None

    values = timestamps.to_numpy()
    n_nat = int(np.isnat(values).sum())
    if n_nat:
        issues.append(
            ValidationIssue(
                "error",
                f"{n_nat} timestamp(s) could not be parsed; gap checks were skipped.",
            )
        )
        return issues, None

    if len(timestamps) == 1:
        issues.append(
            ValidationIssue(
                "warning", "Only one sample; cannot check the sampling interval."
            )
        )
        return issues, None

    diffs = np.diff(values).astype("timedelta64[s]").astype(np.int64)
    unique, counts = np.unique(diffs, return_counts=True)
    expected = int(unique[int(np.argmax(counts))])
    if expected <= 0:
        issues.append(
            ValidationIssue(
                "error",
                "Sampling interval could not be determined (timestamps are non-increasing).",
            )
        )
        return issues, None

    if unique.size > 1:
        gaps = diffs[diffs > expected]
        if gaps.size:
            missing = int(np.sum(np.floor(gaps / expected) - 1))
            issues.append(
                ValidationIssue(
                    "error",
                    f"{gaps.size} gap(s) detected; about {missing} missing sample(s). "
                    f"Expected interval = {expected} s.",
                )
            )
        irregular = int(np.sum(diffs < expected))
        if irregular:
            issues.append(
                ValidationIssue(
                    "error",
                    f"{irregular} duplicate or out-of-order step(s) (< expected interval).",
                )
            )

    return issues, expected


# -- resampling to the model's hourly grid -----------------------------------
#
# Roadmap section 4: the model's timestep *is* the interval of the record, so a
# 3-hourly hindcast models a 4 h operation as 6 h of work. Putting the record on a
# 1-hour grid gives the operation whole steps again - at the price of inventing
# samples, which the resulting series says in its own issues so that interpolated
# data is never mistaken for measurements.

#: The model's own timestep, in minutes: the finest grid it is fed (roadmap §4).
HOURLY_MINUTES = 60
#: The same step as a timedelta, to compare with a sampling interval.
HOURLY = pd.Timedelta(minutes=HOURLY_MINUTES)


def interval_text(interval: Optional[pd.Timedelta]) -> str:
    """An interval as a person says it: ``3 h``, ``1 h 30 min``, ``45 min``.

    The summary prints a timedelta (``0 days 03:00:00``), which is exact but hard to
    read in a sentence; the proposals and the refusals say it this way instead.
    """
    if interval is None:
        return "unknown"
    total = int(round(abs(interval.total_seconds())))
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    if hours and minutes:
        return f"{hours} h {minutes:02d} min"
    if hours:
        return f"{hours} h"
    return f"{minutes} min"


def interp_spline(x: np.ndarray, y: np.ndarray, xi: np.ndarray) -> np.ndarray:
    """Not-a-knot cubic spline through ``(x, y)``, evaluated at ``xi``.

    The equivalent of MATLAB's ``interp1(x, y, xi, 'spline')``, in numpy only
    (``gui/requirements.txt`` has no SciPy and stays that way). The spline
    interpolates every sample, is twice differentiable everywhere, and its third
    derivative is continuous across the second and the second-to-last knot - the
    "not-a-knot" end condition, which is what makes it reproduce a cubic exactly
    instead of flattening the ends. Values of ``xi`` outside ``x`` come from the
    end polynomials, as in ``interp1``; a caller that only wants to fill in the
    record passes a grid within ``x``.

    Shared with the gap filler of roadmap §3, so the two cannot disagree about what
    a spline through a hindcast is.

    Two and three samples cannot carry a not-a-knot spline: a straight line is the
    only cubic through two points, and three points leave one degree of freedom,
    which MATLAB spends on the parabola through them (its ``spline`` does the same).
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    xi = np.asarray(xi, dtype=float)
    if x.ndim != 1 or y.ndim != 1 or xi.ndim != 1:
        raise ValueError("interp_spline takes one-dimensional arrays.")
    if x.size != y.size:
        raise ValueError(
            f"x and y must have the same length, got {x.size} and {y.size}."
        )
    if x.size == 0:
        raise ValueError("interp_spline needs at least one sample.")
    if np.any(np.diff(x) <= 0):
        raise ValueError("x must be strictly increasing.")
    if x.size == 1:
        return np.full(xi.shape, y[0])
    if x.size == 2:
        # The straight line through them, continued past the ends like the spline.
        return y[0] + (y[1] - y[0]) / (x[1] - x[0]) * (xi - x[0])
    if x.size == 3:
        # Centred first, so the fit does not depend on the magnitude of the dates.
        return np.polyval(np.polyfit(x - x[0], y, 2), xi - x[0])
    return _evaluate_spline(x, y, _spline_derivatives(x, y), xi)


def _spline_derivatives(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Slopes at the knots of the not-a-knot cubic spline through ``(x, y)``.

    The spline is described by its second derivative ``m`` at every knot, which is
    what makes the conditions local: the second derivative is linear between two
    knots, and asking for it to be continuous at knot ``i`` is the tridiagonal
    equation

        h_(i-1) m_(i-1) + 2 (h_(i-1) + h_i) m_i + h_i m_(i+1) = 6 (s_i - s_(i-1))

    with ``h`` the knot spacing and ``s`` the secant slopes.

    The end conditions are not-a-knot: the two pieces either side of the second knot
    are one cubic, so its third derivative ``(m_(i+1) - m_i) / h_i`` agrees across
    that knot - and likewise at the second-to-last knot. Each of those conditions
    also gives the second derivative at the outer knot, so substituting it into the
    continuity equation of knots 1 and n-2 removes those two equations' neighbours
    and leaves a tridiagonal system of ``n - 2`` unknowns. Only numpy is needed: the
    system is swept (Thomas) rather than inverted.

    Solving for the second derivative instead of the slope matters: the not-a-knot
    conditions are one line each in ``m``, and reproduce a cubic exactly (the
    textbook check), which is what a hindcast resampled from six-hourly to hourly
    needs if its peaks are not to be flattened.
    """
    n = x.size
    h = np.diff(x)
    secant = np.diff(y) / h
    count = n - 2

    lower = np.zeros(count)
    diagonal = np.zeros(count)
    upper = np.zeros(count)
    rhs = 6.0 * np.diff(secant)  # 6 (s_i - s_(i-1)) for knots 1 .. n-2

    # Knots 2 .. n-3: the plain continuity equation, h_(i-1) on the left and h_i on
    # the right (index j in this block is knot j + 1).
    if count > 2:
        lower[1:-1] = h[1 : count - 1]
        diagonal[1:-1] = 2.0 * (h[1 : count - 1] + h[2:count])
        upper[1:-1] = h[2:count]

    # Knot 1 and knot n-2: the not-a-knot condition with the outer knot eliminated.
    first, second_gap = h[0], h[1]
    diagonal[0] = 2.0 * (first + second_gap) + first * (first + second_gap) / second_gap
    upper[0] = second_gap - first * first / second_gap
    last, penultimate = h[-1], h[-2]
    lower[-1] = penultimate - last * last / penultimate
    diagonal[-1] = (
        2.0 * (penultimate + last) + last * (penultimate + last) / penultimate
    )

    second = np.empty(n)
    second[1:-1] = _solve_tridiagonal(lower, diagonal, upper, rhs)
    # The outer knots, from the not-a-knot conditions themselves.
    second[0] = ((first + second_gap) * second[1] - first * second[2]) / second_gap
    second[-1] = (
        (penultimate + last) * second[-2] - last * second[-3]
    ) / penultimate

    # The slope at a knot of an interval with known end second derivatives:
    # d = secant - h (2 m_i + m_(i+1)) / 6, or the same read from the right.
    slopes = np.empty(n)
    slopes[:-1] = secant - h * (2.0 * second[:-1] + second[1:]) / 6.0
    slopes[-1] = secant[-1] + h[-1] * (second[-2] + 2.0 * second[-1]) / 6.0
    return slopes


def _solve_tridiagonal(
    lower: np.ndarray,
    diagonal: np.ndarray,
    upper: np.ndarray,
    rhs: np.ndarray,
) -> np.ndarray:
    """Solve a tridiagonal system in one forward and one backward sweep (Thomas).

    Written as a loop over the knots rather than a dense solve: the matrix is never
    built, so a year of six-hourly samples (1460 unknowns) costs microseconds and a
    longer record costs no more memory.
    """
    count = diagonal.size
    diagonal = np.array(diagonal, dtype=float, copy=True)
    rhs = np.array(rhs, dtype=float, copy=True)
    for index in range(1, count):
        factor = lower[index] / diagonal[index - 1]
        diagonal[index] -= factor * upper[index - 1]
        rhs[index] -= factor * rhs[index - 1]
    solution = np.empty(count)
    solution[-1] = rhs[-1] / diagonal[-1]
    for index in range(count - 2, -1, -1):
        solution[index] = (
            rhs[index] - upper[index] * solution[index + 1]
        ) / diagonal[index]
    return solution


def _evaluate_spline(
    x: np.ndarray, y: np.ndarray, slopes: np.ndarray, xi: np.ndarray
) -> np.ndarray:
    """The cubic Hermite pieces of ``(x, y, slopes)`` at ``xi`` (no bounds check)."""
    h = np.diff(x)
    index = np.clip(np.searchsorted(x, xi, side="right") - 1, 0, x.size - 2)
    t = (xi - x[index]) / h[index]
    t2 = t * t
    t3 = t2 * t
    return (
        (2.0 * t3 - 3.0 * t2 + 1.0) * y[index]
        + (t3 - 2.0 * t2 + t) * h[index] * slopes[index]
        + (-2.0 * t3 + 3.0 * t2) * y[index + 1]
        + (t3 - t2) * h[index] * slopes[index + 1]
    )


def _hours_since_start(timestamps) -> np.ndarray:
    """The time axis in hours from its first sample, as floats.

    Hours (not nanoseconds) keep the spline's arithmetic in the units of the
    physics, so a six-hourly record is solved on the integers 0, 6, 12, ... and a
    minute of a sub-hourly grid is a fraction rather than a rounding error.
    """
    values = np.asarray(timestamps, dtype="datetime64[s]").astype(np.int64)
    return (values - values[0]) / 3600.0


# -- keeping an invented value out of the negative ----------------------------
#
# A height, a period and a speed cannot be below zero, yet a not-a-knot cubic
# through a hindcast rings: where a calm sits between two heavier seas its invented
# samples can dip under zero (the NOAA hourly grid invented 1 520 of them). A spline
# through the record must never *invent* a negative value - only the measured
# samples may be negative, and those are what *Remove Negatives* is for. So the
# invented values are read through a floor at zero, and instead of being cut off on
# the line the curve reaches it *tangentially*: over a thin band it eases onto zero
# with a zero slope, so a calm stretch touches the axis and comes back up without a
# corner.

#: How wide, as a fraction of a quantity's own magnitude, the easing band onto zero
#: is. Thin on purpose: a value well above zero is left exactly as the spline made
#: it, and only the samples right at the floor are eased.
NON_NEGATIVE_BLEND = 1e-3


def _tangential_floor(values: np.ndarray, width: float) -> np.ndarray:
    """``values`` with their negative part rounded up onto 0, tangentially.

    A value at or above ``width`` comes back unchanged; a negative one is 0; and
    between the two a cubic Hermite shoulder ``width * t**2 * (2 - t)`` (``t =
    value / width``) joins them, which meets the plain value with slope 1 at
    ``width`` and the zero line with slope 0 at 0. So a flattened stretch is not a
    hard clip with a corner: the curve eases down onto 0, touches it and eases back
    up - the "reach zero tangentially" a sea state needs. ``width <= 0`` is a plain
    clamp, and a NaN (a missing measurement) is left as it is.
    """
    values = np.asarray(values, dtype=float)
    floored = np.maximum(values, 0.0)  # below zero -> 0, everything else kept
    if width > 0.0:
        band = (values > 0.0) & (values < width)
        if np.any(band):
            t = values[band] / width
            floored[band] = width * t * t * (2.0 - t)
    return floored


def _non_negative_width(values: Optional[np.ndarray]) -> float:
    """The easing band :func:`_tangential_floor` uses for one quantity.

    A thin fraction (:data:`NON_NEGATIVE_BLEND`) of the quantity's largest measured
    magnitude, so the band is in the units of the physics - metres for Hs, seconds
    for Tp, m/s for the speeds - and small beside every real sea. 0 (a plain clamp)
    for a quantity the file does not carry, or one with no finite sample.
    """
    if values is None:
        return 0.0
    finite = np.asarray(values, dtype=float)
    finite = finite[np.isfinite(finite)]
    if finite.size == 0:
        return 0.0
    return NON_NEGATIVE_BLEND * float(np.max(np.abs(finite)))


def can_resample_hourly(series: Optional[MetoceanSeries]) -> bool:
    """True when :func:`resample_hourly` would put ``series`` on an hourly grid.

    The condition the import tab uses to enable *Resample to 1 h*: a **clean,
    regular** record whose interval is coarser than one hour and a whole number of
    hours. A gapped record is refused (the gap has to be decided about first), a
    record that is already hourly or finer is left alone - decimation is another
    decision - and on a regular record the mode and the average spacing are the same
    interval, so this is also the test the proposal is made on.
    """
    if series is None or series.has_errors or len(series) < 2:
        return False
    interval = series.sampling_interval
    if interval is None or interval <= HOURLY:
        return False
    return interval.total_seconds() % HOURLY.total_seconds() == 0


def resample_hourly(series: MetoceanSeries) -> MetoceanSeries:
    """``series`` on a 1-hour grid, interpolated by not-a-knot cubic spline.

    The record keeps its first and its last timestamp - nothing is extrapolated -
    and the grid in between has one sample per hour, so a six-hourly record grows
    from ``n`` to ``6 (n - 1) + 1`` samples. Every observed sample stays on the grid
    with its own value; only the samples in between are invented, and the returned
    series carries a warning that says so, in the place where every other data
    quality finding is reported.

    Raises :class:`MetoceanFormatError` when the record cannot be put on the grid
    without moving its own samples: fewer than two samples, an interval that is not
    a whole number of hours, or validation errors (a gap, a missing or unparsable
    value - those are decisions for the user, not for the resampler).

    A record that is already hourly or finer is returned **unchanged**, so calling
    this on a good record is always safe (roadmap §4, decision (c)).
    """
    interval = series.sampling_interval
    if len(series) < 2 or interval is None:
        raise MetoceanFormatError(
            f"Resampling needs at least two samples; this record has {len(series)}."
        )
    if series.has_errors:
        raise MetoceanFormatError(
            "The record has validation errors (a gap, a missing or unparsable "
            "value); fix them before resampling it."
        )
    if interval <= HOURLY:
        return series  # already hourly or finer: left alone
    if interval.total_seconds() % HOURLY.total_seconds():
        raise MetoceanFormatError(
            f"The record is {interval_text(interval)} apart, which is not a whole "
            "number of hours: only a record sampled every 2 h, 3 h, 6 h, ... can be "
            "put on an hourly grid without moving its own samples."
        )

    timestamps = series.timestamps
    grid = pd.date_range(timestamps[0], timestamps[-1], freq="h")
    x = _hours_since_start(timestamps)
    xi = _hours_since_start(grid)
    interpolated = {}
    # Only the invented hours can be pushed below zero, so only they are floored;
    # every measured sample is put back exactly as the file has it.
    stride = int(round(interval / HOURLY))
    for name in OPTIONAL_FIELDS:
        values = getattr(series, name)
        if values is None:
            interpolated[name] = None
            continue
        floored = _tangential_floor(
            interp_spline(x, values, xi), _non_negative_width(values)
        )
        floored[::stride] = values  # measured samples stay exactly what they were
        interpolated[name] = floored

    invented = len(grid) - len(series)
    issues = list(series.issues)
    issues.append(
        ValidationIssue(
            "warning",
            f"Resampled from a {interval_text(interval)} record to a 1 h grid by cubic "
            f"spline: {invented} of the {len(grid)} samples are interpolated, not "
            "measured and kept at or above zero, and the source file is unchanged.",
        )
    )
    return MetoceanSeries(
        timestamps=grid,
        hs=interpolated["hs"],
        tp=interpolated["tp"],
        wind_speed=interpolated["wind_speed"],
        current_speed=interpolated["current_speed"],
        issues=issues,
        column_names=dict(series.column_names),
        source_path=series.source_path,
    )


# -- gaps in the record, filled on the record's own grid (roadmap §3) --------
#
# Roadmap section 3: an outage makes a hindcast an *error* today, so a real record
# cannot be analysed at all. Filling puts the missing samples back on the record's
# own grid - one sample per *expected interval*, the step the record itself keeps
# (:func:`expected_interval`) - so the filled record has exactly the interval and
# the span of the measured one, and says in its own issues how much of it was
# invented.
#
# Which method fills a hole is decided by the hole, not by the user:
#
# * a hole of at most SMALL_GAP_HOURS of missing time is interpolated from the
#   samples either side by the same not-a-knot spline the resampler uses;
# * a wider hole is taken from the record's **other years, at the same day of the
#   year and the same hour**: another year's sea state at that season is a sample
#   of the same population, while a cubic across days of missing time is not (the
#   1743 h hole of the NOAA record came out at 14 099 m of Hs, against measured
#   values of -41 .. 131 m);
# * a wide hole that no other year covers is a straight line between its measured
#   ends, which invents nothing beyond the two values it joins.

#: Longest hole, in hours of missing time, read out of the samples either side. A
#: wider hole is taken from the record's other years instead, or bridged by a line
#: when none covers it: a not-a-knot cubic over days of missing time takes its
#: curvature from samples far outside the hole and carries the invented ones out of
#: the record's own range, while a day is as far as a sea state can be read out of
#: its neighbours.
SMALL_GAP_HOURS = 24


@dataclass(frozen=True)
class Gap:
    """A run of missing samples between two observed ones."""

    #: Index of the observed sample that *follows* the gap.
    position: int
    #: Last observed sample before the gap.
    before: pd.Timestamp
    #: First observed sample after the gap.
    after: pd.Timestamp
    #: How many samples the record's own interval would have put in between.
    missing: int

    @property
    def interval(self) -> pd.Timedelta:
        """The record's own interval, counted out by the gap itself."""
        return (self.after - self.before) / (self.missing + 1)

    @property
    def span(self) -> pd.Timedelta:
        """The time between the samples either side: the interval plus the hole."""
        return self.after - self.before

    @property
    def duration(self) -> pd.Timedelta:
        """How much time is missing - the hole the filler has to bridge.

        Not the span between the two observed samples: the interval that closes
        the gap is time the record accounts for, so one sample missing from an
        hourly record is a **1 h** gap, not the 2 h step the table shows between
        its neighbours. :attr:`hours` is the same length in the unit
        :data:`SMALL_GAP_HOURS` is given in.
        """
        return self.span - self.interval

    @property
    def hours(self) -> float:
        """The same missing time in hours, the unit :data:`SMALL_GAP_HOURS` uses."""
        return self.duration.total_seconds() / 3600.0

    @property
    def is_wide(self) -> bool:
        """True when the hole is too wide to be read out of its two neighbours.

        A day of missing time (:data:`SMALL_GAP_HOURS`) is the most a sea state can
        be interpolated over; a wider hole is taken from the record's other years at
        the same day of the year, or bridged by a line when none covers it.
        """
        return self.hours > SMALL_GAP_HOURS


def _expected_step(timestamps: pd.DatetimeIndex) -> int:
    """The record's own interval in seconds: the modal spacing of its samples.

    Raises :class:`MetoceanFormatError` when the axis cannot carry an even grid at
    all - fewer than two samples, a timestamp that did not parse, time that does
    not move forward - and when a step is not a whole number of intervals, because
    filling such a record would have to move its own samples.
    """
    if len(timestamps) < 2:
        raise MetoceanFormatError(
            "Filling a gap needs at least two samples; this record has "
            f"{len(timestamps)}."
        )
    values = timestamps.to_numpy()
    if np.isnat(values).any():
        raise MetoceanFormatError(
            "Some timestamps could not be parsed, so there is no grid to fill."
        )
    diffs = np.diff(values).astype("timedelta64[s]").astype(np.int64)
    unique, counts = np.unique(diffs, return_counts=True)
    step = int(unique[int(np.argmax(counts))])
    if step <= 0:
        raise MetoceanFormatError(
            "The timestamps are not in increasing order, so there is no grid to fill."
        )
    if np.any(diffs % step):
        off = int(np.sum(diffs % step != 0))
        shortest = int(diffs.min())
        raise MetoceanFormatError(
            f"The samples are not evenly spaced: {off} of the {diffs.size} step(s) "
            f"are not a whole number of the record's "
            f"{interval_text(pd.Timedelta(seconds=step))} interval (the shortest is "
            f"{interval_text(pd.Timedelta(seconds=shortest))}), so filling the gaps "
            "would have to move the samples."
        )
    return step


def regular_grid(series: MetoceanSeries) -> pd.DatetimeIndex:
    """``series``'s timestamps with every gap filled: one sample per step.

    The grid runs from the first observed sample to the last one, so nothing is
    added before the record starts or after it ends (roadmap §3, decision (c):
    interpolate, never extrapolate). Raises :class:`MetoceanFormatError` when the
    record's own interval cannot be established.
    """
    step = _expected_step(series.timestamps)
    timestamps = series.timestamps
    span = (timestamps[-1] - timestamps[0]).total_seconds()
    count = int(round(span / step)) + 1
    return pd.date_range(
        timestamps[0], periods=count, freq=pd.Timedelta(seconds=step)
    )


def find_gaps(series: MetoceanSeries) -> list[Gap]:
    """Every run of missing samples in ``series``, in time order.

    A gap is a step longer than the record's own interval (the modal spacing): a
    solid block of missing samples is reported as the one gap it is, counting the
    samples that should have been there. A regular record has no gaps, and a
    record whose time axis cannot carry a grid raises
    :class:`MetoceanFormatError` (see :func:`fill_gaps`).
    """
    step = _expected_step(series.timestamps)
    timestamps = series.timestamps
    diffs = np.diff(timestamps.to_numpy()).astype("timedelta64[s]").astype(np.int64)
    return [
        Gap(
            position=int(index) + 1,
            before=timestamps[index],
            after=timestamps[index + 1],
            missing=int(diffs[index] // step) - 1,
        )
        for index in np.flatnonzero(diffs > step)
    ]


def gap_fill_refusal(series: Optional[MetoceanSeries]) -> str:
    """Why *Fill gaps* cannot act on ``series``, or ``""`` when it can.

    The condition the import tab greys the button out on, said as one sentence so
    the tab can print the reason instead of guessing it: no record loaded, a time
    axis that cannot carry a grid (:func:`find_gaps` says which and why - samples
    that are not a whole number of steps apart have no grid to put a missing one
    back on), or nothing missing at all. Which method fills which hole is decided
    when the button is pressed, not here.
    """
    if series is None:
        return "Load a metocean file before filling its gaps."
    try:
        gaps = find_gaps(series)
    except MetoceanFormatError as exc:
        return str(exc)
    if not gaps:
        return (
            "This record has no gaps to fill: its samples are already one "
            "interval apart."
        )
    return ""


def can_fill_gaps(series: Optional[MetoceanSeries]) -> bool:
    """True when :func:`fill_gaps` has a gap to fill and can fill it.

    The condition the import tab uses to enable *Fill gaps*: at least one step
    longer than the record's interval, on a time axis that can carry a grid. How
    those gaps are filled is decided when the button is pressed.
    :func:`gap_fill_refusal` is the same decision, spelled out.
    """
    return not gap_fill_refusal(series)


def expected_interval(series: Optional[MetoceanSeries]) -> Optional[pd.Timedelta]:
    """The step the record itself keeps: its expected interval.

    The modal spacing of the record's own samples, which is the grid the filler
    puts the missing ones back on and the interval the import tab names when it
    explains a fill ("the record is 1 h apart"). ``None`` when there is no record,
    or when its time axis cannot carry an even grid: samples that are not a whole
    number of steps apart have no expected step to fill on.
    """
    if series is None:
        return None
    try:
        return pd.Timedelta(seconds=_expected_step(series.timestamps))
    except MetoceanFormatError:
        return None


def _season_keys(timestamps: pd.DatetimeIndex) -> np.ndarray:
    """Each timestamp as the slot of the year it stands for, as one integer.

    Two samples share a key when they are the same day of the year at the same
    hour and minute in two different years - the slot the wide-gap filler borrows
    from. One ``int64`` per sample, so a lookup is a ``searchsorted``.
    """
    return (
        np.asarray(timestamps.month, dtype=np.int64) * 1_000_000
        + np.asarray(timestamps.day, dtype=np.int64) * 10_000
        + np.asarray(timestamps.hour, dtype=np.int64) * 100
        + np.asarray(timestamps.minute, dtype=np.int64)
    )


@dataclass(frozen=True)
class _Season:
    """The record folded onto the slots of a year: what the other years hold.

    ``keys`` are the slots at least one measured sample stands for, in ascending
    order; ``means`` the average of the samples behind each of them and ``counts``
    how many there are - "what the record's other years hold at that day and hour".
    """

    keys: np.ndarray
    means: np.ndarray
    counts: np.ndarray

    def lookup(self, keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The mean and the sample count for each of ``keys``; 0 where none."""
        position = np.clip(np.searchsorted(self.keys, keys), 0, self.keys.size - 1)
        found = self.keys[position] == keys
        counts = np.where(found, self.counts[position], 0)
        return np.where(found, self.means[position], 0.0), counts


def _season_of(keys: np.ndarray, values: Optional[np.ndarray] = None) -> _Season:
    """Fold measured samples onto the slots of a year.

    ``values=None`` gives the counts alone (``means`` are then 0), which is what
    decides whether a wide hole can be borrowed from other years at all.
    """
    slots, inverse = np.unique(keys, return_inverse=True)
    counts = np.bincount(inverse, minlength=slots.size)
    if values is None:
        return _Season(slots, np.zeros(slots.size), counts)
    totals = np.bincount(inverse, weights=values, minlength=slots.size)
    return _Season(slots, totals / counts, counts)


def _own_anomaly(season: _Season, key: int, value: float) -> float:
    """How far one measured sample sits from what the *other* years hold at its slot.

    A slot's mean includes the sample itself, which would make a seam look closer to
    the climatology than the hole it joins - half a level in a three-year record. The
    sample is taken back out first, so the seam and the hole are compared like with
    like. A slot no other year holds has no anomaly to speak of: 0.
    """
    means, counts = season.lookup(np.array([key]))
    count = int(counts[0])
    if count <= 1:
        return 0.0
    others = (float(means[0]) * count - value) / (count - 1)
    return value - others


def _borrowed_values(
    season: _Season, keys: np.ndarray, gap: Gap, first: int, measured: np.ndarray
) -> np.ndarray:
    """One wide hole, taken from the record's other years at its own slots.

    Each missing sample is the other years' mean for its own day of the year and
    hour, offset by the difference between the measured samples either side of the
    hole and those same means - a straight line between the two ends' anomaly, so
    the invented stretch joins the measurements at both seams instead of stepping
    to the climatology, and keeps the season's own rise and fall in between.
    """
    means, _ = season.lookup(keys[first : first + gap.missing])
    left = _own_anomaly(season, int(keys[first - 1]), measured[gap.position - 1])
    right = _own_anomaly(
        season, int(keys[first + gap.missing]), measured[gap.position]
    )
    share = np.arange(1, gap.missing + 1) / (gap.missing + 1)
    return means + left + (right - left) * share


def _gap_totals(gaps: list[Gap]) -> tuple[int, pd.Timedelta]:
    """Samples missing across ``gaps``, and the longest hole among them."""
    return sum(gap.missing for gap in gaps), max(gap.duration for gap in gaps)


def _gap_issues(
    small: list[Gap],
    borrowed: list[Gap],
    ramped: list[Gap],
    step: pd.Timedelta,
) -> list[ValidationIssue]:
    """What a fill leaves behind: how many samples were invented, and how."""
    issues: list[ValidationIssue] = []
    if small:
        samples, longest = _gap_totals(small)
        issues.append(
            ValidationIssue(
                "warning",
                f"{len(small)} gap(s) of up to {SMALL_GAP_HOURS} h filled: {samples} "
                f"sample(s) interpolated by cubic spline, the longest gap "
                f"{interval_text(longest)}. The record keeps its "
                f"{interval_text(step)} interval, the added samples are not measured "
                "and the source file is unchanged.",
            )
        )
    if borrowed:
        samples, longest = _gap_totals(borrowed)
        issues.append(
            ValidationIssue(
                "warning",
                f"{len(borrowed)} gap(s) wider than {SMALL_GAP_HOURS} h filled from "
                "the record's other years at the same day of the year and the same "
                f"hour: {samples} sample(s), the longest gap "
                f"{interval_text(longest)}, each the other years' mean for that slot "
                "shifted onto the measured samples either side. They are not "
                "measured either, and the source file is unchanged.",
            )
        )
    if ramped:
        samples, longest = _gap_totals(ramped)
        issues.append(
            ValidationIssue(
                "warning",
                f"{len(ramped)} gap(s) wider than {SMALL_GAP_HOURS} h that no other "
                f"year of the record covers: {samples} sample(s) are a straight "
                f"line between the measured ends (the longest "
                f"{interval_text(longest)}). A spline over that much missing time "
                "invents a trend the record never had.",
            )
        )
    return issues


def _gap_report(
    small: list[Gap],
    borrowed: list[Gap],
    ramped: list[Gap],
    step: pd.Timedelta,
) -> str:
    """The fill as one plain sentence, for the status line."""
    if not (small or borrowed or ramped):
        return ""
    holes = small + borrowed + ramped
    methods = []
    if small:
        methods.append(f"{sum(gap.missing for gap in small)} interpolated by spline")
    if borrowed:
        methods.append(
            f"{sum(gap.missing for gap in borrowed)} taken from the record's other "
            "years (same day and hour)"
        )
    if ramped:
        methods.append(f"{sum(gap.missing for gap in ramped)} bridged by a line")
    return (
        f"Filled {len(holes)} gap(s): {sum(gap.missing for gap in holes)} sample(s) "
        f"on the record's own {interval_text(step)} grid - "
        + ", ".join(methods)
        + "."
    )


def fill_gaps(series: MetoceanSeries) -> tuple[MetoceanSeries, str]:
    """``series`` with every gap filled, on the record's own grid.

    The missing samples are put back one *expected interval* apart
    (:func:`expected_interval`), so the filled record keeps exactly the interval and
    the span of the measured one: nothing is moved, nothing is extrapolated. How a
    hole is filled depends on its width:

    * **up to** :data:`SMALL_GAP_HOURS` of missing time it is interpolated from the
      observed samples by :func:`interp_spline` - the ``interp1(x, y, xi,
      'spline')`` equivalent, which reproduces every measured sample exactly;
    * **wider** it is taken from the record's other years at the same day of the
      year and the same hour: the other years' mean for each missing slot, offset
      by a line between the two measured ends' own anomaly, so the invented stretch
      joins them instead of stepping to the climatology;
    * **wider, with no other year covering it** (a record shorter than a year, or a
      slot no other year holds) it is a straight line between the two measured
      ends, which invents nothing beyond the values it joins.

    The second element is the fill as one plain sentence - the tab's status line,
    the log and the summary can all print it. The same findings reach the series as
    *warnings* in ``issues``, where every other data quality finding is reported, so
    invented samples are never mistaken for measurements (roadmap §3, decision (d)).
    The record comes back with no gap left, however wide the holes were: there is no
    limit left for the user to raise.

    Returns ``series`` itself when it has no gaps. Raises
    :class:`MetoceanFormatError` when the time axis cannot carry a grid - samples
    that are not a whole number of steps apart have no grid to put a missing one
    back on - and when an available quantity has non-finite values, since both
    methods read the measured samples.
    """
    step = _expected_step(series.timestamps)
    gaps = find_gaps(series)
    if not gaps:
        return series, ""

    for name in OPTIONAL_FIELDS:
        values = getattr(series, name)
        if values is None:
            continue
        absent = int(np.sum(~np.isfinite(values)))
        if absent:
            raise MetoceanFormatError(
                f"{absent} sample(s) of '{name}' have no value; the fill needs a "
                "value at every measured sample it reads."
            )

    # The record's own grid, and where its measured samples sit on it: every step is
    # a whole number of intervals (_expected_step checked it), so a running sum of
    # the steps is the grid position of each sample.
    timestamps = regular_grid(series)
    stamps = series.timestamps.to_numpy()
    seconds = np.diff(stamps).astype("timedelta64[s]").astype(np.int64)
    offsets = np.concatenate(([0], np.cumsum(seconds // step)))
    grid_keys = _season_keys(timestamps)
    # Where each hole starts on the grid: right after the sample in front of it.
    holes = [(gap, int(offsets[gap.position - 1]) + 1) for gap in gaps]
    small_holes = [hole for hole in holes if not hole[0].is_wide]
    small = [gap for gap, _ in small_holes]
    # Which wide holes the record's other years can cover at all: a slot no measured
    # sample stands for cannot be borrowed, and a hole is borrowed whole or not at
    # all - half from another year and half from a line would be two seams for
    # nothing.
    seasons = _season_of(grid_keys[offsets])
    borrowed: list[tuple[Gap, int]] = []
    ramped: list[tuple[Gap, int]] = []
    for gap, first in holes:
        if not gap.is_wide:
            continue
        _, counts = seasons.lookup(grid_keys[first : first + gap.missing])
        if np.all(counts > 0):
            borrowed.append((gap, first))
        else:
            ramped.append((gap, first))
    small_slots = np.zeros(0, dtype=np.int64)
    if small_holes:
        small_slots = np.concatenate(
            [np.arange(first, first + gap.missing) for gap, first in small_holes]
        )
    step_hours = step / 3600.0
    x = offsets * step_hours  # the measured samples, in hours from the start
    xi = small_slots * step_hours  # ...and the samples a small hole needs back
    filled: dict[str, Optional[np.ndarray]] = {}
    for name in OPTIONAL_FIELDS:
        measured = getattr(series, name)
        if measured is None:
            filled[name] = None
            continue
        measured = np.asarray(measured, dtype=float)
        merged = np.empty(len(timestamps))
        merged[offsets] = measured
        # The zero-easing band for this quantity, shared by every method below.
        floor_width = _non_negative_width(measured)
        if small_slots.size:
            # The invented samples are floored at zero on a tangential shoulder, so a
            # calm stretch touches 0 and never rings below it (_tangential_floor).
            merged[small_slots] = _tangential_floor(
                interp_spline(x, measured, xi), floor_width
            )
            # A cubic through a near-discontinuity also rings *up*: the samples two
            # steps outside a hole can throw the invented ones hundreds of metres past
            # both of its ends (a 1.1 m and a 0.8 m sample beside a 99.0 m sentinel gave
            # -293 m across a 19 h hole of the NOAA record). Each hole is capped by the
            # higher of its two ends, and a bracket that is itself positive keeps its
            # lower end too - but a bracket touching or crossing zero keeps the
            # tangential floor, so 0 is reached smoothly, not cut off on the line.
            for gap, first in small_holes:
                ends = measured[[gap.position - 1, gap.position]]
                low, high = ends.min(), ends.max()
                hole = merged[first : first + gap.missing]
                if low > 0.0:
                    hole = np.clip(hole, low, high)
                else:
                    hole = np.minimum(hole, high)
                merged[first : first + gap.missing] = hole
        # The record's other years, folded onto the slots of a year: what it holds
        # at each day of the year and hour, this year included at the seams.
        season = _season_of(grid_keys[offsets], measured)
        for gap, first in borrowed:
            # A borrowed sample is the other years' mean for the slot plus a ramp
            # between the two measured ends' own anomalies. Where that mean is small
            # and the ramp runs negative the sum dips below zero, so borrowed values
            # are floored at 0 too - the same tangential shoulder the spline uses.
            merged[first : first + gap.missing] = _tangential_floor(
                _borrowed_values(season, grid_keys, gap, first, measured), floor_width
            )
        for gap, first in ramped:
            # A line between two measured ends cannot fall below both of them, but a
            # negative measured end (bad data kept for *Remove Negatives*) could still
            # put the bridge below zero, so it is floored like the rest.
            left = measured[gap.position - 1]
            right = measured[gap.position]
            share = np.arange(1, gap.missing + 1) / (gap.missing + 1)
            merged[first : first + gap.missing] = _tangential_floor(
                left + (right - left) * share, floor_width
            )
        filled[name] = merged

    # The gap *error* the record came with is replaced by what was actually done.
    # Re-running the validator on the old timestamps gives back exactly those issue
    # texts, so the time-axis findings are swapped for the fill's own - which say how
    # many samples were invented, and by which method.
    stale = {issue.message for issue in _validate_time_axis(series.timestamps)[0]}
    issues = [issue for issue in series.issues if issue.message not in stale]
    interval = pd.Timedelta(seconds=step)
    borrowed_gaps = [gap for gap, _ in borrowed]
    ramped_gaps = [gap for gap, _ in ramped]
    issues.extend(_gap_issues(small, borrowed_gaps, ramped_gaps, interval))
    return (
        MetoceanSeries(
            timestamps=timestamps,
            hs=filled["hs"],
            tp=filled["tp"],
            wind_speed=filled["wind_speed"],
            current_speed=filled["current_speed"],
            issues=issues,
            column_names=dict(series.column_names),
            source_path=series.source_path,
        ),
        _gap_report(small, borrowed_gaps, ramped_gaps, interval),
    )


# -- the rows below zero, dropped in memory -----------------------------------
#
# A negative height, period or speed is not a measurement: the NOAA hindcast
# carries a handful of negative waves, and the hourly grid's spline overshoots a
# storm peak into values below zero. Dropping those rows is a deletion like any
# other one in the preview (in memory only, the file on disk is not touched), so it
# goes through the same gate as *Fill gaps*: ``MetoceanSeries.negative_mask`` says
# which rows, and the refusal below says whether there is anything to drop at all -
# a record with nothing below zero has nothing to clean, so the button waits.


def remove_negatives_refusal(series: Optional[MetoceanSeries]) -> str:
    """Why *Remove Negatives* cannot act on ``series``, or ``""`` when it can.

    The condition the import tab greys the button out on, said as one sentence so
    the tab prints the reason instead of guessing it: no record loaded, or not one
    value below zero in any bound quantity (:meth:`MetoceanSeries.negative_mask` is
    the rule - a quantity the file does not carry and a ``NaN`` cannot flag
    anything). A record whose **every** row is negative is not refused here:
    emptying the record is the press's own answer, since one sample has to remain.
    """
    if series is None:
        return "Load a metocean file before cleaning it."
    if not series.negative_mask().any():
        return (
            "This record holds no value below zero in Hs, Tp, wind speed or "
            "current, so there is nothing to remove."
        )
    return ""


# -- the rows above a value, dropped in memory --------------------------------
#
# A hindcast writes a sentinel where it has no measurement - a 99 m wave, a 999 m/s
# wind - and a study is often about the sea states below a limit. Which rows those
# are depends on the quantity *and* on the value, so the import tab asks for both in
# a dialog; this section holds what the tab and the dialog need besides the mask
# itself (``MetoceanSeries.threshold_mask``): which quantities can be compared at
# all, and what a choice means - no row above the value is nothing to delete, every
# row above it would leave no record at all.

#: The quantities a value can be compared with, in display order, with the words a
#: one-line message gives each of them and its unit. ``FIELD_LABELS`` spells the form
#: label ("Hs - wave height (m)"); a sentence needs the short name and the unit apart
#: from it ("no sample holds Hs at or above 99 m").
VALUE_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("hs", "Hs", "m"),
    ("tp", "Tp", "s"),
    ("wind_speed", "wind speed", "m/s"),
    ("current_speed", "current speed", "m/s"),
)

#: :data:`VALUE_FIELDS` by field name: ``(words, unit)``.
_VALUE_FIELDS = {name: (words, unit) for name, words, unit in VALUE_FIELDS}


def value_field_spec(field_name: str) -> tuple[str, str]:
    """``(words, unit)`` of a quantity a value can be compared with.

    Raises ``ValueError`` for a field without one - the timestamp above all, whose
    column holds a date - exactly as ``analysis.exceedance.field_spec`` does for its
    own table of quantities.
    """
    try:
        return _VALUE_FIELDS[field_name]
    except KeyError:
        offered = ", ".join(_VALUE_FIELDS)
        raise ValueError(
            f"No value can be compared with '{field_name}' (available: {offered})."
        ) from None


def available_value_fields(series: Optional[MetoceanSeries]) -> list[str]:
    """Quantities ``series`` carries that a value can be compared with, in tab order.

    A quantity the file does not carry is left out: there is no column to read a
    value from, so it cannot be compared with one.
    """
    if series is None:
        return []
    return [
        name
        for name, _words, _unit in VALUE_FIELDS
        if getattr(series, name) is not None
    ]


def remove_above_refusal(
    series: Optional[MetoceanSeries],
    field_name: Optional[str] = None,
    threshold: Optional[float] = None,
) -> str:
    """Why *Remove above* cannot act, or ``""`` when it can.

    Two gates in one function, so the tab reads every reason from one place - the
    shape :func:`remove_negatives_refusal` has. Without a choice it is the gate on the
    button: no record loaded, or not one quantity to compare with a value. With
    ``field_name`` and ``threshold`` it is the gate on the choice itself, which is
    what the dialog asks before it accepts: no sample at or above the value is nothing
    to delete, and **every** sample at or above it would leave no record at all, since
    one sample has to remain.
    """
    if series is None:
        return "Load a metocean file before removing its rows."
    if not available_value_fields(series):
        return (
            "This record holds no Hs, Tp, wind speed or current, so no value can be "
            "compared with a threshold."
        )
    if field_name is None or threshold is None:
        return ""
    words, unit = value_field_spec(field_name)
    value = f"{float(threshold):g} {unit}"
    count = int(series.threshold_mask(field_name, threshold).sum())
    if count == 0:
        return (
            f"No sample holds {words} at or above {value}, so there is nothing to "
            "remove."
        )
    if count >= len(series):
        return (
            f"Every sample holds {words} at or above {value} - at least one sample "
            "must remain."
        )
    return ""

