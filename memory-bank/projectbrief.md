# mOperabilityAnalyzer

Marine operability analysis: given a metocean hindcast (Hs, Tp, wind speed, sometimes current - one
row per timestamp at a constant interval) and an ordered, linked list of activities with their
operational limits, work out how often that sequence of operations can actually be carried out.

- **Metocean input** - a CSV whose *layout the user declares*; the timestamps must be evenly
  spaced, gaps / NaN / ordering are checked and reported, and gap filling or resampling to 1 h are
  offered as explicit actions on the loaded series.
- **Activities** - per task: an Hs-Tp operability table, a maximum current speed, a maximum wind
  speed, and the hours the operation needs (in one go, or as work hours collected between stops
  with suspend / resume costs). The list is ordered and linked: what has to happen before what.
- **Computation** - the linked Markov-chain model of the thesis (sections 6.3 and 6.4.3) in C++:
  one 2-state chain per operation (month by month), the influence a finished operation has on the
  ones that follow it, one **joint four-state chain** per coupled pair, and one simulated year per
  sample of the downtime distribution. Fed by frequencies counted from the hindcast (no
  probabilities handed in from Python).
- **GUI** - PySide6, thin: it gathers and validates the inputs, drives the core through `ctypes`,
  and presents the analyses.

## Identity

- Repository / workspace folder `mOperabilityAnalyzer`; the user-facing identity installed by
  `gui/app/resources.py` is **marine-operability** (*Marine Operability Analysis*) - window title,
  Linux desktop entry, Windows AppUserModelID.
- Windows, macOS and Linux from one PySide6 code base; the compute core is portable C++17 with a
  plain C ABI, built with CMake.
- Licence: **GNU General Public License v3** - `LICENSE` at the repository root (tracked).

## Delivered

Five tabs: metocean import (CSV layout step, per-variable column binding, quality checks, in-memory
row deletion, gap filling, *Resample to 1 h*; the file verbs - *Import Data*, *Headers & data rows*,
*Save Metocean data* - sit in the **Metocean data** menu, not on the tab), an exceedance range table with
its curves, a joint Hs-Tp frequency table, an Activities tab (one `TaskSequence` seen as a painted
Gantt, a table and a detail panel, each task carrying an Hs-Tp grid; *Open Sequence* / *Save
Sequence* sit in the **Activities** menu, and an opened plan brings the tab to the front) and a
**Downtime** tab that
runs the linked model of the whole sequence - coupled pairs included, as one joint four-state chain
- as a **start-date sweep**: the **Simulation** menu's *Simulation Settings...* holds the simulated
years, the timestep, the linked mode and how many runs a day (1 - 24), *Run Simulation* sweeps every
day of the year at those hours, and the tab prints the downtime table of the selected day with its
95 % DKW band, plus *Export table
as...* and *Show graph*. `progress.md` has the detail.

## Not Built Yet

`roadmap.md` specifies these, with the thesis rule behind each, the decisions and the acceptance
criteria:

- **Module E - parallel operations** (thesis 6.4.4): the model follows finish-to-start and coupled
  pairs only. Type 1 (same start, same duration) is a single chain on the combined limits; type 2 is
  a four-state chain the thesis itself leaves as a recommendation.
- **One project file** holding metocean data, activities and the downtime computation, with a
  matching load.

Also open, not yet specified: **higher-order chains** (the thesis's order test kept order 6 / 8;
this application is order 1 and `tools/check_case_study_ch6.py` prices it), a read-only timestep
spin, additional raw input formats (other delimiters, Excel workbooks)
and an image / Excel export, packaging (PyInstaller spec, Linux install helper), a bigger icon
master, and validation of the range tables and monthly statistics against the reference workbooks.
Known issues and data caveats are in `progress.md`.

## Memory Bank

`progress.md` - what works, what is left, known issues. `roadmap.md` - the open features, as
specifications. `systemPatterns.md` - architecture, technical decisions, component map, critical
paths. `techContext.md` - stack, setup, commands, constraints. `productContext.md` - why the
product exists. `activeContext.md` - current focus, decisions, next steps.
