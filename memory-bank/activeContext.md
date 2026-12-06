# Active Context

## Current Work Focus

**The monthly table became a *Monthly Analysis* with a resolution of its own.** New
`points_per_month` setting (1 - 20, default 3) in `SimulationSettings` + the settings dialog, a
"Monthly Analysis" group on the downtime tab (Scope / Percentile / export / graph), and
`12 x points_per_month` rows of Downtime (h) / Window Waiting (h) / Workability (%) per point.
**479 tests green** (`python -m pytest tests -q`, ~10 s; the process sometimes exits non-zero *after*
the summary line - pre-existing Qt/core teardown).

## Last Session - the monthly analysis

- `analysis/linked.py`: `MIN/MAX/DEFAULT_POINTS_PER_MONTH`, `MONTHLY_HEADERS = ("Month", "Downtime (h)",
  "Window Waiting (h)", "Workability (%)")`, `SimulationSettings.points_per_month` (defaulted, so old
  equality tests stay green), `monthly_frame(downtime, waiting, workability, points)` -> `12n` rows,
  `date_label` month column ("3 April"), two decimals, `NaN` -> empty cell.
- `analysis/daily.py`: `month_points(n)` (twelve tuples; `1 + part * length // n`), `points_of_year(n)`,
  shared `_percentile_rows`, `monthly_points(grid, level, n)` -> `(12, n)`, `daily_curves(...,
  points_per_month=None)` with `DailyCurves.points_per_month` / `.points` / `.drawn(level)`.
- `views/downtime_view.py`: `QGroupBox("Monthly Analysis")`, `op_combo` (`PROJECT_LABEL` at index 0),
  `percentile_combo` (`daily.DAILY_PERCENTILES`, P50 = `MONTHLY_LEVEL`), public `monthly_values(scope=0,
  level=50.0)` feeding `_fill_monthly` and `_export_monthly`, `points_per_month()` (clamped),
  `monthly_level()`, `_layout_monthly` / `_clear_monthly` (rows exist with no run), `set_settings`
  re-reads the table, `run_state` / `set_run` carry the resolution (`.get` + clamp).
- `analysis/staleness.py`: `_setting_changes` ignores `points_per_month` - the sweep computes every day.
- `views/daily_chart.py`: draws `curves.drawn(level)` and says "N point(s) a year - n a month".
- Tests (475 -> 479): `test_daily.py` (points a month, `monthly_points`, restricted `daily_curves`),
  `test_linked.py` (frame rows/labels/percent/blank), `test_project.py` (round trip), `test_gui_smoke.py`
  (empty table names its points, scope/percentile wiring via a spy, export of P50 and P90, graph on the
  same points, points-change-without-a-banner).
- Docs: `README.md`, `about_dialog.py`, `memory-bank/*`.

## Active Decisions

- **1 point = 1 row, and the point is the first day of each equal part of the month** (the
  `sweep_hours` rule) - three a month are the 1st / 11th / 21st, and February's 1st / 10th / 19th.
- **Every cell is the percentile across that day's years**, never a monthly mean; the graph plots the
  identical days, so table and picture can never disagree.
- **The resolution never marks a run stale**: `staleness` skips it and `set_settings` re-reads the
  table, because the sweep already computed every day.
- **Workability is a percent (0 - 100)** in the monthly analysis, as the header says - a deliberate
  change from the old 0 - 1 share; `daily.WAITING_METRIC` stays "Window waiting (h)".
- **Default scope is now *Full project*** (index 0) and the export is `monthly_project.csv`.
- *(kept)* A plain JSON preferences file, never a machine-wide location, failures silent.

## Blockers / Known Limits

- **A restored run carries no monthly numbers**: they need the simulated years, so the table stays empty
  (at the file's own resolution) until *Run Simulation*.
- **A one-year hindcast makes its percentiles coincide**: P50 = P90 for window waiting and workability,
  which the tests assert rather than work around.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; no arm64 macOS build; Linux
  needs a shared libpython - unchanged.
