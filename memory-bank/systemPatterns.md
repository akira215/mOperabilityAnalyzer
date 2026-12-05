# System Patterns

## System Architecture

Layered, with the heavy computation isolated from the UI:

```
[ PySide6 GUI ] -> [ Python models / validation ] -> [ ctypes bridge ] -> [ C++ Markov core ]
  gui/app/views      gui/app/models              gui/app/bridge         core/ (shared lib)
```

- **Views** (`gui/app/views/`) - import (CSV layout, preview, gap fill, resample), exceedance (range
  table, CSV, curves), Hs-Tp joint table, activities (Gantt + table + detail panel over one
  `TaskSequence`), downtime (start-date sweep, curve picker, diagnostics, export, chart);
  `main_window.py` wires them.
- **Models** (`gui/app/models/`) - `MetoceanSeries` (layout, binding, validation, gap fill),
  `Activity` / `HsTpTable` / `band_*`, `TaskSequence` (uids, modes, relations, JSON round trip),
  `project` (`Project`, `PROJECT_VERSION = 1`, `FILE_SUFFIX` - the `.mopr` document).
- **Analysis** (`gui/app/analysis/`) - `workable_mask` + `estimate_markov` (NumPy reference), `linked`
  (inputs, refusals, sweep helpers, downtime table, monthly frame), `daily` (the day x year grids and
  the P25 - P90 curves), `monthly_exceedance`, `hstp`, `schedule`, `exceedance`.
- **Bridge** (`bridge/markov_core.py`) - locates and calls the library; one `MarkovModel` per prepared
  sequence. **Core** (`core/`) - C++17, plain C ABI: `model.cpp` estimates, `simulate.cpp` walks
  (`walk_pair` for a coupled pair), `api.cpp` the ABI and the ECDF, `selftest.cpp` the assertions.
- **Resources** (`resources.py`, `res/`, `tools/build_icons.py`) - identity and icons.

## Key Technical Decisions

- **Heavy compute in C++, thin GUI**: one portable shared library with a plain C ABI (no `__stdcall` /
  `__declspec`), CMake, PIC, an assertion self-test; `ctypes` with `argtypes` / `restype`;
  `std::mt19937` seeded by the caller (0 = `random_device`), so a run is repeatable.
- **The core is the linked model of §6.3 and §6.4.3, and it estimates as well as simulates**:
  `markov_prepare` counts the monthly chains, equation 6.1's cross-transitions, the `D` distribution of
  every ancestor pair and every coupled pair's joint chain; `markov_run` walks one year per sample - the
  first operation from its own chain, the rest the timestep after their predecessor, forced workable
  until the influence deadline, then from the predecessor's cross-transition and their own `P01` /
  `P01` / `P11`, forced workable until the influence deadline; immutable, so all 365 starts are cheap.
- **An influence period is a deadline in project time** (`finish + D`, the latest of the overlapping
  periods), not a countdown of the successor - step 6 of figure 6.6.
- **A coupled pair is one joint chain** (§6.4.3): state `2 * first + second` over `[0 0] [0 1] [1 0]
  [1 1]` (table 6.1), counted per month from the record's own rows and walked by `walk_pair` - it
  advances only in `[1 1]`, a stop rolls both back, and the wait is charged to the **first** operation;
  a pair whose `[1 1]` never occurs (`-5`), a continuous member or a chain of three (`-6`) is refused.
- **A group that starts together is one operation** (§6.4.4, type 1): `TaskSequence.parallel_groups()`
  reads the `START_TO_START` clusters (union-find, so authoring order and direction do not matter),
  `combine_limits` merges the members into one `Activity` (lowest wind / current, workable only where
  every member is, one common duration and mode) and `chain_operations` walks that chain through the
  same estimator; its one predecessor is the single link a member carries that is not start-to-start.
- **One year is one sample on a fixed 365-day template** (non-leap), so a start date is a step index;
  a year that cannot finish inside ten is censored (`NaN`), counted and left out of the ECDF, because a
  band around an invented tail would be a lie.
- **A start-date sweep is many runs of one model, cached in the view** (`downtime_view._sweep`):
  `sweep_hours` spaces `runs` starts over the day and `sweep_starts` takes every day of `year_days()`,
  each start one `MarkovCore.run` kept in `_results` under `(month, day, hour)`, so the calendar and
  hour combo are lookups; `downtime_chart` writes back through `tab.set_start(date, hour)`, which
  refuses a start the sweep did not run.
- **The table is the empirical distribution, the band is DKW**: `markov_ecdf_table` walks one row per
  `step_hours` up to the first row above the largest sample (`F = 1`) and clamps
  `F ± sqrt(ln(2/alpha) / n)` into `[0, 1]` (equation 4.3; Massart's `2n` form on request); the
  percentiles invert that band instead of guessing.
- **The CSV layout is data**: `CsvLayout(header_row, first_data_row)` is chosen from the first 10 lines
  and stored per path; the names come from the header line separately, so a preamble, a units line or
  a narrow header parses. Columns are **user-bound** (`column_map`; detection only seeds the
  dropdowns), one sentinel `NOT_AVAILABLE`, only `timestamp` mandatory.
- **A gap is filled on the record's own step, by two methods, with no limit**: up to `SMALL_GAP_HOURS`
  (24) by a not-a-knot spline clipped into the bracket of the measured ends; wider from the record's
  **other years at the same day and hour**; a hole no other year covers is a ramp.
- **Derived records are view switches, not second series**: `self._fill_gaps` / `self._hourly` rebuild
  them inside the one refresh path, so a re-bind or a deletion cannot leave a stale copy; nothing is
  written to disk and an invented sample always says so (`warning`, status count, `_filled` / `_h`).
  The three editing buttons sit in one *Edit* frame beside the mapping, greyed with their reason.
- **Every deletion is the same deletion**: `_excluded_rows` (positions in the parsed frame) is the
  single way a row leaves the record - a context-menu selection, or *Remove Negatives* over
  `MetoceanSeries.negative_mask()` - so *Restore deleted row(s)* is always the way back, and
  `_interpolated_view_reason()` is the single refusal while an interpolated record is on screen.
- **Model/view for anything large**: the preview, the range table and the Hs-Tp table are
  `QAbstractTableModels` over numpy arrays, so the cost is per *visible* cell, and look / weight come
  from model roles - never per-cell styling - so a test can assert the appearance.
- **One CSV writer**: `save_series_csv` / `hstp_frame` / `exceedance_frame` / `downtime_frame` /
  `monthly_frame` all go through `write_csv_frame` (UTF-8, no index, `OSError` ->
  `MetoceanFormatError`), canonical headers, proposed beside `source_path`, timestamps never re-based.
- **One band convention for every table**: edges from 0 by the step to the first edge at or above the
  observed maximum, a sample **on** an edge going up, the last band closed, negatives clamped, edges
  rounded to six decimals; `analysis/exceedance.py` owns it, `HsTpTable` shares the lookup.
- **An axis is a run of bands one step wide, and a table stores one centre per cell**:
  `band_edges(low, high, step)` stops at the first edge at or above `high`, `band_centres(edges)` is the
  middle of each band (a task reloads identically), `band_indices` is the clamped `searchsorted` lookup.
- **A table's look is one module** (view detail: `uiPatterns.md`, read on demand): `range_table` /
  `heat` own the rule, the delegates and the ramp; the headers, chart axes and glyphs live there.
- **Exceedance is a per-month band frequency**: shares per band and month, plus the record's total in
  the last column (so `Year` is sample-weighted); non-finite samples are excluded and reported as
  `ignored`; `exceeding_percentages()` sums a row top-down, so an empty month stays NaN.
- **A plan is one sequence, three views**: `TaskSequence` is the only owner (`Activity` carries a
  `uid`, an `ExecutionMode` and uid-keyed `links`, a cycle refused *before* anything is mutated); the
  table, the Gantt and the detail panel read it, and `LinkKind.label` is the only wording for a relation.
- **The Gantt axis is planned elapsed hours**: `planned_schedule` walks `topological_order()` - a
  fan-in starts at the latest predecessor, each link kind offsets by the right end, a coupled pair is
  forced to touch (`coupled_gaps()` names those left apart). A bar is a plan: no weather, no stop costs.
- **Every tab follows the import through a signal**: `ImportView.seriesLoaded` reaches the status bar,
  both analysis views and the menu bar's two record-dependent actions (`_sync_metocean_actions`, the
  one owner of that enable state - "no data" is `series is None`, never "a path is typed");
  `MainWindow._on_tab_changed` resolves tabs with `indexOf(...)`; deleted rows live in
  `_excluded_rows` and never touch the file.
- **A tab that owns a document says so through a signal too**: `ActivityView.sequenceChanged`
  (emitting the `TaskSequence`) is emitted by `_reload_sequence()`, the single path of every
  structural change (add / duplicate / remove / move / link, `set_sequence`, `set_project`), and
  `MainWindow._sync_activity_actions` is its one owner, greying *Save Sequence* while
  `len(sequence) == 0`; *Open Sequence* never greys - it is how a plan is chosen.
- **The file's verbs are in the menu bar, the record / plan and their edits in the tab**:
  `&Metocean data` and `&Activities` (both right after `&File`) hold *Import Data* / *Headers & data
  rows* / *Save Metocean data* and *Open Sequence* / *Save Sequence* - thin public wrappers
  (`import_data` / `choose_layout` / `save_table`, `open_sequence` / `save_sequence`) over the
  private handlers, so neither tab carries a file button and `import_view.path_edit` is
  **read-only** (``setText`` still works in tests).
- **The downtime graph is a view of the tab**: `DowntimeChartDialog` owns no run and no table -
  `set_curve_index` re-reads `_result`, its date / hour controls write through `set_start(...)` to a
  start the sweep already computed, and a refused run or a new plan **closes** it.
- **The daily graph and the monthly frame are views too**: `analysis/daily.py` builds a `(day, year)`
  grid - `sweep_grid` from the runs of the hour on screen, `record_grid` from the hindcast's workable
  mask by one `np.bincount` over `day * years + year` - and takes the P25 - P90 across a day's years,
  so the dialog's combos are lookups and 29 February has no row; the monthly table reuses `monthly_frame()`.
- **A session is one document, and only the window knows all three tabs**: `MainWindow.project()`
  gathers (`import_view.series`, `activity_view.sequence`, `downtime_view.run_state()`, `data_notes()`),
  `set_project()` restores in dependency order (record -> plan -> downtime inputs -> `set_run`), and
  the file carries no cache - canonical frame with its map and notes, `TaskSequence.to_dict()`, the
  run's controls and ECDF rows (`null` when absent). Nothing simulates on load; bad versions refused.
- **Identity is installed once by the application**: `install_app_icon(app)` before the first window
  (name, icon, `setDesktopFileName("marine-operability")`, Windows AppUserModelID); `resource_dir()`
  locates `res/` (`MARINE_RES_DIR`, `sys._MEIPASS`, the module's parents, the exe's directory), and
  `ensure_windowed_platform()` drops a stale headless `QT_QPA_PLATFORM`.

## Component Relationships

- `core/include/markov.h` - the ABI (`markov_prepare`, `run`, `ecdf_table`, `monthly`, `cross`,
  `influence`, `coupled`, `start_step`, `version`); `model.cpp` / `simulate.cpp` / `api.cpp` implement
  it, `selftest.cpp` drives `markov_selftest`.
- `gui/app/bridge/markov_core.py` - `MarkovModel` (marshalling, error codes `-5` / `-6`); `models/` -
  `metocean` (`MetoceanSeries`, `CsvLayout`, `interp_spline`, `find_gaps` / `fill_gaps`,
  `resample_hourly`), `activity` (`Activity`, `HsTpTable`, `LinkKind`, `band_*`), `sequence`
  (`TaskSequence`, `SEQUENCE_VERSION = 1`), `project` (`Project.save` / `.load` -> `ProjectFormatError`).
- `gui/app/analysis/` - `operability`, `linked` (`linked_inputs`, `unsupported_links` /
  `unsupported_couplings`, `year_days` / `sweep_hours` / `sweep_starts` / `hours_label` /
  `date_label`, `downtime_table`, `downtime_frame`, `monthly_frame`, `timestep_minutes`), `daily`,
  `exceedance`, `hstp`, `schedule`.
- `gui/app/views/` - `import_view`, `exceedance_view`, `hstp_view`, `activity_view`, `downtime_view`
  (+ `downtime_chart`, `daily_chart`, `sweep_dialog`), `main_window`, with the shared `range_table` /
  `heat`; `resources.py` + `res/` + `tools/build_icons.py` - identity and icons; `docs/` and
  `testfiles/` - git-ignored reference.

## Critical Implementation Paths

1. **Identity** - `install_app_icon(app)` right after the `QApplication`, then the tabs.
2. **Ingestion** - the file's first lines, the user's `CsvLayout`, the column names, seeded dropdowns,
   then a load with the explicit `column_map` (`NOT_AVAILABLE` -> `None` arrays plus warnings).
3. **Validation** - constant interval, gaps, NaN, ordering; then `seriesLoaded`, with gap filling and
   resampling rebuilding the series as view switches.
4. **Analyses** - `monthly_exceedance` per variable and step, `hs_tp_table` for the two steps.
5. **Activity model** - each task's grid, limits, hours and mode; one `TaskSequence` with uid links;
   then `workable_mask` (skipping unavailable variables), the monthly chains and the coupled flags.
6. **Computation** - the core samples the states, enforces persistency (jointly for a pair) and
   aggregates the monthly working / waiting statistics.
7. **Results** - `downtime_table` / `DowntimeTable.at()`, the DKW band, the two CSV exports
   (`downtime_frame`, `monthly_frame`) and the two graphs.
