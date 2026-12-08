# Progress

## What Works

- **C++ core** (`core/`) - the **linked model of sections 6.3 / 6.4.3** behind a plain C ABI:
  `markov_prepare` (monthly chains, equation 6.1's cross-transitions, every pair's influence-period
  distribution, every coupled pair's joint chain), `markov_run` (one year per sample from any start),
  `markov_ecdf_table` (with its DKW band, ~50 M linked timesteps/s), `markov_selftest` (non-zero exit).
- **Module D - coupled pairs** (`estimate_coupled_pairs` / `walk_pair` / `markov_coupled`, bridge,
  `chain_operations` / `unsupported_couplings`): one joint chain over `[0 0] [0 1] [1 0] [1 1]` per
  month, advancing only in `[1 1]`, the wait charged to the **first** operation; refusals `-5` / `-6`.
  Figure 6.10 falls out exactly (A 0 h in 100 % of the years).
- **Module E - parallel groups of type 1** (§6.4.4; `sequence.parallel_groups`, `combine_limits`,
  `chain_operations`): a `START_TO_START` group is **one operation** (lowest limits, one duration and
  mode), so tab 5 lists one curve `A + B`; no core change. Type 2 (figure 6.11) is still open.
- **Metocean model + preparation** (`models/metocean.py`) - CSV layout and column binding, alias
  detection, validation, `interp_spline` (not-a-knot cubic), `resample_hourly` and the gap filler
  (`gap_fill_refusal`: <= 24 h splined, wider from other years); invented values are floored at 0
  tangentially (`_tangential_floor`), so no fill or spline invents a negative Hs / Tp / wind / current.
- **Activity model** (`models/activity.py`, `models/sequence.py`) - `HsTpTable` (validated grid,
  `band_indices`), `Activity` (uid, mode, duration, stop costs, limits, uid-keyed `links`) and
  `TaskSequence` (four relations, cycle refusal, `SEQUENCE_VERSION = 1`).
- **Analysis** (`analysis/`) - `workable_mask`, `combine_limits`, `linked` (`linked_inputs`,
  `chain_operations`, `unsupported_*`, `sweep_*`, `downtime_table` / `downtime_frame` /
  `monthly_frame`), `daily` (the `(day, year)` grids, `month_points`, `daily_curves` -> P25 - P90),
  `staleness`, and the reference `estimate_markov`, `monthly_exceedance`, `hs_tp_table`.
- **Checks against the thesis** (`tools/`) - printing their reasoning and exiting 0:
  `check_case_study_ch6.py` / `_ch7.py`, `check_downtime_against_record.py`, `merge_noaa_hindcast.py`.
- **GUI** (`gui/app/views/`) - five tabs, all live:
  - **Import**: the CSV layout step, live per-variable dropdowns, a full-length preview, row deletion,
    **column statistics beside the preview** (a click on a cell or heading prints the column's name +
    unit, max, min, average and population std; `NaN` ignored; `Timestamp` shows no numbers), and an
    **Edit** frame beside the mapping (*Fill gaps* / *Undo*, *Resample to 1 h* / *Use original
    record*, *Remove Negatives*, *Remove above* - a dialog asks which quantity and which value, then
    drops every row at or above it) whose buttons grey out with their reason (`gap_fill_refusal`,
    `remove_negatives_refusal`, `remove_above_refusal`); its
    file verbs live in the **Metocean data** menu (`recordShown` brings tab 1 forward).
  - **Exceedance**: range table (bounds under one caption, a month per column, a bold `Year` behind a
    rule, an editable step), CSV export, curves (a check box each, Linear / Logarithmic y), the tint.
  - **Hs / Tp**: the joint table (Hs down, Tp across, a three-row header, a bold moving *Total*
    column), its own steps and CSV export, the same tint.
  - **Activities**: one `TaskSequence` edited through a painted Gantt (hour ruler, arrows with their
    `FS` / `SS` / `FF` badge, a **coupled pair in red** - `CO` badge, padlock - drag to reorder or
    link), a table (duration, costs, planned start / end, predecessors), a detail panel and per-task
    Hs-Tp grids; the toolbar is two titled frames (**Task edit** glyphs, **Zoom**) and the axis zooms
    from *fit* to **10 h across the chart** (pinned ruler, `Shift` / `Ctrl` + wheel, `Ctrl+=` / `-` /
    `0`). The plan's file verbs sit in the **Activities** menu.
  - **Downtime (tab 5)**: the linked model over the whole sequence, run from the **Simulation** menu
    (**Simulation Settings...** holds years, step, *Linked*, **runs a day** and **points a month**;
    **Run Simulation** sweeps every day at those hours, one cached run per `(month, day, hour)`). The
    tab is **two frames side by side**: *Statistical Analysis* (curve picker - one per operation -,
    the table with its 95 % DKW band and bold P50 / P80 / P90 rows, the summary) and *Monthly
    Analysis*. **Both tables wrap their headings over two lines** (`DOWNTIME_HEADER_LABELS` /
    `MONTHLY_HEADER_LABELS`), which is what lets the frames share the window; exports keep the
    one-line names. **A run outlives its inputs**: an amber strip names what moved since it was
    computed (`analysis/staleness.py`) and carries its own *Run Simulation*. **Each table carries its
    own colour scale**: a *Colour scale* box tinting the cumulative probability with its two band
    edges (left) and, on the right, **one ramp per column** - downtime, window waiting and
    workability - each with its own `HeatScale` legend named after the column and written in its
    unit (`h`, `%`), because the three columns hold three different quantities.
  - **Monthly Analysis (tab 5's right-hand frame)**: *Scope* (whole project first) and *Percentile*
    (P25 - P90, P50 default) pick a `(12, points)` grid of one day per equal part of a month -
    downtime from the sweep, window waiting and workability (in percent) from the hindcast - with
    `12 x points_per_month` rows (`monthly_frame` -> `monthly_<scope>.csv`), *Show graph* opens
    `DailyChartDialog` (six P25 - P90 curves), and the log of the run sits under the table. All of
    them are lookups into the run in memory; **what the frame and the graph show rides along in the
    `.mopr`** (every scope at the percentile on screen, and the six curves of every point for every
    scope and metric), so a reopened project prints them again with its export, its three ramps and
    a working *Show graph*, while another percentile waits for a run.
- **Heat map palettes** (`views/heat.py`, `views/heatmap_colors_dialog.py`) - **Settings > Heatmap...**
  offers 7 **sequential** (Ocean keeps `#1f77b4`) and 6 **diverging** scales, listed as the gradient
  each draws; *OK* recolours all four heat tables and their legends (backgrounds only), *Cancel*
  changes nothing; kept as a preference.
- **One project file** (`models/project.py`, *File* menu) - one `.mopr` (`PROJECT_VERSION = 1`, plain
  JSON): the metocean canonical frame as CSV text, the sequence's `to_dict()` and the downtime run
  (its controls, the ECDF rows of every curve, the monthly analysis as its own numbers and the daily
  graph as its six curves, `NaN` as `null`); a refusal names the reason and changes nothing, and a
  damaged monthly or daily block costs only that view.
- **Application identity + Help menu** - one master PNG expanded by `install_app_icon()`; `&Help`
  closes the bar (*About* with `__version__` and `PURPOSE_PARAGRAPHS`, *Licence* read from disk, the
  two links through `_open_url`), and sixteen hand-painted menu glyphs (`MENU_ICONS`) repainted on a
  palette change, the disabled ones painted at 3:1 contrast.
- **Remembered state** (`app/preferences.py`) - one per-user `preferences.json` (roaming profile /
  `Library/Application Support` / `$XDG_CONFIG_HOME`, `MARINE_CONFIG_DIR` overriding): geometry, the
  heat map palette and one folder per family of dialogs; every failure means "defaults".
- **Packaged release, published** (`packaging/`, `releases/`, `.github/workflows/release.yml`) - one
  *onedir* bundle per platform (`make_release.py`: CMake + Ninja -> PyInstaller -> `--selftest` gate
  -> zip / tar.gz -> `SHA256SUMS.txt`), `install.sh` on Linux, CI on windows-latest / ubuntu-22.04 /
  macos-15-intel; Windows also gets a per-user Inno Setup installer (`.iss`: no admin, uninstaller,
  its own Start-menu group, same-version reinstall and a silent uninstall of an older version). The
  `.iss` is compiled *and* exercised here with the runner's Inno Setup 6.7.1: silent install ->
  same-version reinstall -> uninstall through the registered `UninstallString` leaves no folder,
  uninstall key or shortcut behind.
- **Tests** (`tests/`) - **514 passed, 0 skipped** (~12 s): the models and their refusals, both
  analyses, the linked model (equation 6.1 by hand, figures 6.6 / 6.10, §6.4.3's coupled pair and
  §6.4.4 type 1's group counted by hand, determinism), the daily grids, the project document, the
  remembered state, the bridge against the real DLL, the gap filler, tables / exports / charts / tabs.
- **Real data** (`testfiles/`): the 1979-2013 P9 3-hourly record (102 144 samples), the reference
  `Monthly_*` / `Roses_*` / `Scatter_*.xlsx`, and the NOAA hindcast (183 444 rows, 148 gaps).

## What's Left to Build

- **Module E - parallel operations, type 2** (thesis 6.4.4, `roadmap.md` §2): type 1 is done; what is
  left is figure 6.11 - operations with different durations that run together while the weather
  allows it, re-decided every timestep as a `2^k`-state chain over §6.4.3's joint chain.
  Finish-to-finish is still refused by name.
- **Higher-order chains**: the chains are order 1 while the thesis' order test kept 6 / 8 (see
  *Known Issues*); part E of `tools/check_case_study_ch6.py` prices it on A at P50 / P90 / P95.
- **Polish and reach**: a read-only timestep spin, best / median / worst of a sweep in one table (a
  view, not a model change); an image or Excel export, a signed / notarised macOS build, a 1024 px icon.

## Current Status

- **The Simulation menu owns the run**: *Simulation Settings...* edits the years, step, linked mode,
  runs a day and points a month with help on every field; *Run Simulation* sweeps them (enabled only
  with a record and a plan) and brings tab 5 forward. The tab carries none of those controls.
- **The linked model is the only core** and the five tabs all work; the old `run_simulation` core and
  the Results tab were deleted.
- `python -m pytest tests -q` -> **514 passed, 0 skipped** (~12 s; the interpreter sometimes exits
  0xC0000005 on Qt/core teardown, which a pristine HEAD worktree reproduces);
  `./core/build/markov_selftest.exe` -> **all checks passed** (exit 0).
- **v0.3.0 is published** on GitHub (tag `v0.3.0`, CI run 47671999599, all four jobs green) with
  `win-installer.exe` (52.9 MB), `win-portable.zip` (76.0 MB), `linux-x64.tar.gz` (111.9 MB),
  `macos-x64.tar.gz` (63.1 MB) and `SHA256SUMS.txt`, committed in `releases/v0.3.0/`. **v0.2.0**
  (`windows-x64` 77.8 MB, linux 114.6 MB, macos 64.6 MB) and **v0.1.0** remain published beside it;
  `macos-arm64` was refused by the runner plan (`optional`, as in 0.1.0). The CI Linux tarball runs
  `--selftest` in WSL, the Windows installer was installed, reinstalled and removed here, and the
  macOS `.app` has never been launched - only built.
- **A session is one `.mopr`**: *Save project* writes the record, the plan and the run together - the
  table's ECDF rows, the monthly analysis's numbers and the daily graph's six curves - and *Open
  project* restores all five tabs (tab 5's monthly frame and *Show graph* included) without
  simulating anything.
- **Both case studies are checked by tools**: `check_case_study_ch7.py` reproduces tables 7.1 / 7.3
  (185 / 157 / 128 / 118 h) and `check_case_study_ch6.py` 6.4.1 / 6.4.2 to 0.2 points (and 6.10).
- **`roadmap.md` holds only what is open**, and `README.md` documents the layout, the build, the CSV
  format, the project file, the downtime tab, the core ABI and the tests.

## Known Issues / Notes

- **The NOAA hindcast carries NDBC's 99.0 sentinels as measurements**: 2 250 samples hold Hs = Tp =
  99.0, so percentiles above P99 read 99.0. *Remove above* (Hs, 99 m) is the one press that drops the
  sentinels themselves, which is what the P99+ percentiles of that record are reading. The hourly
  export's spline no longer invents rows below zero (resample and fill floor invented samples at 0
  tangentially, `_tangential_floor`); the record's own **measured** negative waves still need *Remove
  Negatives*.
- **The chains are first order, and the thesis's were not**: its order test (appendix C.3.1) kept
  order 6, so a curve here is lower than the thesis's where the window is rare (A: 78 / 324 / 352 h at
  P50 / P90 / P95). Teaching `estimate_markov` and `model.cpp` a higher order is the open item.
- **The last row of the downtime table is the largest simulated year, not a bound**: the grid stops on
  the first value *above* the largest sample (F = 100 %), so it grows with the number of years (241 h
  at 1000, 457 h at 10 000); a **censored** year is left out (NaN), so a record that never lets an
  operation work produces no table at all - the tab says so.
- **A run's timestep must be the record's interval** - the estimator counts transitions between the
  file's samples, so `linked_inputs` raises `LinkedModelError` when the requested step differs (a
  6-hourly hindcast models a 4 h operation as 6 h: chapter 7's 185 h become 234 h, +26 %);
  *Resample to 1 h* is the way to an hourly grid, at interpolated samples' price.
- **Documentation drift**: `README.md` still names the removed `testfiles/c45159.csv` and has no *Licence* section (Help shows it).
