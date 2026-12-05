# Marine Operability Analysis 0.1.0 - release notes

First packaged release. The application is now distributed as a self-contained
build for Windows, Linux and macOS (Intel and Apple silicon): Python, Qt, numpy,
pandas and the C++ Markov core travel inside the archive, so a user needs no
Python, no Qt and no compiler.

## What is new in packaging

- **`packaging/marine_operability.spec`** - one PyInstaller recipe for the three
  platforms. It locates the built `markov` library (Release folders first,
  `MARINE_CORE_DIR` overrides), bundles `res/` (artwork + icon set), stamps the
  version into the bundle and the Windows file properties, uses
  `res/icons/app.ico` / `app.icns` when present, and produces a real `.app` with
  a Retina `Info.plist` on macOS.
- **`packaging/make_release.py`** - build, verify and package in one command:
  CMake (Release, retried with Ninja when the default generator is missing), the
  PyInstaller freeze, the bundle's own `--selftest`, then staging (`LICENSE`,
  `README.txt`, `install.sh` on Linux) and archiving into
  `releases/v<version>/<platform>/` with an updated `SHA256SUMS.txt` and a
  `build-info-<platform>-<arch>.txt` record of the Python / Qt / numpy / pandas
  versions the artifact was built with.
- **`packaging/build_windows.ps1`** and **`packaging/build_unix.sh`** - create
  `.venv`, install `gui/requirements.txt` + PyInstaller, and call the above, so
  a rebuild needs no globally installed tools.
- **`packaging/linux/install.sh`** - ships in the Linux archive: symlinks
  `~/.local/bin/marine-operability` (the name the desktop entry's `Exec=` uses),
  installs the hicolor icons and the `.desktop` file, and refreshes the caches.
- **`.github/workflows/release.yml`** - builds `windows-latest`, `ubuntu-22.04`,
  `macos-15-intel` and `macos-latest` (PyInstaller cannot cross-compile, so the
  macOS artifacts have to come from a Mac; `macos-13` is retired), merges the
  per-platform checksums and, on a `v*` tag, publishes a GitHub release. The two
  macOS legs give a native build for Intel and for Apple silicon, and both are
  optional - the arm64 runners are refused on a plan that does not include them,
  and Intel runners are slow to be granted - so a macOS runner that is slow or
  unavailable cannot hold back the Windows and Linux archives. Publishing is
  idempotent: a re-run adds the archive an earlier run could not build.

## Verification: `--selftest` and `--version`

A packaged build has no interpreter to inspect, so the launcher answers two
console questions before any window is created:

- `MarineOperability --version` prints the version.
- `MarineOperability --selftest` prints the version, whether the build is frozen,
  the folder the artwork was found in (how many of the icon sizes are there) and
  the resolved `markov` library with its reported model version. It exits
  non-zero when `res/` or the core library is missing, which is what a broken
  bundle looks like. Nothing in it needs Qt, a display or a data file.

`make_release.py` runs it on every frozen executable before packaging, so an
artifact that cannot start is never written to `releases/`.

## Supporting change in the bridge

`gui/app/bridge/markov_core.py` now also searches the PyInstaller locations -
`sys._MEIPASS`, `_MEIPASS/core` and the frozen executable's own folder - before
the checkout's `core/build`. Bundling the core as data therefore works for both
onedir and onefile builds, and a user can still drop a replacement library
beside the executable. `MARKOV_CORE_DIR` keeps overriding everything.

## Application

The functionality is the 0.1.0 source tree: metocean import with a preamble /
no-header aware CSV layout, gap filling and 1 h resampling, the exceedance and
Hs-Tp tables with their graphs and heat maps, the activity planner (task modes,
the four link kinds, coupled pairs, the Gantt / table / detail editing) and the
downtime run of the linked model with its ECDF table, monthly diagnostics, daily
graph and the single `.mopr` project document.

The model's documented limitations of the source apply unchanged: first-order
chains, a fixed 365-day template year, section 6.4.4 type 1 parallel operations
only (no finish-to-finish relation), at most one predecessor per task, and
couplings of exactly two tasks.

## Installing and removing

- **Windows**: unzip and run; delete the folder to remove it.
- **Linux**: `./install.sh` (under `~/.local`, `PREFIX=/usr/local` overrides).
  Remove with `rm ~/.local/bin/marine-operability`,
  `rm ~/.local/share/applications/marine-operability.desktop` and
  `rm ~/.local/share/icons/hicolor/*/apps/marine-operability.png`.
- **macOS**: drag `MarineOperability.app` to *Applications*; delete it to remove.

## Licence

GNU General Public License v3 - `LICENSE` is inside every archive, and
redistributing a build means shipping it along.
