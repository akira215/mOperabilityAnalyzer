# Progress

## What Works

- **C++ core** (`core/`) - the **linked model of sections 6.3 / 6.4.3** behind a plain C ABI:
  `markov_prepare` estimates the monthly chains, equation 6.1's cross-transitions, every pair's
  influence-period distribution and every coupled pair's joint chain; `markov_run` simulates one year
  per sample from any start date; `markov_ecdf_table` builds the table with its DKW band (~50 M linked
  timesteps/s); `markov_selftest` exits non-zero on a failed check.
- **Module D - coupled pairs** (core `estimate_coupled_pairs` / `walk_pair` / `markov_coupled`,
  bridge, analysis `chain_operations` / `unsupported_couplings`): one joint chain over
  `[0 0] [0 1] [1 0] [1 1]` (state `2 * first + second`, table 6.1) per month and walked jointly - it
  advances only in `[1 1]`, a stop rolls both back, and the wait is charged to the **first**
  operation; refusals `-5` (`[1 1]` never occurs) / `-6` (three in a chain, a continuous member).
  On the NOAA record figure 6.10 falls out exactly (A 0 h in 100 % of the years).
- **Module E - parallel groups of type 1** (§6.4.4; `sequence.parallel_groups`,
  `operability.combine_limits`, `linked.chain_operations`): the tasks a `START_TO_START` link joins
  are **one operation** - lowest wind and current, workable only where every member is, one common
  duration and mode - so the Downtime tab lists one curve named `A + B` and the log says why. Same
  estimator, no core change; type 2 (figure 6.11) is still open.
- **Metocean model + preparation** (`models/metocean.py`) - CSV layout and column binding, alias
  detection, validation (only `timestamp` is required), `interp_spline` (not-a-knot cubic, numpy),
  `resample_hourly`, and the gap filler (`gap_fill_refusal`: <= 24 h splined, wider from other years).
- **Activity model** (`models/activity.py`, `models/sequence.py`) - `HsTpTable` (validated grid,
  `band_indices` lookup), `Activity` (name, uid, mode, duration, stop costs, limits, uid-keyed
  `links`) and `TaskSequence` (four relation kinds, cycle refusal, JSON at `SEQUENCE_VERSION = 1`).
- **Analysis** (`analysis/`) - `workable_mask`, `combine_limits`, `linked` (`linked_inputs`,
  `chain_operations` / `operation_names`, `unsupported_links` / `unsupported_couplings`, `start_step`,
  `year_days` / `sweep_hours` / `sweep_starts` / `downtime_table` / `downtime_frame` / `monthly_frame`),
  `daily` (the `(day, year)` grids, `waiting_steps`, `month_ticks`, `daily_curves` -> P25 - P90) and
  the reference `estimate_markov`, `monthly_exceedance`, `hs_tp_table`, `planned_schedule`.
- **Checks against the thesis** (`tools/`) - printing their reasoning and exiting 0:
  `check_case_study_ch6.py` / `_ch7.py`, `check_downtime_against_record.py`, `merge_noaa_hindcast.py`.
- **GUI** (`gui/app/views/`) - five tabs, all live:
  - **Import**: the CSV layout step, live per-variable dropdowns, a full-length preview (74 310 rows
    in ~0.09 s) with headers that fill the pane, in-memory row deletion, *Save table as...*, and an
    **Edit** frame beside the mapping (buttons stacked): *Fill gaps* / *Undo*, *Resample to 1 h* /
    *Use original record*, *Remove Negatives* - each greys out with its reason (`gap_fill_refusal`,
    `_interpolated_view_reason`).
  - **Exceedance**: range table (bounds under one caption, a month per column, a bold `Year` behind a
    rule, an editable step), its CSV export, its curves (a check box each, Linear / Logarithmic y) and
    the *Colour scale* tint.
  - **Hs / Tp**: the joint frequency table (Hs down, Tp across, a three-row header, a bold moving
    *Total* column), its own steps and CSV export, the same tint.
  - **Activities**: one `TaskSequence` edited through a painted Gantt (hour ruler, link arrows
    carrying their `FS` / `SS` / `FF` badge, a **coupled pair in red** - dot, connector, `CO` badge
    and the padlock where the second bar starts - drag to reorder or to link), a table (duration,
    stop costs, planned start / end, predecessors) and a detail panel. The toolbar is two titled
    frames: **Task edit** (add / duplicate / remove / move up / move down as small painted glyphs,
    `views/icons.py`, their words in the tooltip and the accessible name) and **Zoom**, plus JSON
    open + save and a per-task Hs-Tp grid of bands one step wide, opened through the same commit
    path as the panel's *Edit grid...*.
  - **The Gantt's axis zooms** (`roadmap.md` §6, done): the hour ruler is pinned *above* the rows and
    the scale runs from *fit* to **10 h across the chart**; `_view_start` moves under a scroll bar,
    `Shift` + wheel, `reveal()`, `Ctrl` + wheel, the **Zoom** frame and `Ctrl+=` / `Ctrl+-` / `Ctrl+0`.
  - **Downtime (tab 5)**: the linked model over the whole sequence - **Run asks how many
  simulations a day (1 - 24) and sweeps every day of the year at those evenly spaced hours**,
  one cached run per `(month, day, hour)`, so the calendar and the hour combo offer only what was
  computed and re-reading one is a lookup. It carries simulated years, the timestep, a curve picker
  (**one per operation**, so a parallel group is one curve), the *Linked* switch (off = independent
  baseline), the table with its 95 % DKW band and bold P50 / P80 / P90 rows, the summary, the
  monthly diagnostics, named refusals, a coupled pair logged as one joint chain, censored years
  counted, *Export table as...* and *Show graph* (`DowntimeChartDialog`, which writes a curve change
  or a computed start back through the tab). The **monthly diagnostics frame has its own pair**:
  *Export table as...* (`monthly_frame`, twelve rows) and *Show graph* -> `DailyChartDialog`, six
  curves P25 - P90 of every day, its own *Metric* (downtime / waiting / workability) and *Scope*
  (project / operation), both a lookup - nothing is simulated again.
- **One project file** (`models/project.py`, *File* menu in `main_window.py`) - `Project` writes and
  reads one `.mopr`: plain JSON with `PROJECT_VERSION = 1` and the app's name / version / a timestamp,
  the metocean **canonical frame** as CSV text (plus column map and the import's `data_notes`), the
  sequence's `to_dict()` and the downtime run - its controls and the ECDF rows and percentiles of
  every curve, or `null` for a block the session does not have. `MainWindow.project()` gathers the
  three tabs and `set_project()` puts them back in dependency order (record -> plan -> downtime ->
  `set_run`, tab 1 on top); the run is rebuilt from the stored numbers, so no sweep is repeated.
  *New* / *Open* / *Save* / *Save As* (`Ctrl+N` / `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S`) remember
  `project_path` in the title, and a refusal names the reason and leaves the session untouched.
- **Application identity** (`resources.py`, `res/`, `tools/build_icons.py`) - one master PNG expanded
  into the PNG ladder, `.ico`, `.icns`, iconset and Linux `.desktop` by `install_app_icon()`, and
  `ensure_windowed_platform()` so a leftover `QT_QPA_PLATFORM=offscreen` cannot hide the window.
- **Packaged release, published** (`packaging/`, `releases/`, `.github/workflows/release.yml`) -
  a self-contained *onedir* bundle per platform: `marine_operability.spec` (core as a binary,
  `res/` as data, icon, Windows version resource, macOS `.app`), `make_release.py` (CMake +
  Ninja fallback -> PyInstaller -> the bundle's own `--selftest` as a gate -> staging ->
  zip / tar.gz -> merged `SHA256SUMS.txt`), `build_windows.ps1` / `build_unix.sh`, a Linux
  `install.sh` (launcher, hicolor icons, desktop entry). The workflow builds
  `windows-latest` / `ubuntu-22.04` / `macos-15-intel` (Intel-only: the arm64 images refuse
  this repository; macOS is optional so it cannot block the release) and publishes
  **v0.1.0** idempotently, with the checksums computed from the uploaded archives.
  `--version` / `--selftest` answer without Qt, a display or a data file, so an artifact can
  be checked anywhere.
- **Tests** (`tests/`) - **395 passed, 0 skipped** (~5 s): the models and their refusals, both
  analyses, the linked model (equation 6.1 by hand, figures 6.6 / 6.10, **§6.4.3's coupled pair** and
  **§6.4.4 type 1's group** counted by hand, the timestep guard, the sweep helpers, the DKW band,
  determinism, the runtime budget), the daily grids, the project document, the bridge against the real
  DLL, the spline and the gap filler, the tables / exports, the charts, and every GUI tab end to end.
- **Real data** - `testfiles/`: the 1979-2013 P9 3-hourly record (102 144 samples), the reference
  `Monthly_*` / `Roses_*` / `Scatter_*.xlsx`, and the NOAA hindcast (183 444 rows, 148 gaps).

## What's Left to Build

- **Module E - parallel operations, type 2** (thesis 6.4.4, `roadmap.md` §2): type 1 is done (above);
  what is left is figure 6.11's case - operations with different durations that run together while
  the weather allows it, re-decided every timestep as a `2^k`-state chain, with §6.4.3's joint chain
  as the starting point. Finish-to-finish is still refused by name.
- **Higher-order chains**: the chains are order 1 while the thesis' order test kept 6 / 8 (see
  *Known Issues*); part E of `tools/check_case_study_ch6.py` prices it on A at P50 / P90 / P95.
- **Polish and reach**: a read-only timestep spin, best / median / worst of a sweep in one table
  (a view, not a model change); an image or Excel export, more input formats, a signed / notarised
  macOS build, and a 1024 px master icon.

## Current Status

- **The linked model is the only core** and the five tabs all work: import, exceedance, Hs / Tp,
  activities, downtime. The old `run_simulation` core and the Results tab were deleted.
- `python -m pytest tests -q` -> **395 passed, 0 skipped** (~5 s);
  `./core/build/markov_selftest.exe` -> **all checks passed** (exit 0).
- **v0.1.0 is published** on GitHub with all three archives and `SHA256SUMS.txt`
  (`windows-x64` 74.1 MB, `linux-x64` 109.2 MB, `macos-x64` 61.5 MB). Each hash was
  re-computed from the downloaded asset and matches; the CI Linux tarball, unpacked in
  WSL, runs `--selftest` with `rc=0` (0.1.0, frozen, 10/10 icons, core + model found).
  The macOS `.app` has never been launched, only built.
- **A session is one `.mopr`**: *File > Save project* writes the record, the plan and the downtime
  run together, and *Open project* restores all five tabs without simulating anything.
- **Both case studies are checked by tools**: `check_case_study_ch7.py` reproduces tables 7.1 / 7.3
  (185 / 157 / 128 / 118 h) and couples `4a` to `3b`; `check_case_study_ch6.py` reproduces 6.4.1 /
  6.4.2 to 0.2 points, prices order 1 and models figure 6.10.
- **`roadmap.md` holds only what is open** (§2) - a finished feature leaves the file and keeps
  its number retired - and `README.md` documents the layout, the build, the CSV format, the project
  file, the downtime tab, the core ABI and the tests.

## Known Issues / Notes

- **The NOAA hindcast carries NDBC's 99.0 sentinels as measurements**: 2 250 samples hold Hs = Tp =
  99.0 on `Noaa41010h1990-2011.csv`; `merge_noaa_hindcast.py` keeps them on purpose ("blanking them
  would be an interpretation rather than a merge"), so percentiles above P99 read 99.0.
- **The hourly export's spline invents negative waves**: `Noaa41010h1990-2011_rd.csv` has **1 520
  rows below zero** (Hs to -4.9 m around the 1994 storms) where a not-a-knot cubic overshoots a
  sharp peak - *Remove Negatives* drops them in one press, but the 353 gaps they leave need *Fill
  gaps*, which is the same spline.
- **The chains are first order, and the thesis's were not**: its order test (appendix C.3.1) kept
  order 6 on the first four NOAA limits - the four of section 6.4 - so a curve read off this
  application is lower than the thesis's wherever the window is a rare one (A: 78 / 324 / 352 h at
  P50 / P90 / P95). Teaching `estimate_markov` and `model.cpp` a higher order is the open item
  behind that number.
- **The last row of the downtime table is the largest simulated year, not a bound**: the grid stops on
  the first value *above* the largest sample (F = 100 %), so it grows with the number of years (241 h
  at 1000, 457 h at 10 000); a **censored** year is left out (NaN), so a record that never lets an
  operation work produces no table at all - the tab says so instead of printing an empty one.
- **A run's timestep must be the record's interval** - the estimator counts transitions between the
  file's samples, so `linked_inputs` raises `LinkedModelError` when the requested step differs (a
  6-hourly hindcast models a 4 h operation as 6 h: chapter 7's 185 h become 234 h, +26 %), and
  *Resample to 1 h* is the way to an hourly grid - at interpolated samples' price.
- **Documentation drift** in `README.md`: its MEDS-mnemonic paragraph still names the removed
  `testfiles/c45159.csv` (a stale example), and there is no *Licence* section although it is GPL-3.0.
