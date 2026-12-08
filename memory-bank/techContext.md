# Tech Context

## Stack

- **C++17** - the Markov core (`core/src/model.cpp`, `simulate.cpp`, `api.cpp`): a portable shared
  library implementing the *linked* model of thesis sections 6.3 and 6.4.3. Plain C ABI
  (`extern "C"`, no `__stdcall` / `__declspec`), CMake >= 3.15 (`core/CMakeLists.txt`,
  `POSITION_INDEPENDENT_CODE ON`), standard library only.
- **Python 3.10+** - GUI and glue: **PySide6** (Qt 6, `QtWidgets` + `QtCharts`, both in the wheel,
  so `gui/requirements.txt` needs no extra line), **pandas** + **numpy**, and **ctypes** (stdlib)
  for the core.
- **pytest** - the suite in `tests/`, run headless (`QT_QPA_PLATFORM=offscreen` is set there;
  `app/main.py` undoes it for the real GUI, see `systemPatterns.md`).
- **Licence GPL-3.0** - `LICENSE` at the root. Nothing constrains the choice: PySide6 is LGPL,
  QtCharts ships in the same wheel and the icon builder needs no Pillow.
- **Inno Setup 6** - only for the Windows installer (`packaging/windows/marine_operability.iss`),
  compiled by `make_release.py` through `ISCC.exe` (pre-installed on `windows-latest`; locally
  name it with `INNO_SETUP_ISCC`, or install it under `Program Files (x86)\Inno Setup 6`). The
  portable `.zip` needs nothing beyond PyInstaller. Since 0.3.0 it is installed **on this
  machine too** - 6.7.1, the version the runner carries, per-user under
  `%TEMP%\InnoSetup671` - so `INNO_SETUP_ISCC=%TEMP%\InnoSetup671\ISCC.exe` compiles the
  recipe and `ISCC` output can be read here instead of guessed from CI. Gotcha: a `[Code]`
  continuation line may not begin with `#13#10` - the preprocessor reads a leading `#` as a
  directive and aborts with "Unknown preprocessor directive" (use the `NewLine` constant).

## Legacy / Reference (git-ignored)

- `docs/` - the old `Downtime/` folder, *moved* rather than deleted: `Markov.cpp` / `Markov.h`, the
  built 32-bit `Markov.dll`, the `.xlsm` workbook, the `Markov.py` prototype and the MSc thesis PDFs;
  nothing in it is imported by the app. `testfiles/` holds the reference data and statistics.

## Development Setup (verified on this machine)

- Python **3.14.7**; numpy 2.5.5, pandas 3.1.1, PySide6 6.12.0, pytest 9.2.0.
- CMake **4.5.1**, MinGW-w64 **g++ 16.2.0** (MSYS2 UCRT64) and **Ninja 1.13.2**. No MSVC, so the
  default generator is unavailable: configure with `-G Ninja`. The core is built here
  (`core/build/libmarkov.dll` + `markov_selftest.exe`), so the bridge tests really load the library.

## Commands

- Build the core: `cmake -S core -B core/build -G Ninja -DCMAKE_BUILD_TYPE=Release`, then
  `cmake --build core/build`.
- Core self-test: `./core/build/markov_selftest.exe`.
- Run the GUI: `python gui/main.py` (from the repository root).
- Tests: `python -m pytest tests -q`.
- Icons, after changing `res/marine_operability.png`: `python tools/build_icons.py` (writes
  `res/icons/png`, `app.ico`, `app.icns`, `macos/app.iconset`; needs PySide6 only).
- The thesis's checks, after changing the estimator, the mask or the core's chains:
  `python tools/check_case_study_ch6.py` (section 6.4 - the four limits of 6.4.1 on the NOAA 41010
  record, figures 6.7 - 6.9 for the model *and* for the record walked hour by hour, figure 6.10 as
  the coupled pair modelled, and what order 1 costs; ~1.5 s) and `python
  tools/check_case_study_ch7.py` (chapter 7, tables 7.1 / 7.3 and the cycle on the P9 record; ~1 s).
  The first needs `testfiles/noaa/Noaa41010h1990-2011.csv`, which
  `python tools/merge_noaa_hindcast.py` builds from the 22 yearly `.txt.gz` files - one row per
  hour, with `timestamp` naming the **hour** and the minute the observation was read at kept in
  `mm`. That rule is what keeps the axis fillable: *Fill gaps* puts a sample back on the record's
  own grid, so an axis mixing 30 min and 1 h steps has none and the tab refuses it in so many words
  (`gap_fill_refusal`).
- `python tools/check_downtime_against_record.py` - a model table beside the record's waiting time.

## Constraints

- **The only file the application writes by itself is the user's own `preferences.json`**, in the
  per-user configuration folder (`app/preferences.py`: APPDATA / `Application Support` /
  `XDG_CONFIG_HOME`, overridden by `MARINE_CONFIG_DIR`, which the suite points at `tmp_path`). It
  writes no registry and no file beside the executable, so an install needs no administrator; on
  Windows it only *reads* one `HKCU` marker (`Software\Marine Operability Analysis\AppUserModelID`)
  that the installer writes, which is how it knows an AppUserModelID-carrying shortcut exists
  (only a portable build falls back to the embedded exe icon; a source run sets the id for its
  window icon). The
  tests get a fresh profile per test, so a developer's own window position can never change a result.
- **The hindcast interval is assumed constant** and *is* the model's timestep:
  `linked.timestep_minutes()` picks the nearest divisor of 1440 (a 3-hourly file gives a 3-hour
  step), every duration / waiting time / influence period is counted in those steps, and
  `linked_inputs` **refuses** any other step (`LinkedModelError`) because the chains were counted
  between the file's own samples. A duration is rounded *up* to a whole step, so a 4 h operation in
  a 6-hourly record is 6 h of work. Loading never resamples: gap filling and *Resample to 1 h* are
  explicit actions on a loaded series.
- **No SciPy, and it stays that way**: `gui/requirements.txt` is PySide6 + pandas + numpy, so the
  `interp1`-style spline is a not-a-knot cubic solved by a tridiagonal sweep in numpy - one
  implementation shared by the gap filler and the resampler, pinned against MATLAB's own values.
- **A gap is measured by what is missing, not by the step it shows**: `Gap.duration` / `Gap.hours`
  are `span - interval` (the hole), `Gap.span` keeps the distance between the two observed
  neighbours, and `Gap.is_wide` is the one thing that decides how a hole is filled. There is no
  limit any more: `DEFAULT_GAP_LIMIT_HOURS`, `MAX_GAP_LIMIT_HOURS`, `RAMP_GAP_HOURS`, the *Longest
  gap* spin and its raise-the-limit question were deleted with the two-method fill.
- **The core estimates and simulates**: `markov_prepare` counts the chains (`Pi1` / `P01` / `P11`),
  the cross-transitions of equation 6.1, the influence-period distribution of every pair and the
  joint chains of the coupled pairs; `markov_run` walks the sequence.
  `analysis/operability.py` keeps `estimate_markov` only as the NumPy reference the C++ estimator
  is tested against.
- **The simulated year is a fixed 365-day template** (non-leap), so a start date maps to one
  timestep and every year has the same number of steps. A year that cannot finish inside ten
  simulated years is **censored** (NaN) instead of being invented.
- **Finish-to-start and coupled pairs only**: start-to-start, finish-to-finish links and a task
  with two predecessors are refused by name; a coupled pair is one joint four-state chain
  (section 6.4.3), first order like the single chains, whose wait is charged to the first operation
  - so the second one is modelled at zero downtime. A chain of three couplings, a member that runs
  continuously and a pair the record never has workable together are refused as well (`-5` / `-6`).
  Parallel operations (section 6.4.4) are not implemented.
- **A `DatetimeIndex` holding a `NaT` reads a float month with NaN on pandas 3** (older pandas gave
  -1): mask first, cast to int afterwards - `np.bincount` refuses a float array, which used to crash
  tab 2 on a record with one unparseable timestamp (`period_mask` + the month count of
  `monthly_exceedance` do it that way).
- **MinGW + Python 3.8+**: a DLL's dependencies are not found through `PATH`, so
  `core/CMakeLists.txt` applies `-static` under `if(MINGW)` and the bridge also registers the
  library directory with `os.add_dll_directory`. The filename is platform-specific (`markov.dll`,
  `libmarkov.dll`, `libmarkov.so`, `libmarkov.dylib`); the bridge searches the build directories or
  honours `MARKOV_CORE_DIR`.

## Working Habits (learned the hard way)

- **Never name a widget method after a Qt virtual**: Qt calls the base virtual itself, so a Python
  override with another signature raises *"Error calling Python override of QDialog::metric()"* the
  first time the window is painted. `DailyChartDialog.metric_name()` (the *Metric* combo reader) is
  `metric_name` for that reason - `metric(QPaintDevice.PaintDeviceMetric)` belongs to `QPaintDevice`.
  Watch the same trap for `size`, `text`, `height`, `width`, `font`, `layout`.
- Capture command output with `[System.IO.File]::WriteAllText(..., UTF8Encoding($false))`: in
  PowerShell 5.1 `>` writes UTF-16 and `Set-Content` / `Out-File` may add a BOM.
- Never rewrite a source file through a shell pipe (`(Get-Content x) -replace ... | Set-Content x`
  once truncated a test file); edit one region at a time and check `git diff` after every batch.
- An empty tool result is a failure, not a fact - retry through another mechanism before
  concluding anything about the files.
- Headless Qt: `close()` + `deleteLater()` + `processEvents()` on every widget a test builds, or
  interpreter exit may abort (`0xC0000409`). The abort is **intermittent on Windows** (also
  `0xC0000005`) and happens *after* pytest prints `N passed` - a green run can still exit
  non-zero, so read the summary line, not the exit code.
