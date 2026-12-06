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
  `year_days` / `sweep_hours` / `sweep_starts` / `downtime_table` / `downtime_frame` / `monthly_frame`
  (12 x `points_per_month` rows under `MONTHLY_HEADERS`),
  `daily` (the `(day, year)` grids, `waiting_steps`, `month_ticks`, `month_points` / `points_of_year` /
  `monthly_points`, `daily_curves` -> P25 - P90) and
  the reference `estimate_markov`, `monthly_exceedance`, `hs_tp_table`, `planned_schedule`.
- **Checks against the thesis** (`tools/`) - printing their reasoning and exiting 0:
  `check_case_study_ch6.py` / `_ch7.py`, `check_downtime_against_record.py`, `merge_noaa_hindcast.py`.
- **GUI** (`gui/app/views/`) - five tabs, all live:
  - **Import**: the CSV layout step, live per-variable dropdowns, a full-length preview (74 310 rows
    in ~0.09 s), in-memory row deletion, and an **Edit** frame beside the mapping: *Fill gaps* /
    *Undo*, *Resample to 1 h* / *Use original record*, *Remove Negatives* - each greys out with its
    reason (`gap_fill_refusal`, `_interpolated_view_reason`). The file verbs are in the **Metocean
    data** menu, each bringing tab 1 forward once it read or wrote something (`recordShown`); the tab
    only keeps a read-only file-name box.
  - **Exceedance**: range table (bounds under one caption, a month per column, a bold `Year` behind a
    rule, an editable step), CSV export, curves (a check box each, Linear / Logarithmic y), the tint.
  - **Hs / Tp**: the joint frequency table (Hs down, Tp across, a three-row header, a bold moving
    *Total* column), its own steps and CSV export, the same tint.
  - **Activities**: one `TaskSequence` edited through a painted Gantt (hour ruler, link arrows
    carrying their `FS` / `SS` / `FF` badge, a **coupled pair in red** - dot, connector, `CO` badge
    and the padlock where the second bar starts - drag to reorder or to link), a table (duration,
    stop costs, planned start / end, predecessors) and a detail panel; the toolbar is two titled
    frames (**Task edit** glyphs, `views/icons.py`, and **Zoom**). The plan's file verbs sit in the
    **Activities** menu (*Open Sequence* - which **brings tab 4 to the front** - and *Save
    Sequence*, greyed out until a task exists), and every task carries a per-task Hs-Tp grid of bands
    one step wide, opened through the same commit path as the panel's *Edit grid...*.
  - **The Gantt's axis zooms** (`roadmap.md` §6, done): the hour ruler is pinned *above* the rows and
    the scale runs from *fit* to **10 h across the chart**; `_view_start` moves under a scroll bar,
    `Shift` + wheel, `reveal()`, `Ctrl` + wheel, the **Zoom** frame and `Ctrl+=` / `Ctrl+-` / `Ctrl+0`.
  - **Downtime (tab 5)**: the linked model over the whole sequence, run from the **Simulation**
    menu - **Simulation Settings...** holds the simulated years, the timestep, *Linked*, the
    **simulations a day (1 - 24)** and the **points a month (1 - 20)** of the analysis, and **Run
    Simulation** sweeps every day of the year at those evenly spaced hours, one cached run per
    `(month, day, hour)`, so the calendar and the hour combo
    offer only what was computed. The tab carries a curve picker (**one per operation**, so a parallel
    group is one curve), the table with its 95 % DKW band and bold P50 / P80 / P90 rows, the summary,
    named refusals, a coupled pair logged as one joint chain, censored years counted,
    *Export table as...* and *Show graph* (`DowntimeChartDialog`, which writes back).
    **A run outlives its inputs**: an amber strip above the table names what moved since it was
    computed (settings, record, plan - `analysis/staleness.py`) and carries its own *Run Simulation*.
  - **Monthly Analysis (below tab 5's table)**: *Scope* (whole project first, then one operation) and
    *Percentile* (P25 - P90, P50 default) pick a `(12, points)` grid of one day per equal part of a
    month - downtime from the sweep, window waiting and workability (in percent) from the hindcast -
    with `12 x points_per_month` rows (`monthly_frame` -> `monthly_<scope>.csv`), and *Show graph*
    opens `DailyChartDialog` on the same points (six P25 - P90 curves). Both are lookups into the run
    in memory; the points a month ride along in the `.mopr` block and never mark a run stale.
- **Heat map palettes** (`views/heat.py`, `views/heatmap_colors_dialog.py`) - **Settings > Heatmap...**
  offers 7 **sequential** (Ocean keeps `#1f77b4`) and 6 **diverging** scales, listed as the gradient each
  draws; *OK* recolours both tables and legends (backgrounds only), *Cancel* changes nothing; session state.
- **One project file** (`models/project.py`, *File* menu in `main_window.py`) - `Project` writes and
  reads one `.mopr`: plain JSON with `PROJECT_VERSION = 1`, the app's name / version / timestamp, the
  metocean **canonical frame** as CSV text (plus column map and `data_notes`), the sequence's
  `to_dict()` and the downtime run (its controls and the ECDF rows of every curve, or `null`).
  `MainWindow.project()` gathers the three tabs and `set_project()` restores in dependency order
  (record -> plan -> downtime -> `set_run`, tab 1 on top); a refusal names the reason and changes nothing.
- **Application identity** (`resources.py`, `res/`, `tools/build_icons.py`) - one master PNG expanded
  into the PNG ladder, `.ico`, `.icns`, iconset and Linux `.desktop` by `install_app_icon()`;
  `ensure_windowed_platform()` so a leftover `QT_QPA_PLATFORM=offscreen` cannot hide the window.
- **Help menu** (`views/about_dialog.py`, `views/licence_dialog.py`) - `&Help` closes the bar: *About*
  (name, `__version__`, icon, six purpose paragraphs), *Licence* (the shipped `LICENSE`, read from
  disk), *GitHub repository* / *Check for updates* via `_open_url`, the status bar naming the address.
- **Menu-bar glyphs** (`views/icons.py`) - sixteen hand-painted drawings, one per leaf item and none on
  the titles (`MENU_ICONS`), repainted on a palette change, the disabled ones painted at 3:1 contrast.
- **Remembered state** (`app/preferences.py`) - one per-user `preferences.json` (roaming profile /
  `Library/Application Support` / `$XDG_CONFIG_HOME`, `MARINE_CONFIG_DIR` overriding it) holding the
  window's geometry + maximised flag, the heat map palette and one folder per family of file dialogs;
  `MainWindow` writes it on close and whenever a choice is made, every read/write failure meaning
  "defaults" rather than an error.
- **Packaged release, published** (`packaging/`, `releases/`, `.github/workflows/release.yml`) - one
  *onedir* bundle per platform (`marine_operability.spec`, `make_release.py`: CMake + Ninja fallback ->
  PyInstaller -> the bundle's own `--selftest` as a gate -> zip / tar.gz -> `SHA256SUMS.txt`), the two
  build scripts and a Linux `install.sh`; CI builds `windows-latest` / `ubuntu-22.04` / `macos-15-intel`
  (Intel-only) and publishes **v0.1.0** idempotently; `--version` / `--selftest` need no Qt.
- **Tests** (`tests/`) - **479 passed, 0 skipped** (~10 s): the models and their refusals, both analyses,
  the linked model (equation 6.1 by hand, figures 6.6 / 6.10, **§6.4.3's coupled pair** and **§6.4.4
  type 1's group** counted by hand, determinism), the daily grids and the points a month, the project
  document, the
  remembered state (paths on three platforms, defaults on any error, geometry / palette / folder round
  trip), the bridge against the real DLL, the gap filler, the tables / exports, the charts, every tab,
  the menu glyphs.
- **Real data** (`testfiles/`): the 1979-2013 P9 3-hourly record (102 144 samples), the reference
  `Monthly_*` / `Roses_*` / `Scatter_*.xlsx`, and the NOAA hindcast (183 444 rows, 148 gaps).

## What's Left to Build

- **Module E - parallel operations, type 2** (thesis 6.4.4, `roadmap.md` §2): type 1 is done (above);
  what is left is figure 6.11's case - operations with different durations that run together while
  the weather allows it, re-decided every timestep as a `2^k`-state chain, with §6.4.3's joint chain
  as the starting point. Finish-to-finish is still refused by name.
- **Higher-order chains**: the chains are order 1 while the thesis' order test kept 6 / 8 (see
  *Known Issues*); part E of `tools/check_case_study_ch6.py` prices it on A at P50 / P90 / P95.
- **Polish and reach**: a read-only timestep spin, best / median / worst of a sweep in one table (a
  view, not a model change); an image or Excel export, a signed / notarised macOS build, a 1024 px icon.

## Current Status

- **The Simulation menu owns the run**: *Simulation Settings...* edits the years, step, linked mode,
  runs a day and points a month with help on every field; *Run Simulation* sweeps them (enabled only
  with a record and a plan) and brings tab 5 forward. The tab carries none of those controls, and the
  old runs-a-day dialog (`views/sweep_dialog.py`) is gone.
- **The linked model is the only core** and the five tabs all work: import, exceedance, Hs / Tp,
  activities, downtime. The old `run_simulation` core and the Results tab were deleted.
- `python -m pytest tests -q` -> **479 passed, 0 skipped** (~10 s; the interpreter sometimes exits
  0xC0000005 on Qt/core teardown, which a pristine HEAD worktree reproduces);
  `./core/build/markov_selftest.exe` -> **all checks passed** (exit 0).
- **v0.1.0 is published** on GitHub with all three archives and `SHA256SUMS.txt` (`windows-x64`
  74.1 MB, `linux-x64` 109.2 MB, `macos-x64` 61.5 MB); each hash was re-computed from the download and
  the CI Linux tarball runs `--selftest` in WSL. The macOS `.app` has never been launched, only built.
- **A session is one `.mopr`**: *File > Save project* writes the record, the plan and the downtime
  run together, and *Open project* restores all five tabs without simulating anything.
- **Both case studies are checked by tools**: `check_case_study_ch7.py` reproduces tables 7.1 / 7.3
  (185 / 157 / 128 / 118 h) and `check_case_study_ch6.py` 6.4.1 / 6.4.2 to 0.2 points (and 6.10).
- **`roadmap.md` holds only what is open** (§2) - a finished feature leaves the file and keeps
  its number retired - and `README.md` documents the layout, the build, the CSV format, the project
  file, the downtime tab, the core ABI and the tests.

## Known Issues / Notes

- **The NOAA hindcast carries NDBC's 99.0 sentinels as measurements**: 2 250 samples hold Hs = Tp =
  99.0 on `Noaa41010h1990-2011.csv`; `merge_noaa_hindcast.py` keeps them on purpose, so percentiles
  above P99 read 99.0.
- **The hourly export's spline invents negative waves**: `Noaa41010h1990-2011_rd.csv` has **1 520
  rows below zero** where a not-a-knot cubic overshoots a sharp peak - *Remove Negatives* drops them
  in one press, but the 353 gaps they leave need *Fill gaps*, which is the same spline.
- **The chains are first order, and the thesis's were not**: its order test (appendix C.3.1) kept
  order 6 on section 6.4's four NOAA limits, so a curve here is lower than the thesis's wherever the
  window is a rare one (A: 78 / 324 / 352 h at P50 / P90 / P95). Teaching `estimate_markov` and
  `model.cpp` a higher order is the open item behind that number.
- **The last row of the downtime table is the largest simulated year, not a bound**: the grid stops on
  the first value *above* the largest sample (F = 100 %), so it grows with the number of years (241 h
  at 1000, 457 h at 10 000); a **censored** year is left out (NaN), so a record that never lets an
  operation work produces no table at all - the tab says so instead of printing an empty one.
- **A run's timestep must be the record's interval** - the estimator counts transitions between the
  file's samples, so `linked_inputs` raises `LinkedModelError` when the requested step differs (a
  6-hourly hindcast models a 4 h operation as 6 h: chapter 7's 185 h become 234 h, +26 %), and
  *Resample to 1 h* is the way to an hourly grid - at interpolated samples' price.
- **Documentation drift** in `README.md`: its MEDS-mnemonic paragraph still names the removed
  `testfiles/c45159.csv`, and there is no *Licence* section (the application shows it under *Help*).
