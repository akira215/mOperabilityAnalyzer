# Active Context

## Current Work Focus

**Tabs 2 and 3 have a period: *Begin* / *End*, two calendar fields that never show a year**
(`PeriodFields` in `views/month_day_calendar.py`, one pair per tab). Each table analyses
only the samples whose own month/day falls between them, of **every** year
(`analysis/exceedance.py`: `period_mask`, `day_key`, `checked_period`; `begin` / `end` on
`MonthlyExceedance` *and* `HsTpJointTable`). **549 tests green**
(`python -m pytest tests -q`, ~13 s).

**Windows task-bar icon fixed (source run, install, portable).** The task bar drew Explorer's
*default* icon on the installed build (`SetCurrentProcessExplicitAppUserModelID` set an id no
shortcut carried) and Python's icon on a source run (no id set, so `python.exe` owned it). Fix:
the Inno `[Icons]` stamp `APP_USER_MODEL_ID` on both launching shortcuts and `[Registry]` writes
an `HKCU` marker. `_set_windows_app_user_model_id` sets the id for a source run (`not
sys.frozen` -> window icon = ours) and an installed build (marker -> shortcut icon), and skips
only a portable frozen `.zip` (its `.exe` embeds `app.ico`). `make_release.py` passes the id as
`/DAppUserModelId`.

## Last Session - the yearless period, on the exceedance and the Hs-Tp tab

- `views/month_day_calendar.py`: `MonthDayField` (a button reading `1 Jan` behind a painted
  down arrow) opens `MonthDayPopup` (`Qt.Popup`; `QCalendarWidget` with
  `setNavigationBarVisible(False)`, a bold month label and `Prev` / `Next` that wrap; page
  pinned to `PERIOD_YEAR = 2000`, a leap year). `PeriodFields` pairs two fields behind their
  labels and owns the clamp, so both tabs share one rule.
- Default `1 January` -> `31 December`; *Begin* means 00:00:00 of its day, *End* 23:59:59; a
  *Begin* pushed past *End* becomes that end (exactly one day) - `PeriodFields._on_day_changed`.
- Summary line, export status message and the graph title name a partial period; the CSV
  itself stays numbers only, so the **file name carries the period**:
  `hs_exceedance_1Jan-31Dec.csv`, `hs_tp_table_1Jan-15Jan.csv` (`period_slug`).
- Fixed in passing: a `NaT` timestamp used to crash tab 2 (`np.bincount` on float months,
  pandas 3) - the mask drops it and the month is cast to int after masking.
- `README.md` documents both tabs; tests: `test_exceedance.py` (+8), `test_hstp.py` (+7),
  `test_gui_smoke.py` (+5 tab 3, +6 tab 2).

## Active Decisions

- *Begin* / *End* are **view state**: not in the `.mopr`, kept across a re-bind or a row
  deletion like the range step, and **one period per tab** (no cross-tab coupling).
- A period is a month/day pair, never a date: `day_key = month * 100 + day` orders it,
  `29 February` is a valid day, and a non-leap record simply has none.
- *(kept)* Column statistics read the series, not the table; one gate per view (`has_run`,
  `has_monthly`, `has_daily`); a damaged `.mopr` block costs only its view; no
  `PROJECT_VERSION` bump for display-only data.

## Release Recipe (repeatable)

1. Bump `gui/app/__init__.py`; write `releases/v<version>/RELEASE_NOTES.md` (+ `README.md`).
2. Commit, `git tag -a v<version> -m "Release version <version>"`, push `main` + the tag.
3. Watch the run to `completed / success`; `macos-x64` may fail - it is `optional`. Copy the
   published `SHA256SUMS.txt` into `releases/v<version>/`.
4. **Compile and install the installer here before tagging** (`INNO_SETUP_ISCC`).

## Next Steps

- Nothing open on 0.3.0; the backlog lives in `progress.md` - Module E type 2, higher-order
  chains, polish.

## Blockers / Known Limits

- **No Apple-silicon build**: macOS is built on `macos-15-intel` only (`optional`).
- **The numbers describe the record on screen**: deletions, gap fills and the 1 h grid move
  them; another percentile of the monthly table needs a run; `Timestamp` has no statistics.
- **The chains are first order** (the thesis kept order 6 / 8); Module E type 2 is open.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; Linux needs a shared
  libpython - unchanged.

