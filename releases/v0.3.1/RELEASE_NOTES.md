# Marine Operability Analysis 0.3.1 - release notes

Fourth packaged release. Three changes to the application itself since 0.3.0: the
exceedance and Hs / Tp tabs can describe **a part of the year** instead of the whole
record, the gap filler and the resampler can no longer **invent a negative** height,
period or speed, and the **Windows task-bar icon** is ours in every kind of build - a
source run, an install and the portable `.zip`. Nothing else moved: the linked Markov
model of thesis sections 6.3 / 6.4.3 and its limits (first-order chains, 365-day template
year, two-task couplings, type 1 parallel groups, no finish-to-finish, Module E type 2
open) are exactly as in 0.3.0, no file format changed, and `PROJECT_VERSION` stays 1.

## A season instead of the whole year (tabs 2 and 3)

The exceedance table and the Hs / Tp joint table now describe **the part of the year you
choose** with a **Begin** / **End** pair beside their step:

- each field holds a **day of the year, never a year**: it opens a month grid whose own
  header is the month name with a *Prev* / *Next* pair, so December wraps to January, and
  the grid is drawn for a leap year, so **29 February** can be picked;
- the table opens on the whole record - `1 January` to `31 December`; *Begin* means
  00:00:00 of its day and *End* 23:59:59 of its, and a *Begin* pushed past *End* becomes
  that end, i.e. a period of exactly one day;
- only the samples whose own month / day fall inside are counted, **of every year of the
  file** - so a two-week period mixes those two weeks of all twenty years, and the bands
  follow the narrowed maximum (the band convention still walks from 0 to the largest
  sample on screen, so a season of calm gets its own finer rows);
- the line under the table names the days, the status bar names them in an export, an
  open graph carries them in its title, and the **file name carries them too** -
  `hs_exceedance_1Jan-31Dec.csv`, `hs_tp_table_1Jan-15Jan.csv` - so two periods cannot
  overwrite each other;
- **each tab keeps its own period**: tab 3 can describe a season while tab 2 still reads
  the whole record. A period is view state - it is not written into a `.mopr`, and it is
  kept across a re-bind or a deleted row like the band step.

Fixed in passing: a record holding one unparseable timestamp used to crash tab 2 on
pandas 3, where a `NaT` reads a float month with `NaN` and `np.bincount` refuses it; the
mask now drops such a sample and the month is cast to an integer afterwards.

## A spline that cannot invent a negative

A height, a period and a speed cannot be below zero, but a not-a-knot cubic through a
hindcast rings: where a calm sits between two heavier seas the *invented* samples dip
under the axis (the NOAA hourly grid invented 1 520 of them), and the borrowed-value fill
could sum below zero as well. Now every invented sample is read through a floor at zero
that is **reached tangentially** instead of being cut off on the line:

- a thin band - `1e-3` of the quantity's own largest measured magnitude, so in metres,
  seconds or m/s - eases a value onto zero with a zero slope (a cubic shoulder), so a calm
  stretch touches the axis and comes back up without a corner, while a value well above
  the floor is left exactly as the spline made it;
- it applies to **all three fill methods** (the small-gap spline, the wide-gap borrow from
  other years, the ramp) and to **Resample to 1 h**;
- the 24 h spline fill still keeps a hole inside its two ends, but only when that bracket
  is entirely above zero - a bracket touching or crossing zero keeps the tangential floor,
  so 0 is genuinely reached;
- **measured samples are untouched**: only *Remove Negatives* clears a measured negative,
  which is what it is for.

## The task-bar icon is ours in every build

Windows draws a task-bar button from the executable that hosts the window unless the
process declares an explicit **AppUserModelID** - and Microsoft requires that id to be
mirrored on the shortcut that launches the app. 0.3.0 set an id unconditionally, so the
installed build (whose shortcuts carried none) fell back to Explorer's *default* icon,
while a source run (`python gui/main.py`) showed Python's. The rule is now one case each:

- a **source run** (not frozen) sets the id, so `python.exe` cannot own the button and the
  icon is the window icon - ours;
- an **installed** build sets it too, and the installer writes the same value as an `HKCU`
  marker and stamps it on **both** launching shortcuts, so the shell draws the button from
  the shortcut;
- a **portable `.zip`** sets no explicit id: it ships no shortcut to pair one with, and
  its `.exe` already embeds `app.ico`, which is exactly the fallback the shell then uses.

`packaging/make_release.py` reads `APP_USER_MODEL_ID` out of `gui/app/resources.py` (with
the same regex as the version, so the build tooling never imports PySide6) and passes it
to Inno Setup as `/DAppUserModelId`; `INNO_SETUP_ISCC` still names the compiler.

## Tests and verification

- `python -m pytest tests -q` -> **549 passed, 0 skipped** (~13 s), 35 more than 0.3.0:
  the yearless period on both tables, the tangential floor in all four places, the
  install marker that decides the task-bar case, and the two tabs' Begin / End fields.
- `./core/build/markov_selftest.exe` -> **all checks passed**; no file under `core/`
  changed in this cycle.
- Every artifact still runs its own `--selftest` before it is archived, so a bundle that
  cannot start is never published.
- The Windows installer is **built here before the tag** with the same Inno Setup 6.7.1
  the runner carries (`INNO_SETUP_ISCC`) and exercised: a silent install upgraded the
  0.3.0 copy already on this machine (its uninstaller ran first, `DisplayVersion` then
  reads `0.3.1`), the installed `--selftest` reports `0.3.1`, frozen, artwork 10/10 and
  core `thesis-6.4/1.1`, the `HKCU` marker reads `MarineOperabilityAnalysis.GUI`, and both
  Start-menu shortcuts exist with `System.AppUserModel.ID` set - so the recipe change that
  stamps the id is exercised, not merely reviewed.

## Upgrading from 0.3.0

Run `MarineOperability-0.3.1-win-installer.exe`: it finds the 0.3.0 install, offers to
remove it first (a silent install takes that path without asking) and waits until its
uninstall key is gone before writing a file. A portable 0.3.0 folder knows nothing about
the installer - delete it by hand if you keep both.

Documents are untouched: a `.mopr` written by 0.1.0, 0.2.0 or 0.3.0 opens unchanged, and
so do task plans (`.json`) and metocean CSVs. What *is* new is in the numbers: a period
narrower than the year changes the exceedance and Hs / Tp tables it describes, and a gap
fill no longer puts an invented negative sample under the axis.

## Installing and removing

- **Windows, installer**: run `MarineOperability-0.3.1-win-installer.exe` and follow the
  wizard; no administrator rights are requested. Remove it from **Settings > Apps >
  Marine Operability Analysis**.
- **Windows, portable**: unzip and run `MarineOperability.exe`; delete the folder to
  remove it. The build is unsigned, so SmartScreen shows *Windows protected your PC* the
  first time: **More info** -> **Run anyway**.
- **Linux**: untar, run `./MarineOperability/MarineOperability`, or `./install.sh` for a
  launcher, the hicolor icons and a desktop entry under `~/.local`
  (`PREFIX=/usr/local` overrides).
- **macOS**: untar and drag `MarineOperability.app` to *Applications*; delete it to
  remove. The archive is not code-signed or notarised - right-click -> **Open** once, or
  `xattr -dr com.apple.quarantine MarineOperability.app`. The Intel build also runs on
  Apple silicon under Rosetta.

Every archive is self-contained (Python, Qt, numpy, pandas and the C++ Markov core are
inside it), and the installer wraps exactly that folder - so both Windows assets hold
the same application.

## Licence

GNU General Public License v3 - `LICENSE` ships inside every archive and inside the
installed folder, and redistributing a build means shipping it along.

## The assets

| Platform | Asset | |
| --- | --- | --- |
| Windows 10 / 11 (x64) | `MarineOperability-0.3.1-win-installer.exe` | per-user install, uninstaller, no admin |
| Windows 10 / 11 (x64) | `MarineOperability-0.3.1-win-portable.zip` | unzip and run |
| Linux (x64) | `MarineOperability-0.3.1-linux-x64.tar.gz` | untar, run, or `./install.sh` |
| macOS 11+ (Intel) | `MarineOperability-0.3.1-macos-x64.tar.gz` | untar, open the `.app` (Rosetta on Apple silicon) |

`SHA256SUMS.txt` covers every asset including the `.exe`, and it is generated by the
publishing run from the very files it uploads. `macos-x64` is still `optional` in the
workflow: an Intel runner that is not granted leaves that archive out without holding the
release back, and a re-run adds it.
