# Marine Operability Analysis 0.2.0 - release notes

Second packaged release. The window became a workspace - a menu bar that owns every
verb, a simulation you configure in one dialog, a downtime tab cut in two - and the
session became something the application keeps: one `.mopr` now carries the monthly
analysis and the daily graph as well, and the window reopens where it was left.

The model is unchanged: the linked Markov model of thesis sections 6.3 / 6.4.3 and
the type 1 parallel groups of 6.4.4 are the same as in 0.1.0, and so are their limits
(first-order chains, 365-day template year, two-task couplings, no finish-to-finish).

## A menu bar that owns the verbs

- **`File`, `Metocean data`, `Activities`, `Simulation`, `Settings`, `Help`** - the file
  verbs left the tabs: *Import Data*, *Headers & data rows* and *Save Metocean data* live
  in **Metocean data**, *Open Sequence* / *Save Sequence* in **Activities**. The import
  tab's path field is now read-only, and a file that is opened brings its own tab to the
  front (a cancelled dialog, a refused file or a restored project leaves the page alone).
- **Sixteen hand-painted menu glyphs** (`views/icons.py`, `MENU_ICONS`) on the same
  32-unit grid as the Activities toolbar, one per leaf action and none on the titles.
  They are redrawn in the palette's colours when the theme changes, and a disabled entry
  is painted again at 3:1 contrast instead of Qt's ~1.8:1 fade, so a greyed *Run
  Simulation* is still a readable triangle.
- **`Help`** - *About* (author, `__version__`, what the application does), *Licence*
  (read from the shipped `LICENSE`, never embedded), *GitHub repository* and *Check for
  updates* (`resources.REPOSITORY_URL` / `LATEST_RELEASE_URL`; a link that went nowhere
  is a status-bar sentence, not a dialog).

## Simulation: one settings dialog, one sweep

- **`Simulation > Simulation Settings...`** holds the whole definition of a run: the
  simulated **years**, the **step** (minutes, seeded from the record's interval), the
  **Linked** mode, how many **runs a day** (1 - 24) and the **points per month** of the
  monthly analysis (1 - 20, three by default). Every field and label carries its help,
  and a line under the five states what the choice costs (`730 run(s): every day of the
  year at 00:00 and 12:00, 1000 simulated year(s) each, sampled as 36 point(s) a year.`).
- **`Simulation > Run Simulation`** sweeps the whole year at those hours - one cached run
  per `(month, day, hour)` - and stays greyed out until there is both a record and a plan.
  The tab carries none of these controls any more; the start-date calendar and the hour
  picker beside it are lookups into the sweep.

## The downtime tab, cut in two

- **Two frames side by side**: *Statistical Analysis* (curve picker, the table with its
  95 % DKW band, the bold P50 / P80 / P90 rows, the summary) and *Monthly Analysis* (its
  own scope and percentile pickers, its table, the log of the run). Both tables wrap
  their headings over two lines, which is what lets the frames share the window; the CSV
  exports keep the one-line names.
- **A colour scale per table**: the two band edges and the cumulative probability are
  tinted against the largest share of the table, while the monthly frame gives **one ramp
  per column** - downtime, window waiting time and workability are three different
  quantities, each with its own legend named after the column and written in its unit
  (`h`, `%`), so 30 hours never reads paler than 30 %.

## Monthly analysis and the daily graph

- **Every month cut into equal parts**: *points per month* takes the first day of each of
  `n` equal parts (a non-leap year, so 29 February has no row), and each row carries that
  day's **downtime**, **window waiting time** and **workability** at the chosen
  percentile - the model's answer for the first, the hindcast's own for the others - for
  the whole project or for one operation.
- **`Show graph`** opens a dialog of six **P25 - P90 curves** across the year, one per
  metric and scope, taken over that day's simulated years. It is a view of the run: its
  date and hour controls only move to a start the sweep already computed.
- **Changing the points per month re-reads the table on the spot**; it is display
  resolution, not input, so the run is not thrown away and the amber strip stays silent.

## A run outlives its inputs

- **An amber strip above the table names what moved** since the table was computed - a
  setting, the record, a task's limits, in that order (`simulated years 1000 -> 500`,
  `task "Install turbine": maximum wind 20 -> 25 m/s`, `the metocean record is another
  one: ...`) - and carries its own *Run Simulation*. The table, its graph and the monthly
  frame stay on screen until that press.
- Re-ordering the tasks is deliberately **not** a change (the same plan is the same
  downtime) and neither is a record rebuilt from the same numbers, while a filled gap or
  a resampled grid is one. `analysis/staleness.py` holds the `RunSnapshot` and the diff.

## The project file keeps the analyses

- **`.mopr` grew without a `PROJECT_VERSION` bump** (still plain JSON, version 1): the run
  block now also carries the **monthly analysis as its own numbers** (every scope at the
  percentile on screen, `NaN` written as `null`) and the **daily graph as its six
  curves**. A reopened project therefore prints the monthly table again - with its
  export, its three ramps and a working *Show graph* - without simulating anything; only
  **another percentile** needs the run. A damaged block still costs only its view.

## Metocean data: column statistics and *Remove above*

- **Column statistics beside the preview**: click a cell or a heading and the panel above
  the validation summary prints that column's name and unit, maximum, minimum, average and
  population standard deviation over the record on screen (`NaN` ignored; `Timestamp`
  shows no numbers, because a date is not a measured quantity).
- ***Remove above*** is a fourth button in the *Edit* frame: a dialog asks which quantity
  and which value, shows how many rows that answer would drop, and refuses an answer that
  would empty the record - *OK* starts greyed at 0, so a fast press cannot delete
  everything. It drops every row at or above the value (`>=`, sentinels sitting exactly
  on it included, `NaN` never matches), on the same exclusion path as *Remove Negatives*:
  the file on disk is untouched and *Restore deleted row(s)* brings the rows back.

## Settings, and what the window remembers

- **`Settings > Heatmap...`** offers **7 sequential and 6 diverging palettes**, listed as
  the gradient each draws; *OK* recolours all four heat tables and their legends (the
  hue only - the square-root alpha ramp stays as it is), *Cancel* changes nothing. Ocean
  keeps the original `#1f77b4`.
- **One per-user `preferences.json`** (`app/preferences.py`, `PREFERENCES_VERSION = 1`)
  remembers the window's size, place and maximised state, the heat map palette and the
  folder each family of dialogs ended in - in `%APPDATA%\marine-operability`,
  `~/Library/Application Support/marine-operability` or `$XDG_CONFIG_HOME` (else
  `~/.config`), with `MARINE_CONFIG_DIR` naming the folder outright. Nothing is written
  beside the executable or in a system folder, so an install needs no administrator;
  every failure (first run, corrupt file, newer version, read-only profile) means
  "start from the defaults". A remembered rectangle is restored only while its centre
  still falls on an available screen.

## Tests

`python -m pytest tests -q` -> **514 passed, 0 skipped** (~12 s), up from 395: the
staleness diff, the preferences file and its GUI wiring, the menu glyphs, the columns'
statistics and *Remove above*, the monthly / daily project blocks, the simulation
settings dialog and the two-frame downtime tab. `./core/build/markov_selftest` still
passes unchanged - the C++ core was not touched in this cycle.

## Upgrading from 0.1.0

A `.mopr` written by 0.1.0 opens unchanged: the monthly and daily blocks 0.2.0 adds are
absent, so the monthly frame and *Show graph* simply wait for a run, exactly as a project
saved before one. Task plans (`.json`) and metocean CSVs are unaffected. The run's inputs
are now edited in **Simulation > Simulation Settings...** instead of on the downtime tab,
and the file verbs live in the menu bar - the tabs themselves look different, the
documents they read and write do not.

## Installing and removing

- **Windows**: unzip and run `MarineOperability.exe`; delete the folder to remove it.
- **Linux**: untar, run `./MarineOperability/MarineOperability`, or `./install.sh` for a
  launcher, the hicolor icons and a desktop entry under `~/.local`
  (`PREFIX=/usr/local` overrides).
- **macOS**: untar and drag `MarineOperability.app` to *Applications*; delete it to
  remove. The Intel archive runs under Rosetta on Apple silicon as well.

Every archive is self-contained (Python, Qt, numpy, pandas and the C++ Markov core are
inside it) and was verified with `MarineOperability --selftest` before it was packaged;
`SHA256SUMS.txt` is generated by the publishing run from the very files it uploads.

## Licence

GNU General Public License v3 - `LICENSE` ships inside every archive, and redistributing
a build means shipping it along.
