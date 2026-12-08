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
  (inputs, refusals, sweep helpers, downtime table, `monthly_frame` / `MONTHLY_HEADERS` /
  `MIN/MAX/DEFAULT_POINTS_PER_MONTH`), `daily` (the day x year grids, `month_points` /
  `points_of_year` / `monthly_points` and the P25 - P90 curves), `staleness` (the `RunSnapshot` of a
  run and what moved since), `monthly_exceedance`, `hstp`, `schedule`, `exceedance`.
- **Bridge** (`bridge/markov_core.py`) - locates and calls the library; one `MarkovModel` per prepared
  sequence. **Core** (`core/`) - C++17, plain C ABI: `model.cpp` estimates, `simulate.cpp` walks
  (`walk_pair` for a coupled pair), `api.cpp` the ABI and the ECDF, `selftest.cpp` the assertions.
- **Resources** (`resources.py`, `res/`, `tools/build_icons.py`) - identity and icons.

## Key Technical Decisions

- **Heavy compute in C++, thin GUI**: one portable shared library with a plain C ABI, CMake, PIC, an
  assertion self-test; `ctypes` with `argtypes` / `restype`, `std::mt19937` seeded by the caller
  (0 = `random_device`), so a run is repeatable.
- **The core is the linked model of §6.3 / §6.4.3, and it estimates as well as simulates**:
  `markov_prepare` counts the monthly chains, equation 6.1's cross-transitions, the `D` distribution of
  every ancestor pair and every couple's joint chain; `markov_run` walks one year per sample - the first
  operation from its own chain, the rest the timestep after their predecessor until the influence
  deadline, then from its cross-transition and their `P01` / `P11`.
- **An influence period is a deadline in project time** (`finish + D`, the latest of the overlapping
  periods), not a countdown of the successor - step 6 of figure 6.6.
- **A coupled pair is one joint chain** (§6.4.3): state `2 * first + second` over `[0 0] [0 1] [1 0]
  [1 1]` (table 6.1), counted per month, walked by `walk_pair` - it advances only in `[1 1]`, a stop
  rolls both back and the wait is charged to the **first**; `-5` / `-6` refuse what cannot be chained.
- **A group that starts together is one operation** (§6.4.4, type 1): `TaskSequence.parallel_groups()`
  reads the `START_TO_START` clusters (union-find), `combine_limits` merges the members into one
  `Activity` (lowest wind / current, one duration and mode), `chain_operations` walks that chain.
- **One year is one sample on a fixed 365-day template** (non-leap), so a start is a step index; a year
  that cannot finish inside ten is censored (`NaN`), counted and out of the ECDF - never a guessed tail.
- **A start-date sweep is many runs of one model, cached in the view** (`downtime_view._sweep`):
  `sweep_hours` spaces `runs` starts over the day, `sweep_starts` takes every day of `year_days()`, and
  each start is one `MarkovCore.run` in `_results` under `(month, day, hour)`, so the calendar and the
  hour combo are lookups; *Run Simulation* sweeps `tab.settings`, `_sweep(runs)` takes the count.
- **The table is the empirical distribution, the band is DKW**: `markov_ecdf_table` walks one row per
  `step_hours` to the first above the largest sample, with `F ± sqrt(ln(2/alpha) / n)` clamped to [0, 1].
- **The CSV layout is data**: `CsvLayout(header_row, first_data_row)` is chosen from the first 10 lines
  and stored per path, the names come from the header line separately, and the columns are **user-bound**
  (`column_map`; detection only seeds the dropdowns).
- **A gap is filled on the record's own step, by two methods**: up to `SMALL_GAP_HOURS` (24) by a
  not-a-knot spline, wider from the same day and hour of **other years**; a hole they miss is a ramp.
- **No fill or interpolating method invents a negative value**: Hs / Tp / wind / current cannot be below
  zero, so `resample_hourly` (the invented hours) and **all three fill methods** - the small-gap spline,
  the wide-gap borrow from other years, and the ramp - read through `_tangential_floor`
  (`_non_negative_width` = `NON_NEGATIVE_BLEND` × the quantity's magnitude): a negative sample becomes
  0 and the curve eases onto it with a zero slope (a cubic shoulder), so a calm **tangentially reaches
  0** instead of ringing negative. The borrow can sum below zero (a slot mean plus a negative anomaly
  ramp), so it is floored too. Measured samples are untouched - only *Remove Negatives* clears a
  measured negative.
- **The record on screen is a derivation of the one parsed frame**: `_fill_gaps` / `_hourly` rebuild it
  in the tab's one refresh path and `_excluded_rows` is the only way a row leaves (`uiPatterns.md`).
- **Model/view for anything large**: the preview, the range table and the Hs-Tp table are
  `QAbstractTableModels` over numpy arrays - cost per *visible* cell, look and weight from model roles
  (never per-cell styling), so a test can assert the appearance; look lives in `range_table` / `heat`.
- **One heat map palette, chosen in `&Settings`**: `views/heat.py` owns the frozen `HeatPalette`
  (`key`, `name`, `kind`, `stops`), `SEQUENTIAL_PALETTES` (7; Ocean keeps the original `#1f77b4`) and
  `DIVERGING_PALETTES` (6), plus `palette_colour()` / `heat_fraction()` / `heat_alpha()` /
  `heat_colour(value, maximum, palette)`; a palette changes the hue only (the square-root alpha ramp,
  max 190, is palette-independent) and `MainWindow.set_heatmap_palette` pushes the accepted one to both
  views - *OK* only, session state, never a `.mopr`. Detail: `uiPatterns.md`.
- **One CSV writer**: `save_series_csv` / `hstp_frame` / `exceedance_frame` / `downtime_frame` /
  `monthly_frame` go through `write_csv_frame` (UTF-8, no index, `OSError` -> `MetoceanFormatError`).
- **One band convention for every table**: edges from 0 by the step to the first edge at or above the
  observed maximum, a sample **on** an edge going up, the last band closed, six decimals; a table stores
  one centre per band (`band_edges` / `band_centres` / `band_indices`), `exceedance.py` owns it.
- **Exceedance is a per-month band frequency**: shares per band and month plus the record's total in the
  last column (so `Year` is sample-weighted); `exceeding_percentages()` sums a row top-down (NaN month).
- **An exceedance table covers a period of the year, and a period has no year**: `begin` / `end` are
  `(month, day)` pairs (`DayOfYear`), ordered by `day_key = month * 100 + day`, so one `period_mask`
  keeps the same days of **every** year; the month is cast to int *after* masking (a `NaT` reads a NaN
  month on pandas 3). `checked_period` refuses an impossible or reversed period; the
  `PeriodFields` pair of `views/month_day_calendar` (one per tab) clamps a reversed one to a
  single day, and `period_label` / `period_slug` name the days in the summary, the export
  status message, the graph title and the default file name
  (`hs_exceedance_1Jan-31Dec.csv`); `analysis/hstp.py` reads the same mask.
- **A plan is one sequence, three views**: `TaskSequence` is the only owner (`Activity` carries a `uid`,
  an `ExecutionMode` and uid-keyed `links`, a cycle refused *before* any mutation); `LinkKind.label` speaks.
- **The Gantt axis is planned elapsed hours**: `planned_schedule` walks `topological_order()` - a fan-in
  at the latest predecessor, offsets by the right end, a coupled pair touching; no weather, no costs.
- **Every tab follows the import through a signal**: `ImportView.seriesLoaded` reaches the status bar,
  both analysis views and the menu bar's two record-dependent actions (`_sync_metocean_actions`, the
  one owner of that enable state - "no data" is `series is None`, never "a path is typed"), and
  `MainWindow._on_tab_changed` resolves tabs with `indexOf(...)`; deleted rows never touch the file.
- **A tab that owns a document says so through a signal too**: `ActivityView.sequenceChanged`
  (emitting the `TaskSequence`) is emitted by `_reload_sequence()`, the single path of every structural
  change (add / duplicate / remove / move / link, `set_sequence`, `set_project`), and
  `MainWindow._sync_activity_actions` greys *Save Sequence* while `len(sequence) == 0`; *Open
  Sequence* never greys - it is how a plan is chosen.
- **A file that is opened brings its tab to the front**: `ActivityView.sequenceOpened` is emitted by
  `_open_plan()` **only** - after `set_sequence()` filled the three views, and only when a path was read
  - so a cancelled dialog, a refused file or a restored project leaves the page alone (`set_project`
  still lands on tab 1); `MainWindow._show_activity_tab` answers it, as do both Simulation slots. The
  same rule for the **Metocean data** menu is `ImportView.recordShown`: emitted by the three wrappers
  only, never by a rebind, a gap fill, a resample or `set_series` (`MainWindow._show_metocean_tab`).
- **The file verbs and the run verbs live in the menu bar, the edits in the tabs**: `&Metocean data`
  and `&Activities` (both right after `&File`) wrap the private handlers of the two document tabs, so
  neither tab carries a file button and `import_view.path_edit` is **read-only**; `&Simulation` holds
  *Settings...* (`DowntimeView.settings`, the single answer to "what would a run be") and *Run
  Simulation*, whose enable state `_sync_simulation_actions` owns. Detail: `uiPatterns.md`.
- **The run's settings are one dataclass edited through one dialog**: `DowntimeView.settings` is a
  `SimulationSettings` (`linked.py`: years, step_minutes, linked, runs_per_day) and
  `edit_simulation_settings()` edits it through `SimulationSettingsDialog` (accepted writes it back);
  `set_inputs` / `set_run` fill the step from the record's interval and the block from a project file,
  and both menu slots switch to `downtime_view` first - that is the page the run shows on.
- **A run stays on screen, and a strip above the table says what moved** (`analysis/staleness.py`):
  `RunSnapshot` (a `settings` copy, the record + a `series_digest` of the four columns the model reads,
  `{uid: Activity.to_dict()}`) is taken at the end of every sweep and of every `set_run`; `changes(...)`
  returns one line per difference, settings -> record -> plan. `set_inputs` keeps the table and its
  graph and only refreshes the amber strip (which carries its own *Run Simulation*); task **ordering**
  is not a change, and a record is compared by identity first, then by digest.
- **The two graph dialogs are views of the tab, never owners of a run**:
  `DowntimeChartDialog.set_curve_index` re-reads `_result`, its date / hour controls write through
  `set_start(...)` to a start the sweep computed, and a refused run **closes** it while another plan
  leaves it open (the strip says so); `analysis/daily.py` builds a `(day, year)` grid (`sweep_grid`
  from the runs of the hour on screen, `record_grid` from the record's workable mask by one
  `np.bincount`), takes the P25 - P90 across a day's years, so the combos are lookups and 29 February
  has no row.
- **`points_per_month` is display resolution, not input**: `month_points(n)` cuts each month into `n`
  equal parts and takes the first day of each (`1 + part * length // n`), `points_of_year(n)`,
  `daily.monthly_points(grid, level, n)` and `daily_curves(..., points_per_month=n)` all read those
  same days, and `DowntimeView.monthly_values(scope, level)` is the one place the monthly table and
  its export come from - the run's grid, or the numbers a `.mopr` kept (`_restored_monthly`, matched
  on scope, percentile **and** resolution, since stored grids belong to the table they were written
  for). The daily graph reads the same rule: `daily_curves(metric, scope)` answers from
  `_restored_daily` - a `DailyCurves` a file kept, matched on scope, metric and resolution - before it
  touches a grid, so *Show graph* opens on a reopened project. The sweep still computes every day, so
  `staleness._setting_changes` deliberately **ignores** it (no amber strip, no re-run) while
  `set_settings` re-reads the table; the value rides in the `.mopr` block with a `.get` + clamp, so no
  `PROJECT_VERSION` bump.
- **A session is one document, and only the window knows all three tabs**: `MainWindow.project()`
  gathers (`import_view.series`, `activity_view.sequence`, `downtime_view.run_state()`, `data_notes()`)
  and `set_project()` restores in dependency order (record -> plan -> downtime inputs -> `set_run`);
  the file carries no cache, no view state (no colour scale), and a bad version is refused by name.
  The downtime block is opaque to `models/project.py`: `run_state()` also writes the **monthly
  analysis as its own numbers** (`_monthly_state`: `{level, scope, scopes}`, `NaN` -> `null`) and the
  **daily graph as its six curves** (`_daily_state`: one entry per scope, three metrics each), so
  `has_monthly` - not `has_run` - decides whether that frame's export and colour scale are live, and
  `has_daily` whether *Show graph* is.
- **The toolbar and the menu bar draw their pictures in code**: `views/icons.py` is the only icon
  source (no `QStyle.standardIcon`, no `QIcon.fromTheme`, no bundled set), one `QPainter` drawing per
  glyph on a 32-unit grid rendered per `ICON_SIZES` at DPR 1 and 2 in **Normal and Disabled** - the
  disabled colour is lifted to `DISABLED_CONTRAST = 3.0` because Qt's own fade of a 1.5 px stroke is a
  smudge. Sixteen named menu glyphs (`MENU_ICONS`, `menu_icon(name)`) sit one per leaf action and none
  on the titles; `MainWindow.changeEvent` rebuilds them all on a palette change, since colour on a
  pixmap cannot follow a theme and PySide6 gives a `QIconEngine` no palette to read.
- **Identity is installed once by the application**: `install_app_icon(app)` before the first window
  (name, icon, desktop file name, and - Windows - an AppUserModelID that makes the task bar show our
  icon: a **source run** (`not sys.frozen`) sets it so `python.exe` cannot own the button (window
  icon), an **installed** build sets it and the installer pairs the shortcut (`HKCU` marker read by
  `resources._installed_with_shortcut` / `INSTALL_MARKER_KEY`), and only a **portable** `.zip` skips
  it, its `.exe` embedding `app.ico`); `resource_dir()` finds `res/` and `ensure_windowed_platform()`
  drops a stale headless `QT_QPA_PLATFORM`.
- **The Help menu links out through one seam**: `resources` holds the two addresses
  (`REPOSITORY_URL`, `LATEST_RELEASE_URL`) and `licence_path()` (checkout root, `_MEIPASS`, the
  ancestors of `sys.executable`, or `MARINE_LICENSE_FILE`), so no view spells a URL or a path;
  `main_window._open_url` wraps the unpatchable static `QDesktopServices.openUrl` so the slots stay
  testable, a link that went nowhere is a status-bar sentence rather than a dialog, and the licence is
  read from the shipped file, never embedded.
- **What the window remembers is one plain per-user JSON file, and only the window writes it**:
  `app/preferences.py` (Qt-free) holds `Preferences` / `WindowState` and `config_dir()` ->
  `%APPDATA%\marine-operability`, `~/Library/Application Support/...`, `$XDG_CONFIG_HOME` or
  `~/.config` (never the registry, never beside the executable, so no elevation on any platform;
  `MARINE_CONFIG_DIR` overrides it and the tests point it at `tmp_path`). `PREFERENCES_VERSION = 1`,
  `load_preferences()` swallows every failure (missing / corrupt / newer -> defaults) and
  `save_preferences()` returns `False` instead of raising (scratch file + `Path.replace`).
  Views expose `set_folder` / `set_export_dir` + a `folderUsed` signal emitted *after* a dialog ends
  in a file; `MainWindow` is the only writer (`_remember_folder`, `set_heatmap_palette`, `closeEvent`),
  seeds the tabs in `_seed_view_folders()` (a folder that no longer exists is skipped) and restores
  geometry in `_restore_window_state()` only while the rect's centre still falls on an
  `availableGeometry()` - `maximized` is applied on the first `showEvent`, and `_normal_frame` holds the
  frame it comes back down to (`normalGeometry()` only as the fallback: the offscreen plugin reports the
  maximised rectangle there).

- **The release artifacts come from one script, the Windows installer from one recipe**:
  `packaging/make_release.py` is the only builder (CI runs it unchanged). On Windows it
  produces `-win-portable.zip` and, when Inno Setup is found, invokes `ISCC` on
  `packaging/windows/marine_operability.iss`. The recipe is per-user
  (`PrivilegesRequired=lowest`, `{autopf}` = `%LOCALAPPDATA%\Programs`, `HKCU`), writes a
  real uninstaller, and its `InitializeSetup` uninstalls a different (older) version first -
  after a prompt, or automatically when silent - aborting if the user declines. Its `[Icons]`
  stamp `APP_USER_MODEL_ID` (passed from `resources.py` as the `/DAppUserModelId` define) on both
  launching shortcuts and `[Registry]` writes the `HKCU` marker `resources.py` reads, so the
  Windows task-bar icon is ours. PyInstaller cannot cross-compile, so the macOS `.app` is built
  only on `macos-15-intel`.

## Component Relationships

- `core/include/markov.h` - the ABI (`markov_prepare`, `run`, `ecdf_table`, `monthly`, `cross`,
  `influence`, `coupled`, `start_step`, `version`); `model.cpp` / `simulate.cpp` / `api.cpp` implement
  it, `selftest.cpp` drives `markov_selftest`.
- `gui/app/bridge/markov_core.py` - `MarkovModel` (marshalling, error codes `-5` / `-6`); `models/` -
  `metocean` (`MetoceanSeries`, `CsvLayout`, `interp_spline`, `find_gaps` / `fill_gaps`,
  `resample_hourly`), `activity` (`Activity`, `HsTpTable`, `LinkKind`, `band_*`), `sequence`
  (`TaskSequence`, `SEQUENCE_VERSION = 1`), `project` (`Project.save` / `.load` -> `ProjectFormatError`).
- `gui/app/analysis/` - `operability`, `linked` (`linked_inputs`, `unsupported_*`, `year_days` /
  `sweep_hours` / `sweep_starts` / `hours_label` / `date_label`, `downtime_table` / `downtime_frame`,
  `monthly_frame`, `MIN/MAX/DEFAULT_POINTS_PER_MONTH`, `timestep_minutes`, `SimulationSettings`),
  `staleness` (`RunSnapshot`, `take`, `changes`, `series_digest`), `daily` (`month_points`,
  `points_of_year`, `monthly_points`, `daily_curves`), `exceedance`, `hstp`, `schedule`.
- `gui/app/views/` - the five tabs (+ `downtime_chart`, `daily_chart`, `simulation_settings_dialog`,
  `heatmap_colors_dialog`, `about_dialog`, `licence_dialog`), `main_window`, the shared `range_table` /
  `heat`; `resources.py` + `res/` + `tools/build_icons.py`; `docs/` and `testfiles/` are git-ignored
  reference.

## Critical Implementation Paths

1. **Identity** - `install_app_icon(app)` right after the `QApplication`, then the tabs.
2. **Ingestion** - the file's first lines, the user's `CsvLayout`, the column names, seeded dropdowns,
   then a load with the explicit `column_map` (`NOT_AVAILABLE` -> `None` arrays plus warnings).
3. **Validation** - interval, gaps, NaN, ordering; `seriesLoaded`; gap filling and resampling re-derive.
4. **Analyses** - `monthly_exceedance` per variable and step, `hs_tp_table` for the two steps.
5. **Activity model** - each task's grid, limits, hours and mode; one `TaskSequence` with uid links;
   then `workable_mask` (skipping unavailable variables), the monthly chains and the coupled flags.
6. **Computation** - the core samples the states, enforces persistency (jointly for a pair) and
   aggregates the monthly working / waiting statistics; `downtime_table` adds the DKW band.
7. **Results** - the table / its 95 % band, the two CSV exports and the two graphs.
