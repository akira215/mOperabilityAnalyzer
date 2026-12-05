# Active Context

## Current Work Focus

**Packaging: v0.1.0 is built and verified for Windows and Linux** (`releases/v0.1.0/`).
The app ships as a self-contained *onedir* bundle: Python, Qt, numpy, pandas, the
C++ `markov` library and `res/` are inside it. **395 tests green.**

## Last Session - a self-contained app

- **`gui/app/main.py`** - `--version` / `--selftest` before any window exists;
  `selftest()` prints version / frozen / `res` folder / artwork count / core library and
  version, and exits non-zero when the bundle is unusable. `_attach_console()` makes a
  *windowed* Windows build print into the console of the process that started it
  (`AttachConsole(-1)` + `CONOUT$`). The Qt imports are **optional** (try/except):
  without Qt only the window is unavailable, the console answers still work - that is
  what lets the release gate run on a bare container.
- **`gui/app/resources.py`** - Qt imported *inside* `icon_sizes()` / `app_icon()` only
  (module level is Qt-free), so `--selftest` works where `libglib-2.0.so.0` is missing.
- **`gui/app/bridge/markov_core.py`** - `_search_dirs()` also looks in `sys._MEIPASS`,
  `_MEIPASS/core` and the frozen executable's folder.
- **`packaging/`** - `marine_operability.spec` (binaries = the core, datas = `res/`,
  icon, Windows `VSVersionInfo`, macOS `BUNDLE`, ONEFILE switch, and a hard error when
  the core is missing), `make_release.py` (CMake + Ninja fallback, PyInstaller,
  `--selftest` gate, staging with `LICENSE` / `README.txt` / `install.sh`, zip or tar.gz,
  merged `SHA256SUMS.txt`, build-info), `build_windows.ps1`, `build_unix.sh`,
  `linux/install.sh`, `README.md`.
- **`.github/workflows/release.yml`** - windows-latest, ubuntu-22.04, macos-13 and
  macos-14 build + upload; a `publish` job merges the checksums and runs
  `gh release create`.
- **`releases/`** - `README.md`, `v0.1.0/README.md`, `RELEASE_NOTES.md`,
  `SHA256SUMS.txt`; the archives themselves are git-ignored build output.
- **Verified** - Windows zip (75.1 MB, `d5ccf353...`) and Linux tar.gz (72.8 MB,
  `ae209b3c...`) hash to their `SHA256SUMS.txt` lines; both `--selftest` pass from a
  *relocated* extraction (Linux inside WSL with no Qt libraries at all); `install.sh`
  installs launcher + 8 icons + desktop entry under a fake `$HOME`; the Windows bundle
  opens its window and survives 8 s. `python -m pytest tests -q` -> 395 passed.

## Active Decisions

- **onedir by default** - starts faster and can be inspected; `MARINE_ONEFILE=1` gives
  the single-file build.
- **The console answers must never need Qt** - the selftest is the release gate and
  runs on a container with no `libGL` / `libglib`; a window is the only thing that may
  require them.
- **`--selftest` is the gate** - `make_release.py` refuses to package a bundle it
  cannot run, so a broken artifact never reaches `releases/`.
- **The core and `res/` travel as PyInstaller data** - `sys._MEIPASS` lookup is what
  makes the frozen build find them.
- **No binaries in git** - archives are rebuildable; `SHA256SUMS.txt` identifies them.
- **Shell scripts must be LF** (`.gitattributes`) - a CRLF `build_unix.sh` dies on
  `set -eu` under `dash`.
- *(kept)* A session is one `.mopr`; restore order is the dependency order; one source
  of truth per concept; a group is the cluster, not the link.

## Blockers / Known Limits

- **macOS is CI-only** - PyInstaller cannot cross-compile, so the `.app` cannot be
  produced (or verified) here; `release.yml` itself has never run.
- **Linux needs a Python with a shared libpython** - Debian's `/usr/bin/python3` fails
  with *"Python shared library ('libpython3.13.so.1.0') was not found"*; `uv python
  install 3.12` (or `pyenv --enable-shared`) is the workaround, documented in
  `packaging/README.md`.

## Next Steps

1. Push the tag and let the workflow produce + verify the macOS artifacts (then fix
   whatever the runners complain about).
2. Module E type 2 (`roadmap.md` §2, figure 6.11) - unchanged, see `progress.md`.
