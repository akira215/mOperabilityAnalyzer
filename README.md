# Marine Operability Analysis

Cross-platform application to anaylse Marine operations operability, given timeseries at the location of the operation.
A sequence of operation could be described, and the application will simulate the operation through the metocean condition, using  linked Markov chains.

- **Core**: portable C++17 shared library with a plain C ABI (`core/`), built with CMake.
- **GUI**: Python 3 + PySide6 desktop app (`gui/`) that gathers metocean and activity inputs.
- **Bridge**: the GUI calls the core through `ctypes` (`gui/app/bridge/markov_core.py`).

## Repository layout

```
core/            C++ engine of the linked model (portable shared library + self-test)
gui/             PySide6 application
  app/models/    metocean series, activity data models, the task sequence (uids, links) and the
                 one project document (.mopr)
  app/analysis/  workable states, the linked model's inputs, the downtime table and
                 its monthly analysis, the daily percentile curves, range tables,
                 planned schedule
  app/bridge/    ctypes bridge to the C++ core
  app/views/     Qt views (import + CSV layout, exceedance, Hs-Tp, activities, downtime,
                 about, licence)
  app/resources.py  application name, icon, per-platform identity, the Help links and
                 licence_path()
res/             master artwork and the generated icon set (res/icons/README.md)
tools/           build_icons.py - regenerates res/icons from the master PNG;
                 check_case_study_ch7.py - the chapter 7 case study against the app;
                 check_case_study_ch6.py - the section 6.4 validation (figures 6.7 - 6.10)
                 on the NOAA hindcast, with merge_noaa_hindcast.py building that record;
                 check_downtime_against_record.py - a downtime table against the record's own
                 waiting times (why a workable record still has long waits)
tests/           pytest suite (models, sequence, schedule, analysis, bridge, resources, GUI)
```

## Prerequisites

- Python 3.10+
- A C++17 compiler and CMake 3.15+ (only needed to build the core library)
  - Windows: Visual Studio 2019+ (MSVC) or MinGW
  - Linux: g++ / clang++

## 1. Build the C++ core

```bash
cmake -S core -B core/build -DCMAKE_BUILD_TYPE=Release
cmake --build core/build --config Release
```

If CMake's default generator is unavailable (e.g. no Visual Studio installed),
pick one explicitly:

```bash
cmake -S core -B core/build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build core/build
```

Outputs:
- Windows + MSVC: `core/build/Release/markov.dll`
- Windows + MinGW: `core/build/libmarkov.dll`
- Linux: `core/build/libmarkov.so`
- macOS: `core/build/libmarkov.dylib`

With MinGW the library links its runtime statically (`-static`), so the
resulting DLL is self-contained and loadable from Python (which does not use
`PATH` to resolve DLL dependencies since 3.8).

Optionally run the console self-test. It is an assertion suite over the whole model -
the forecast conventions of the ABI, the monthly chains, the influence periods of
section 6.3.2, equation 6.1, the DKW band - and it exits non-zero when a check fails,
so a broken core cannot pass unnoticed. It includes the worked example of section
6.3.4 (figure 6.6) in the part that a single record can carry: `D(A, B) = 5` covering
the 1 h of B, and a period that has run out leaving only the cross-transition:

```bash
./core/build/Release/markov_selftest      # Windows (MSVC)
./core/build/markov_selftest              # Linux / macOS / MinGW
```

If the library lives elsewhere, set `MARKOV_CORE_DIR` to its directory.

## 2. Install Python dependencies

```bash
python -m pip install -r gui/requirements.txt
python -m pip install pytest        # for running the tests
```

## 3. Run the GUI

```bash
python gui/main.py
```

The launcher always uses the real platform plugin, so a `QT_QPA_PLATFORM=offscreen`
left over in a shell (the test suite sets it) cannot hide the window; only on a machine
without a screen (a CI container) is it honoured.

Workflow: import a metocean CSV (tab 1), read its monthly range table and exceedance
graph (tab 2), its joint Hs / Tp table (tab 3), plan the activities (tab 4), then run
**Simulation > Run Simulation** and read the table of tab 5. The run's controls - the
simulated years, the timestep, the linked mode and the runs a day - are edited in
**Simulation > Simulation Settings**, beside the *Activities* menu. The colours the tabs
tint their cells with are chosen once, in **Settings > Heatmap...**, and
the menu after it is about the application itself: **Help > About** names the author and
the version this copy runs, with a short account of what it does, **Help > Licence** shows
the `LICENSE` file the program ships with, and **Help > GitHub repository** /
**Help > Check for updates** open the project page and its latest release in the browser.

Every item of that bar carries a small picture and none of the six titles does, so an
entry can be recognised by shape before its word is read. The sixteen glyphs are painted
in code (`gui/app/views/icons.py`, on the same 32-unit grid as the Activities toolbar's)
in the palette's own colours, which is why they follow a dark theme. A greyed-out entry
is not left to Qt, which fades the normal picture to about 1.8:1 and leaves a smudge: it
is drawn again at 3:1 contrast against the menu behind it, so a disabled *Run Simulation*
is still a triangle. No icon set is bundled, credited or downloaded.

### One project file (`.mopr`)

*File > Save project* writes the whole session to one `.mopr` file: the metocean record
(the canonical frame as CSV text, with the column map and the import's notes), the task
plan (`TaskSequence.to_dict()`) and the downtime run - its controls, the ECDF rows and
percentiles of every curve, and the numbers of the monthly analysis: the three columns of
every scope at the percentile on screen. *File > Open project* puts the three back on screen
in the order the tabs need them, and nothing is simulated: the table is the one the run that
wrote the file produced, so it shows even on a machine without the core library, and the
controls come back - in the Simulation settings dialog too - so one press of
*Run Simulation* reproduces the sweep. The monthly table comes back the same way - its rows,
its export and its three colour scales, the scope picker being a lookup over the stored
numbers - and so does the **daily graph**: the six percentiles of every one of its points,
for the project and for every operation, travel with the run, so *Show graph* opens on a
reopened file without simulating anything. Only another percentile of that table needs the
simulated years and waits for that press, which the tab says under the table. The points a
month the frame is drawn at travel with it, and a point no year answered is written as
`null` rather than as a bare `NaN`. The document is plain JSON, so it can be read, diffed
and mailed; `PROJECT_VERSION` is refused by name ("written by a newer version") rather than
guessed at. Saving an empty window is allowed: a block the session does not have is
`null`.

### What the window remembers

The window opens the way it was left, and needs no administrator to do it. One small
JSON file per user holds what a session leaves behind - the size, place and maximised
state of the main window, the palette chosen in **Settings > Heatmap...**, and the folder
each kind of file dialog ended in (metocean data, projects, task plans, exports):

```
%APPDATA%\marine-operability\preferences.json           Windows (roaming profile)
~/Library/Application Support/marine-operability/...     macOS
$XDG_CONFIG_HOME/marine-operability/...                  Linux (else ~/.config)
```

`MARINE_CONFIG_DIR` names the folder outright (the test suite points it at a temporary
directory). Nothing is ever written beside the executable or into a system folder, so a
copy installed under `Program Files` or `/usr` works for the user who runs it.

The document is plain JSON that can be read and diffed (`PREFERENCES_VERSION = 1`), and
every failure is silent by design: a first run, a hand-edited file, one written by a
newer version or a profile that cannot be written all mean "start from the defaults" -
the window keeps working with the state it holds in memory. `gui/app/preferences.py`
holds the whole format, and nothing else writes it: the tabs announce the folder a dialog
ended in, the window remembers it and saves on close. A remembered window rectangle is
restored only while its centre still falls on a screen - a monitor that is gone cannot
take the window with it; in that case the window keeps its size, fitted to the primary
screen, and is centred there.

### Planning activities (tab 4)

The tab holds **one task sequence**. A task carries a name, an execution mode
(*uninterruptible* - start to finish without a break - or *continuous*, which also
charges suspend and resume hours), wind / current limits and an Hs-Tp grid, and it can
be linked to predecessors: *Finish to Start*, *Start to Start*, *Finish to Finish* or
*Finish to Start (Coupled)*. A *Coupled* link forbids the waiting time between the two
tasks, which the model then runs as one joint chain (§6.4.3); a *Start to Start* link says
the two tasks begin together, which the model runs as **one operation under the strictest
limits of the group** (§6.4.4, type 1) - the same start, the same weather. The Hs-Tp grid shows the **Hs
bands down the rows and the Tp bands across the columns**, and every header names the two
edges of its band (`0 - 1`, `1 - 2`, ... on a 1 m grid). Both axes are built from a lowest
edge, a highest edge and a step, and **every band is exactly one step wide** - the axis
stops on the first edge at or above the highest value, so a step that does not divide the
range covers it with its last band (0-4 m at 1.5 m gives `0 - 1.5`, `1.5 - 3`, `3 - 4.5`)
instead of adding a row or a column of another width. The grid redraws as soon as one of
the six controls is changed, keeping the ticks already set, and a line under them says what
was built
(`4 Hs rows x 8 Tp columns = 32 sea states (0 - 4 m every 1 m, 4 - 20 s every 2 s)`).
**Double-clicking a row or column header** ticks that whole line, or clears it when it is
already fully ticked. A cycle is refused, and relations are stored by task id, so moving
or deleting a row never retargets a link.

Three views edit that one sequence: the **Gantt** at the top (drag a bar up or down to
reorder, drag the dot at a bar's end onto another bar to link), the **table** below it
(the stop costs are only editable on a continuous task) and the **detail panel** under
both (form, links with their kind, *Edit Hs-Tp grid*). Every relation is drawn between
the two bars it joins and carries its badge (`FS`, `SS`, `FF`); a **coupled pair** is
the one drawn in **red** - the dot it leaves from, the connector, the `CO` on it and the
padlock where the second bar starts - because it is the one relation that may not wait,
and it has to be told apart from a plain *Finish to Start* before the badge is read.
**Double-clicking a task's *Hs-Tp grid* cell** (or pressing `Enter` on it) opens that same
grid dialog - the column says how large the grid is (`3 Hs x 8 Tp`) and every edit lands in
one place. The toolbar's **Task edit** frame adds, duplicates (the copy is placed below its
source and linked to it), removes and moves the selected task up / down - a glyph per
button, with the sentence it would have said kept in the tooltip. The plan's own file
verbs are in the **Activities** menu beside *Metocean data*: *Open Sequence* reads a
JSON plan into the three views and **brings this tab to the front** once the file is on
it, and *Save Sequence* writes the one on screen, so it stays greyed out while the tab
holds no task and wakes up as soon as one is added or loaded.
The time axis is **elapsed planned hours only** - a plan, not a weather-dependent
duration - and the status line always says what the plan is or why it cannot be made.

The hour ruler is pinned above the rows and the task names stay in their column: only the
bars move. The axis zooms from the **whole plan** (the default, every bar in view) down to
**ten hours across the chart** - `Ctrl` + the wheel (the hour under the pointer stays put),
the toolbar's **Zoom** frame (`-`, `+` and the lens that fits the plan), or `Ctrl+=` /
`Ctrl+-` / `Ctrl+0`. A button with nowhere left to go is disabled, so both limits are
visible rather than surprising. Once less than the plan
fits, a scroll bar under the rows, `Shift` + the wheel or selecting a task pans sideways,
and clamping keeps the window inside `0 h ... the end of the plan`. The plain wheel still
scrolls the tab, and the zoom is **view state**: it is never written to the plan JSON.

## Application icon

The artwork lives in `res/` so the same files serve the running application and the
packaging tools:

| File | Purpose |
| --- | --- |
| `res/marine_operability.png` | master artwork (512 x 512, rounded square, transparent corners) |
| `res/icons/png/app-<size>.png` | 16 ... 512 px, loaded at runtime for the window icon, the task bar / Dock and high-DPI screens |
| `res/icons/app.ico` | Windows executable / shortcut icon (16 ... 256 px) |
| `res/icons/app.icns` | macOS `.app` bundle icon (16 ... 1024 px, Retina variants included) |
| `res/icons/macos/app.iconset/` | the same images for `iconutil -c icns` on a Mac |
| `res/icons/linux/marine-operability.desktop` | Linux desktop entry (menu, task bar, window association) |

`gui/app/resources.py` locates the folder (source checkout, `MARINE_RES_DIR`, or
PyInstaller's `sys._MEIPASS`) and `install_app_icon(app)` sets the application name,
the window / task bar / Dock icon plus the per-platform identity: the desktop file
name on Linux, which is what lets the task bar match the window to the desktop entry,
and an AppUserModelID on Windows. A source run (`python gui/main.py`) sets that id, so
the task bar shows our icon rather than Python's. The Windows installer stamps the same
id on both launching shortcuts and writes an `HKCU` marker, so an installed build draws
the button from the shortcut; the portable `.zip` sets no explicit id (its executable
already embeds `app.ico`) and lets the shell fall back to that embedded icon. The main
window sets the icon on itself as well.

All generated files come from the master PNG - regenerate them after editing it:

```bash
python tools/build_icons.py
```

Per-platform installation and packaging details (hicolor theme, `.desktop` file,
PyInstaller `--icon` / `--add-data`, macOS bundling and the PyObjC note) are in
[`res/icons/README.md`](res/icons/README.md).

## Metocean CSV format

One row per sample, evenly spaced in time. Hindcast exports generally open with a
preamble (site and position, then the column names, then a line of units), so
**Metocean data > Import Data** first shows the file's **first 10 lines** and asks two
questions: which line holds the column names and where the data starts. Both answers
are highlighted in the text and the number / names of the resulting columns are shown,
so the preamble and the units line can be skipped without editing the file; everything
above the first data row is ignored. **No header row** is offered too — the columns are
then numbered `Column 1`, `Column 2`, ... A trailing comma on every data line (very
common in those exports) is not turned into an empty extra column. The choice is
remembered per file, so a re-bound column does not ask again; **Metocean data >
Headers & data rows** re-opens the window to change it.

The file's three verbs live in the **Metocean data** menu beside *File* — the tab
says what was read and edits it, the menu says what is done with the file:

- **Import Data** — pick a CSV, place its header, load and validate it (always
  available: it is how a record gets on screen).
- **Headers & data rows** — re-open the first-lines window for the file on screen,
  then reload it.
- **Save Metocean data** — write the edited table to a CSV (see below).

All three act on the record tab 1 shows, so once an item has done its work the
window switches to **tab 1** — a file read or a table written is shown there, not on
whichever page the menu was used from. A cancelled dialog or a refused file leaves
the current page alone.

The last two act on a record, so they stay greyed out until one is loaded — a failed
load leaves them disabled, and *Import Data* is the way back. The **Metocean file** box
on the tab is read-only: it only ever names the file the record came from.

The import tab then lists the file's columns and pre-selects the ones it recognises
(case-insensitive, and ignoring spaces / `_` / `-`); every selection can be re-bound
from the dropdowns. Rebinding after a load takes effect immediately — the preview,
summary and status line are refreshed without re-reading the file (the parsed CSV is
cached). Code can do the same through
`MetoceanSeries.from_csv(path, column_map={"hs": "Hm0"}, layout=CsvLayout(1, 3))`.

**Save Metocean data** writes the edited table back to a CSV: the columns are renamed to
`timestamp`, `Hs`, `Tp`, `Windspeed` and `Current` (only the quantities the file
actually has) and the rows deleted from the preview are left out. The dialog opens
next to the imported file with `<file>_rd.csv` pre-filled; the imported file itself is
never modified. Because a deleted sample really is dropped, the time axis keeps its
hole, so re-importing the saved copy reports the resulting gap.

**Fill gaps** deals with the outages every real hindcast has. A gap is an
*error*, so nothing can be analysed from a record that has one; the button under
the issue list puts the missing samples back on the record's **own** grid — first
sample to last, one per *expected interval* (the step the record itself keeps, read
off its own samples), nothing extrapolated — so the filled record has exactly the
interval and the span of the measured one. Every observed sample keeps its own
value: the record is stretched, not moved. Which method fills a hole is decided by
the hole, so one press does the lot and there is nothing to set:

- **up to a day of missing time** the hole is interpolated from the samples either
  side with the same **not-a-knot cubic spline** the resampling uses, the invented
  samples kept inside the bracket of the two measured ends they join — a cubic
  through a near-discontinuity rings, and two samples beside a 99 m sentinel once
  sent a 19 h hole to -293 m;
- **wider than a day** it is taken from **the record's other years, at the same day
  of the year and the same hour** — another year's sea state at that season is a
  sample of the same population, where a cubic across days of missing time is a
  fiction (the NOAA record's 1743 h hole came out at 14 099 m of Hs). Each missing
  sample is the other years' mean for its own slot, shifted by a straight line
  between the two measured ends' anomaly, so the invented stretch joins the
  measurements at both seams instead of stepping to the climatology;
- a wide hole **no other year covers** (a record shorter than a year, or a date no
  other year holds) is a straight line between its two measured ends, which invents
  nothing beyond them.

The record comes back **clean**: no hole is left above a limit, because there is no
limit any more — the case study's 22-year NOAA record holds 68 gaps in 68 lengths
and one press fills all of them (49 interpolated, 19 borrowed: 9316 samples in
0.5 s), into 192 840 hourly samples whose Hs range is exactly the measured one and
whose marginals match it (P50 1.40 m measured, 1.40 m filled; P90 2.71 / 2.88). The
result is flagged rather than silently believed: the issue list and the status line
say how many gaps were filled each way and how long the longest was — "Filled 68
gap(s): 9316 sample(s) on the record's own 1 h grid - 332 interpolated by spline,
8984 taken from the record's other years (same day and hour)." — *Save table
as...* proposes `<file>_filled.csv`, and pressing the button again (*Undo gap
filling*) returns to the measured record; the imported file is never touched.

A greyed button is never silent either: its tooltip opens with the record's own
reason — nothing missing ("this record has no gaps to fill: its samples are already
one interval apart") or an axis that cannot carry a grid — and pressing it prints
that sentence in the status line instead of a generic one. The second reason is
the one a real hindcast can hit: the fill puts a sample back **on the record's
own grid**, so the axis has to be one (first sample to last, one per interval),
and samples that are not a whole number of intervals apart have no grid to be
put back on — "the samples are not evenly spaced: 2 of the 6 step(s) are not a
whole number of the record's 1 h interval (the shortest is 30 min), so filling
the gaps would have to move the samples". A record that kept the minute each
observation was read at is exactly that (one row per hour, but some at `:20`), so
`tools/merge_noaa_hindcast.py` stamps the **hour** into `timestamp` and keeps the
source minute in `mm`. Filling a record is also what makes **Resample to 1 h**
possible on a coarse one — a
record with an error cannot be resampled at all. A record with a gap asks for
itself too: after a load, the strip over the mapping says what the record is and
what one press would do ("the record is 1 h apart and has 3 gap(s) - about 12
missing sample(s), the longest 11 h ... filling them keeps that interval exactly:
the 2 gap(s) of up to 24 h (5 sample(s)) are interpolated by cubic spline and the 1
wider one(s) (7 sample(s)) are taken from the record's other years at the same day
of the year and the same hour"), and **Not now** keeps the gap and its error.

**Resample to 1 h** puts a record coarser than the model's timestep on an hourly
grid: a six-hourly file grows to `6 (n - 1) + 1` samples, the first and the last
timestamp are kept (nothing is extrapolated) and every observed sample is still
there with its own value. The hours in between are interpolated with a **not-a-knot
cubic spline** through the record — `interp_spline`, the same helper the gap
filler calls — so a curve through the samples comes back intact
instead of being flattened at the ends.
The result is flagged rather than silently believed: the validation summary carries
a warning naming how many of the grid's samples are interpolated, the status line
says *interpolated to a 1 h grid*, and *Save Metocean data* proposes `<file>_h.csv`
instead of `<file>_rd.csv`. The imported file is never touched, and **Use original
record** switches back. Because the record really is hourly, the Simulation settings then
start at a **Step** of 60 min, so a 4 h operation counts as four steps instead of
one. The button is enabled only when it has something to do: a record already hourly
or finer is left alone (decimation is a different decision), as is a record with
validation errors — a gap has to be decided about before anything is interpolated —
and an interval that is not a whole number of hours, which an hourly grid cannot
hold without moving the samples. A coarse record asks for itself too: after a load,
a strip over the mapping offers the grid with the arithmetic that makes it worth it
("the samples are 3 h apart on average, so a 4 h operation would count as 2 steps of
3 h"), and **Not now** keeps the record as measured. Deleting rows is refused while
the grid is on screen — its rows are not the file's rows — so the measured record is
switched back to first.

The two switches and the two deletions are one column of buttons under a single
**Edit** caption, standing beside the column mapping: the form on the left says what a
column is bound to, the four buttons on its right say what is then done to the record,
stacked top down in the order they are used in. All of them act on the same in-memory
record and are rebuilt by the same refresh — a re-bound column or a deleted row goes
through them all, so none can leave a stale copy behind. **Remove Negatives** deletes
every row that holds a value below zero in any bound quantity: a negative height,
period, wind speed or current is not a measurement (`Noaa41010h1990-2011_rd.csv`
carries 1 520 such rows, where the hourly grid's spline overshoots a storm peak), so
the whole row goes and the status line counts it ("Loaded 5 samples (1 row(s) deleted)
with warnings ..."). It is a deletion like any other — the record on screen loses the
sample, the CSV file is not touched, **Restore deleted row(s)** in the preview's
right-click menu brings the rows back — and it is refused while an interpolated
record is on screen (a filled gap or the 1 h grid: those hours are not the file's
rows), exactly like a context-menu deletion. The button is live only when it has
something to drop: a record with no value below zero in any bound quantity keeps it
greyed, with that reason in its tooltip, and a record whose every row is negative is
left alone rather than emptied — at least one sample has to remain. Because a deleted
row really is gone, the record keeps the holes it leaves — *Fill gaps* is the press
that follows.

**Remove above**, beside it, is the same deletion with a rule the user sets: it asks
which bound quantity to read and which value to compare with — Hs, Tp, wind speed or
current speed, and a value in that quantity's unit — counts what the answer would drop,
and drops every row at or above the value, the sample sitting exactly on it included,
since the value is the limit named rather than a measurement to keep. That is the
button for a hindcast that writes a sentinel where it has no measurement (the 99 m
waves of `Noaa41010h1990-2011_rd.csv`) and for a study that is only about the sea
states below a limit. **OK** stays greyed until the answer would delete something but
not everything — a value no sample reaches is nothing to remove and a value every
sample reaches would leave no record, exactly as with the rule below zero — and the
line under the two fields says which case is on screen, counting the rows the answer
would drop ("2250 of 183444 row(s) hold Hs at or above 99 m and would be deleted").
The value starts at 0, where **OK** is greyed, so a quick **OK** cannot delete
measured rows: the threshold is the user's decision, not a guess of ours. The
deletion is again in memory only, refused while an interpolated record is on screen,
and **Restore deleted row(s)** brings the rows back.

The preview shows **every sample** of the file: it is a lazy table model over the
series arrays rather than a fixed set of table widgets, so a 74 000-row hindcast
opens in well under a second and can be scrolled to the last row. Each header names
the CSV column it was mapped from (`Hs (m) [VWH$]`) and the columns can be dragged to
any width: together they always add up to the visible width, so there is no dead
space on the right and no horizontal scrollbar. Dragging a boundary grows that column
and the columns on its **right** give up the space — the ones on the left keep their
width, so the layout moves to the right like a spreadsheet's *fill right* (the table
itself keeps its size); widening the pane stretches every column in proportion. Rows
can be removed from the analysis:
select them (`Ctrl`/`Shift`-click for several) and right-click a cell **or its row
number** for **Delete selected row(s)** / **Restore deleted row(s)**. Deleting never
touches the CSV file; the excluded sample simply drops out of the series, the
validation summary and the operability run.

**Column statistics** stand beside the preview, above the validation summary: click
a cell or a column heading and the panel names the quantity with its unit (`Hs (m)`)
and prints its **Maximum**, **Minimum**, **Average** and **standard deviation** over
the record on screen. Missing measurements (`NaN`) are left out of all four; the
**Timestamp** column only names itself - a date is not a measured quantity, so its
numbers read `-` - and so does a column with no value at all. The numbers follow the
record: a re-bound column, a deleted row, a filled gap or the 1 h grid refreshes the
same column without a new click, and an empty tab hides the panel.

**Exceedance analysis (tab 2)** turns the file into a **range table** for Hs,
windspeed or current — only the quantities the file contains are offered. The ranges
are consecutive bands of a step you can type: **0.25 m** by default for Hs, **0.5 m/s**
for wind and current, and the step is re-set to that default whenever you switch
variable. Bands start at 0 — `0`, `0.25`, `0.5`, ... — and the last one holds the
observed maximum. Every range takes **two columns**, its lower and upper bound, under a
single caption centred over both (`Hs (m)`, `Windspeed (m/s)`, `Current (m/s)`); then
come **one column per month** (Jan .. Dec) and a last **Year** column, set apart from
the months by a strong vertical rule and written in bold. All numbers are centred in
their cell. A cell holds the percentage of that month's samples falling in that band,
so every month column adds up to 100 %. A sample exactly on a boundary counts in the
upper band (0.25 m is in the `0.25` -> `0.5` row), a month without samples shows `-`
instead of a misleading 0 %, and **Year** is relative to every sample of the period
(the sample-weighted total of the month columns). Samples without a value are left out
of both counts and reported under the table. The tab follows the preview (deleting a
row or re-binding a column updates the table) and, like the preview, it is a lazy
model, so even a file whose current column carries a 10 000 m/s "missing" sentinel
stays responsive.

The part of the year the table describes is chosen with **Begin** and **End**, two
calendar fields beside the step, and **neither of them offers a year**: each holds a
*day of the year*, picked from a month grid whose own header is the month name with a
*Prev* / *Next* pair — a calendar without a year has nowhere to run, so December wraps
to January, and the grid is drawn for a leap year so **29 February** can be picked. The
table opens on the whole year, `1 January` to `31 December`; *Begin* means 00:00:00 of
its day and *End* 23:59:59 of its, and only the samples whose own date falls inside the
period are counted — a period narrower than the year therefore mixes the same days of
**every** year of the file, and the bands follow the narrowed maximum. A *Begin* pushed
past *End* becomes that end, i.e. a period of exactly one day. The line under the table
names the days on screen, the status bar names them in an export, and an open graph
carries them in its title, so a table of a few days is never mistaken for the whole
record.

Under the table, **Colour scale** turns on a **heat map** of the numbers it prints:
every percentage cell is tinted with the palette chosen in **Settings > Heatmap...**
(by default the blue of the January curve), the deeper the larger its share. The tint
is scaled to the **largest share of the table** - the strongest cell always reaches
the full colour - and it follows the **square root** of a percentage, so a cell
holding 1 % of the samples in a table peaking at 50 % still takes a fifth of the
strongest shade instead of disappearing; a cell at **0 %**, a month without samples
(the `-` one) and a table in which nothing was recorded stay **plain**, so "no data"
never looks like a colour. Only the percentage cells are
tinted: the two bound columns keep their normal background, because a bound is a
value and not a share. The legend under the check box draws the ramp itself - the
left end is the background of an empty cell and the right end the largest share on
screen, written next to it - so the table never has to be guessed at, and it follows
the table: another variable, another step or a deleted row moves its right-hand
number. Clearing the box gives the plain table back without touching the numbers,
the export or an open graph.

Two buttons sit at the right of the controls, both greyed out until there is a table.
**Export table as...** writes the table on screen to a CSV file: one row per range
with its two bounds, the twelve months under their full name and the **Year** column,
with the two decimals the table shows. A month without samples stays empty rather
than `-`, so every percentage column keeps a numeric type and can be summed straight
away. The file is reported in the status bar, and the dialog opens in the folder the
analysed CSV was read from, under a name that carries its variable and its period
(`hs_exceedance_1Jan-31Dec.csv`), so the export lands beside its source and two
periods cannot overwrite each other; a series without a file falls back to the folder
of the last export.
**Show graph** draws the **exceedance curves** of the same numbers: the value on the
x axis (`0`, `0.25`, `0.5`, ... for Hs), the share of the samples **at or above** it in
percent on the y axis (the full 0-100 % scale, gridded every 10 %), **one curve per
month** in its own colour and a **thicker near-black curve for the whole record**.
The x grid sits on the ranges themselves - a tick on every bound, at the step chosen in
the tab - and its labels thin out to every 2nd, 5th or 10th bound when the window is too
narrow to print them all side by side (the bounds in between keep a finer grid line), so
a long table stays readable and widening the window brings the labels back. Under the
graph a row of **check boxes names every curve** next to a swatch of its colour and
switches it on or off, so a handful of months can be compared without the other lines in
the way; every box starts checked, and a box you clear stays clear when the graph is
re-drawn for another variable or step (opening the graph again starts from all of them
checked). Beside them, **Y axis scale** switches the y axis from *Linear* (the default,
evenly spaced percentages) to *Logarithmic*, which spreads the rare high ranges - the
tail of the curves - over readable distances: a logarithmic axis cannot show 0 %, so it
starts one decade below the smallest share the curves reach (and never above 10 %, so
the axis always spans at least one decade), and the closing point of every curve, which
sits on 0 %, is left out while that scale is chosen. The curve of a bound is that band
plus every band above it, so the graph is read from the table and can never disagree
with it: it follows the tab (a new variable or step re-draws it) and closes with the
data.

**Hs / Tp (tab 3)** turns the same series into its **joint frequency table**: the share
of the record in each combination of sea states. The **Hs bands are the rows** and the
**Tp bands the columns**, both consecutive ranges of an editable step that starts at
0, as in the exceedance tab; the Hs step starts at **0.25 m** (that tab's own default)
and the Tp step at **1 s**. A Hs band takes **two columns**, its lower and upper bound,
under one caption centred over both (`Hs (m)`); a Tp band takes **two header rows**,
its lower and upper bound, under a caption centred over the whole block (`Tp (s)`). A
cell holds the percentage of the samples falling in that Hs band **and** that Tp band,
so the grid adds up to 100 %; every number is centred and written with two decimals,
like the exceedance table. The last column is the **Total** of the row - the share of
the whole Hs band, whatever the period, i.e. the Hs distribution of the record - in
bold and set apart by the same strong rule as the Year column. Only the samples that
carry **both** values enter the table (a sample on a boundary counts in the upper
bands of both quantities); those missing one of them are left out and reported under
it. **Export table as...** writes the table on screen to a CSV file
(`hs_tp_table_1Jan-31Dec.csv` - the period is part of the name - proposed beside the
imported file): one row per Hs band with its two bounds, one column per Tp band - named
after the band, `Tp (s) 6-7`, since a CSV has a single header row - and the Total
column. The tab follows the preview too, so a deleted row or a re-bound column updates
it, and the two typed steps are kept.

The part of the year it describes is chosen with the **same `Begin` / `End` pair** the
exceedance tab shows - a day of the year each, no year anywhere, whole year by default,
*Begin* at midnight of its day and *End* at 23:59:59, and a *Begin* pushed past *End*
becoming that end - and only the samples dated inside it are counted, of **every** year
of the file. The cells, the **Total** column and both bands follow the period, the line
under the table names the days it covers, and the status bar names them in an export.
Each tab keeps **its own period**, so tab 3 can describe a season while tab 2 still
reads the whole record.

The same **Colour scale** sits under this table and tints its grid: each cell takes
the palette's colour at the depth of its share of the **grid** (the row totals are
left out of the scale - a total is always larger than the cells of its row and would
flatten them), the two bound columns and the bold **Total** column stay plain, and a
combination the record never met stays plain too. Clearing the box, or a file without
both quantities, leaves the plain table and no legend.

**Settings > Heatmap...** chooses the ramp every table and every legend of the application
is drawn with, and only that: the numbers, the peaks and the exports never change. The dialog
offers two **types** of scale - a **Sequential** one whose strength grows along one
hue family (seven palettes, Ocean being the original blue) and a **Diverging** one
that runs from one contrast colour through a neutral middle to another (six
palettes) - and lists each palette as the gradient it draws, painted on the table's
own background with the same square-root ramp, so the list shows what the tables will
look like. The choice is applied on **OK** and reaches every heat map of the
application at once; **Cancel** leaves the tables exactly as they were. It is a
session setting: it colours the window, and a `.mopr` project file does not carry it.


**Downtime (tab 5)** runs the **linked model** of the thesis (section 6.3) over the whole
**sequence** instead of one task at a time. Its verbs are in the **Simulation** menu beside
*Activities*: **Simulation Settings...** holds the four controls of a run - the simulated
**years**, the **step**, **Linked** and how many **runs a day** to compute (1 - 24, so twice
a day means 00:00 and 12:00, three times 00:00, 08:00 and 16:00) - plus the **points per
month** the analysis below the table reports - and **Run Simulation**
sweeps **the whole year** at those hours, from 00:00 to the end of 31 December: one run per
day and hour (a non-leap year, so every date maps to exactly one timestep; 365 runs for one a
day, 8760 for one an hour). Both bring this tab to the front, because it is where the settings
and the run belong, and *Run Simulation* stays greyed out until there is both a record and a
plan to run. The runs are kept, so the **start date** calendar
offers exactly the year that was computed and the **hour** picker beside it exactly the hours
of the sweep: choosing another day or hour only re-reads that run - no second simulation.
**Years** is the number of simulated years, which is also the number of samples; **Step** is
the length of one timestep in minutes and starts at the interval of the imported file,
because a 3-hourly hindcast is naturally a 3-hour model — unless the import tab has put the
record on a 1 h grid, when it starts at 60. A dialog entry carries its help on hover, on the
field and on its label, and the line under the five says what the choice costs
(`730 run(s): every day of the year at 00:00 and 12:00, 1000 simulated year(s) each, sampled
as 36 point(s) a year.`). **Points per month** is the one entry that is not part of the run:
the sweep always computes every day, and this only says how many days of each month the
monthly analysis prints, so changing it re-reads the table on the spot - the amber strip
below stays silent, because nothing that was simulated moved.
**Curve** chooses what the table describes: the
total downtime of the sequence (the default), the project duration, or the downtime of a
single task. The table lists the downtime against
its **cumulative probability**, with the **95 % Dvoretzky-Kiefer-Wolfowitz band** of
equation 4.3 on either side; the rows where P50, P80 and P90 are reached are in bold,
and the lines under the table state them with the ends of their band. Beside it stands the
second frame, the **Monthly Analysis**, which reads the same run at a finer grain: every
month is cut into as many equal parts as *points per month* says (1 to 20, three by
default), the first day of each part stands for it, and each row carries that day's
**downtime**, **window waiting time** and **workability** at the chosen percentile - the
model's answer for the first, the hindcast's own for the two others - for the whole project
or for one operation. The two frames are named for what they hold: **Statistical Analysis**
keeps the run, its table and the lines under it, **Monthly Analysis** its own pickers, its
table and the log of the run, which states the model all of it came from - every operation
with its duration, its predecessor and the influence periods of that pair. Both tables wrap
their column headings over two lines (*Downtime* over *(h)*, *Cumulative* over *probability*),
which keeps a column narrow enough for the two frames to share the width of the window; the
CSV files keep the one-line names.

Under each of the two tables a **Colour scale** check box turns on a **heat map** of the
numbers that table prints, drawn with the palette of **Settings > Heatmap...**. In
**Statistical Analysis** the cumulative probability and the two edges of its band are
tinted and the three of them are scaled to the **largest share of that table**, so the
deepest colour belongs to the row that reaches it, while the downtime column keeps its
normal background, because an hour count is a value and not a share of the table. In
**Monthly Analysis** **every column carries a heat map of its own**: the downtime, the
window waiting time and the workability share no unit, so each is scaled to its own
largest value instead of to one maximum over the table - a maximum shared by the three
would let whichever column happens to hold the larger number decide the shade of the
others, and 30 hours would read paler than 30 %. Each of those ramps has its own legend
under the check box, labelled with the column it describes and written in that column's
unit (`h`, `h`, `%`), so no shade can be misread across columns; each ramp peaks on its
own column in the same way the two frames peak on their own table. Every legend runs
from the background of an empty cell on the left to the largest value on screen on the
right, and its tint follows the **square root** of the value, like the two analysis
tabs. A 0 cell (an unworkable point, a start no year needed), a point no year answered
and a frame without numbers stay plain, and clearing a box gives the plain table back
without touching the numbers, the exports, the pickers or an open graph; another scope,
percentile or curve re-scales the ramps to the table they now show.

The table is **not thrown away when an input moves**: it belongs to the settings, the record
and the plan it was computed with, so editing a task, importing another file or changing a
setting leaves it - and its graph - on screen, and an **amber strip** above it names what
moved (`simulated years 1000 -> 500`, `task "Install turbine": maximum wind 20 -> 25 m/s`,
`the metocean record is another one: ...`). The strip carries its own **Run Simulation**
button, which replaces the table and the strip together; re-ordering the tasks is
deliberately not a change (the same graph is the same downtime), and neither is a record
rebuilt from the same numbers, while a filled gap or a resampled grid is one.


**Linked** (on by default) is section 6.3: a finished operation forces the operations
that follow it to be workable for the influence period drawn from the record's own
distribution of D, and their first symbol outside that period continues the state it
finished in (equation 6.1). The period is a window in project time - it starts when the
operation stops and elapses with the clock - so a period drawn for a distant task can be
over before that task starts, which is step 6 of the example of figure 6.6 and leaves
only the cross-transition. Unchecking it runs the same operations without links - the
independent baseline - so the effect of a link can be read off by running both. The
relations the model cannot follow are **named instead of guessed at**: a finish-to-finish
relation and a task with two predecessors are refused with a message. A **start-to-start
relation is a modelled case**: the tasks it joins begin in the same timestep, so they are one
operation under the strictest limits of the group (§6.4.4, type 1) and the tab lists one curve
named after them (`Export cable + Install turbine`). A **coupled pair is a modelled case, not a note**: the two tasks are one chain
over their four joint workable states (section 6.4.3, table 6.1), so the pair only
advances while both can work, the second task starts the timestep the first ends, and
the wait of the pair is charged to the first one - which leaves the second at zero
downtime, the thesis's "the operation that follows operation B naturally has no
downtime" of figure 6.10. A coupling the joint chain cannot carry is refused by name as
well: a chain of three, a member that runs continuously, and a pair the record never has
workable together. A year that does not finish within ten simulated years is
**censored**: it is counted in the
summary and left out of the table rather than plotted as a zero. A thousand years of a
three-operation chain take a few milliseconds, which is why the tab reports what the run
cost and can afford to sweep a whole year of start dates - once a day or once an hour - in
sweep.

**Export table as...** writes the table on screen - whichever curve **Curve** selects - to a
CSV file: one row per downtime band, the probability and its two bounds as a **percentage with
two decimals**, exactly as the table prints them (`100.00`, not `1.0`). The proposed name says
which curve it holds (`downtime_total.csv`, `downtime_project.csv`, `downtime_<task>.csv`), and
it is proposed in the folder the analysed CSV was read from, falling back to the folder of the
last export. The status bar reports what was written.

**Show graph** draws the same three columns against the downtime: the cumulative probability as
a thick blue curve and the two edges of its 95 % band as a thin green and a thin red one, on a
probability axis of 0 - 100 % that can be read off the table beside it. The window carries the
tab's own **Curve** picker, start date and hour, so a curve can be changed without a new
simulation (it is another column of the same run) and another computed start re-reads that
day's and hour's run of the sweep and redraws both; a row of **check boxes** names every curve
next to a swatch of its colour and hides it alone, and a run the model refuses closes the
window rather than leave a picture of numbers that are gone.

The **Monthly Analysis** frame carries a pair of buttons of its own, and both need numbers
rather than a table: a run in memory, or the ones a project file kept. Its two pickers say
what the rows measure - the **Scope**, the whole project (the default) or one operation, and
the **Percentile**, P25 to P90 with P50 the default - and both are lookups into the run in
memory: no simulation, a new column at once. A reopened project keeps the numbers of one
percentile, the one it was saved at, so its scope picker reads them at once and only the
percentile picker waits for *Run Simulation*.
**Export table as...** writes the rows on screen - `12 × points per month` of them, the point
spelled out (`3 April`), the downtime and the window waiting time in hours to two decimals and
the workability in percent, as numbers and not as text, so the file can be summed and plotted
- proposing `monthly_project.csv` or `monthly_<task>.csv` in the folder of the analysed CSV (or
of the last export), and reporting the file in the status bar. **Show graph** opens the
**daily graph**: the model's year across the x axis in twelve month bands, and six curves per
point - P25, P50, P60, P70, P80 and P90 of the values that point collected, the median drawn
thicker, each curve behind its own check box. Its own **Metric** picker chooses the model's
**downtime** (the chosen hour's run picked out of every point of the sweep) or the hindcast's
own **window waiting time** and **workability** (measured on the record, one value per calendar
day and year); its own **Scope** picker chooses the whole project or one task. Every
combination is a lookup into the run that is already there - or into the curves a project
file kept, which is what lets *Show graph* open on a reopened project: nothing is simulated
again, and changing either picker redraws at once. A share always fills the 0 - 100 % axis,
hours get a round top about five grid lines above the tallest curve, 29 February is left out
because the model's year has 365 days, and a run the model refuses closes this window as
well.

| Field | Required | Example aliases |
|-------|----------|-----------------|
| timestamp | yes | timestamp, time, datetime, date |
| Hs (m) | no | hs, swh, wave_height, hsig |
| Tp (s) | no | tp, wave_period, peak_period, tpeak |
| wind (m/s) | no | wind, wind_speed, windspeed, ws |
| current (m/s) | no | current, current_speed, curr, vcar |

Environment Canada / MEDS mooring exports (`DATE`, `VWH$`, `VTPK`, `WSPD`, `VCAR`)
are recognised out of the box — `testfiles/c45159.csv` imports with all four
quantities bound.

Every variable except the timestamp can be bound to **"Not available"** when the
file does not contain it. The series then carries `None` for that variable, a
warning is recorded, and the operational limit that depends on it is skipped —
without wind data, for example, the wind limit is not applied. In code the same
is expressed with `column_map={"wind_speed": NOT_AVAILABLE}` (`None` also works).
Columns that cannot be detected automatically also default to "Not available".

The Hs/Tp sea-state table is only consulted when **both** Hs and Tp are available.

Validation reports missing/garbled values, non-monotonic timestamps, and gaps
(irregular sampling intervals). A gap is an error — the downtime model refuses a
record that has one — and **Fill gaps** on the import tab is how it is answered:
holes of up to a day are interpolated from their neighbours, wider ones are taken
from the record's other years at the same day and hour, and the samples of both
carry a warning that they are not measured.

## Core ABI

`core/include/markov.h` exports the linked model (section 6.3) as plain C:

```c
int markov_prepare(const unsigned char* workable, int n_ops, int n_samples,
                   const int* month, int step_minutes, const double* duration_hours,
                   const int* mode, const double* suspend_hours,
                   const double* resume_hours, const int* predecessor,
                   const int* coupled,
                   markov_model** out_model, int* report);
int markov_run(const markov_model* model, int n_years, int start_step,
               unsigned int seed, int linked, double* downtime_hours,
               double* total_downtime, double* project_hours,
               double* monthly_waiting_mean, double* monthly_waiting_sd,
               double* monthly_workability, int* report);
int markov_ecdf_table(const double* samples, int n, double step_hours, double alpha,
                      int tight, int max_rows, double* downtime, double* probability,
                      double* lower, double* upper);
int markov_start_step(int month, int day, int hour, int step_minutes, int* out_step);
int markov_monthly(const markov_model* model, int op,
                   double* pi1, double* p01, double* p11);
int markov_cross(const markov_model* model, int from_op, int to_op,
                 double* probabilities);
int markov_coupled(const markov_model* model, int from_op, int to_op,
                   double* probabilities, double* initial);
int markov_influence(const markov_model* model, int from_op, int to_op,
                     int* values, int capacity);
void markov_free(markov_model* model);
const char* markov_version(void);
```

`markov_prepare` estimates the whole sequence once - the monthly chains, the
cross-transitions of equation 6.1, the influence-period distribution of every pair and, for a
**coupled pair** (`coupled[op] = 1`), the joint four-state chain of section 6.4.3 - and keeps it
in the opaque model. `markov_run` then simulates `n_years` years from any
start date and writes the "dwt" array of Table 4.3: `n_years × n_ops` hours of downtime
with `NaN` for a year that did not finish, plus the total downtime, the project duration
and the model's own monthly workability and waiting time. `linked = 0` runs the same
operations without links, as the
independent baseline. `markov_ecdf_table` turns one sample per year into the table of
section 4.4 with its band (`tight = 1` selects Massart's sharper bound).
`markov_start_step` maps a calendar date to the timestep of the simulated year.

Every function returns `MARKOV_OK` or a negative error code, except `markov_free` and
`markov_version`; the ones that fill a buffer return the number of entries they need, so
a caller can size it by asking first. A coupling the model cannot carry is a code, not a
silent fallback: `MARKOV_ERROR_COUPLED` (`-5`) for a pair whose two operations are never
workable at the same timestep, and `MARKOV_ERROR_COUPLED_CHAIN` (`-6`) for two couplings
through one operation or a pair member that does not run in one go.

## Tests

```bash
python -m pytest tests -q
```

The tests that need the core library are skipped automatically until it is built
(`tests/test_bridge.py` and the core-backed half of `tests/test_linked.py`).
`tests/test_linked.py` pins the rules of sections 6.3.2 - 6.3.4 against records whose
answer can be counted by hand, including the worked example of figure 6.6
(`test_figure_6_6_the_period_covers_the_next_operations`,
`test_figure_6_6_a_period_that_ran_out_leaves_the_cross_transition`), and the coupled pair of
6.4.3: the joint record of two short operations counted by hand (the joint sequence
`3 3 2 0 1 3 3 3` from A `1 1 1 0 0 1 1 1` and B `1 1 0 0 1 1 1 1`, P([1 1] -> [1 1]) = 0.75),
a pair that finishes back to back, and the three couplings the joint chain cannot carry.
`tests/test_daily.py` pins the daily graph's two grids - the record's own waiting time and
workability counted per calendar day and year with 29 February left out, and the sweep's runs of
one hour - the six percentiles taken across a day's years, the points a month that cut every
month into equal parts (`month_points`, `points_of_year`) so the graph and the monthly table
describe the same days, and the JSON a project file keeps of those curves (`to_dict` /
`from_dict`, a missing number as `null`, a curve a file cannot draw refused rather than
half-read).
`tests/test_project.py` pins the project document: a window saved and reopened gives the same
record, the same plan (task for task, `to_dict()` against `to_dict()`) and the same table numbers,
an empty window writes `null` blocks, and a file with another version, a wrong block type, a
missing frame or a malformed curve is refused by name instead of half-loaded (the curve case
leaves the project open with an empty table).
`tests/test_preferences.py` pins what the window remembers between two runs: the document
lands in the user's own configuration folder on Windows, macOS and Linux (never beside the
executable, never needing an administrator), a missing, corrupt or newer file reads as the
defaults, an unwritable profile is reported instead of raised, and a folder that has since
gone away is not offered to a dialog. `tests/test_preferences_gui.py` drives the same
through the window: the geometry comes back (and stays on a screen when its monitor is
gone), *OK* in **Settings > Heatmap...** survives a restart, and a folder a dialog ended in
is where that family of dialogs opens next time. The suite points `MARINE_CONFIG_DIR` at a
temporary directory, so no test touches a developer's own profile.
`tests/test_gui_smoke.py` pins the menus as well: the **Simulation** menu sits after
*Activities*, *Run Simulation* wakes up only when there is both a record and a plan, the
settings dialog holds the four controls with help on every field and its label, the
**Settings** menu precedes the **Help** menu that closes the bar, *Heatmap...* recolours
every heat map (and only when accepted), the Downtime tab no longer carries a years / step /
linked / *Run* control of its own, and **Help** is always live: *About* names the author and the
version with a summary of at most 150 lines, *Licence* shows the `LICENSE` file character for
character without naming the folder it came from (and says where it looked when the file is
missing), and the two links open the addresses they name - or report where to go when no browser
takes them. Every item of the bar carries its own glyph and no title carries one, the four
items that start greyed out keep a disabled drawing of their own, and a palette change
repaints all sixteen.
`tests/test_icons.py` pins the drawings: sixteen of them, none blank, no two alike at
16 px, each with a disabled pixmap of its own, nothing clipped at any size a menu or a 4K
screen may ask for, and a disabled colour that keeps 3:1 contrast on a light menu and on a
dark one.

## Notes / limitations

- The chains are **first order**. The thesis's order test (Appendix C.3.1, seven
  limits) asked for order 6 on its first four - exactly the four of section 6.4 -
  and order 8 on the rest, and section 6.4's figures are drawn from such a model;
  `tools/check_case_study_ch6.py` measures what order 1 costs on the same record:
  nothing for C, +8 h for B and -15 h for D at P95, while A (`Hs <= 1 m`) loses
  about 78 / 324 / 352 h at P50 / P90 / P95. A higher order would change
  `estimate_markov` and the core's chain estimate together.
- The model is **monthly in its probabilities and yearly in `D`**: the transitions
  follow the calendar month of each timestep (section 6.2), while the influence
  periods are one empirical distribution per pair over the whole record.
- **Parallel operations are section 6.4.4 type 1 only.** The tasks a start-to-start
  relation joins are one operation whose limits are the strictest of the group (lowest
  wind, lowest current, workable only where every member is), walked by the same chain
  and the same estimator - the thesis's own type 1, which needs no new one. Type 2 of
  figure 6.11 (operations of different durations that run together while the weather
  allows it, re-deciding every timestep) is not implemented, nor is a finish-to-finish
  relation; the tab refuses both by name. A task follows at most one predecessor, so a
  group has one place in the plan. A coupled
  pair is one joint chain over its four workable states (section 6.4.3), first order
  like the single chains, and the wait it collects is charged to the first operation -
  so the second one is modelled at zero downtime, which is what figure 6.10 shows. A
  chain of three couplings is not expressible: the joint chain holds exactly two.
- The simulated year is a **fixed 365-day template**: a hindcast covering less than a
  year leaves the unsampled months with no chain at all, and the summary reports the
  years that could not finish as censored.
- The Activities tab lays the sequence out in **planned elapsed hours**: the Gantt
  knows nothing of the weather, so its bars are a plan, not a forecast. The Downtime
  tab is the weather-aware run over the whole chain.
- `estimate_markov` is kept as the **NumPy reference** the C++ estimator is tested
  against; the application itself no longer calls it.

## References:
- MSc_Thesis_Jolien_Rip_-_Probabilistic_Downtime_Analysis
