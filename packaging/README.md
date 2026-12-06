# Packaging

Everything needed to turn the source tree into a folder a user can run without
installing Python, Qt or a C++ compiler.

| Path | What it is |
| --- | --- |
| `marine_operability.spec` | The PyInstaller recipe. One file for all three platforms: it finds the built `markov` library, bundles `res/`, stamps the version (`--version`), sets the icon and the Windows file properties, and builds a `.app` on macOS. |
| `make_release.py` | Builds the C++ core with CMake, freezes the GUI, runs the bundle's `--selftest`, stages `LICENSE` + `README.txt` (+ `install.sh` on Linux), archives everything into `releases/v<version>/<platform>/` and updates `SHA256SUMS.txt`. On Windows it also compiles the per-user Inno Setup installer from the same staged folder. |
| `build_windows.ps1` | Creates `.venv`, installs `gui/requirements.txt` + PyInstaller, then runs `make_release.py`. |
| `build_unix.sh` | The same for Linux and macOS. |
| `linux/install.sh` | Ships inside the Linux archive: symlinks `~/.local/bin/marine-operability`, installs the icons into the hicolor theme and the desktop entry. |
| `windows/marine_operability.iss` | The Inno Setup recipe: a per-user installer (no administrator rights) with an uninstaller, Start-menu and optional desktop shortcuts, and an "uninstall the older version first" check. `make_release.py` compiles it with `ISCC`. |
| `../.github/workflows/release.yml` | Runs `make_release.py` on `windows-latest`, `ubuntu-22.04` and `macos-15-intel`; the macOS leg is optional and builds the Intel archive (Apple silicon runs it under Rosetta). |

## Building locally

```powershell
# Windows (creates .venv, needs cmake + ninja or Visual Studio)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

```bash
# Linux / macOS
./packaging/build_unix.sh
```

Both end with a line per artifact:

```
Marine Operability Analysis 0.1.0 - windows-x64
  artifact   releases\v0.1.0\windows\MarineOperability-0.1.0-win-portable.zip  (61.4 MB)
  sha256     6f1c...
  installer  releases\v0.1.0\windows\MarineOperability-0.1.0-win-installer.exe  (17.2 MB)
  sha256     2a9e...
  checksums  releases\v0.1.0\SHA256SUMS.txt
  build info releases\v0.1.0\windows\build-info-windows-x64.txt
```

Useful switches (`python packaging/make_release.py --help`):
`--version X.Y.Z` (default: `gui/app/__init__.py`), `--no-build-core`,
`--onefile`, `--skip-selftest`, `--installer` (require the Windows installer)
and `--no-installer` (skip it). On Windows the installer is built automatically
when Inno Setup is found.

## What ends up in `releases/v<version>/`

```
releases/v0.1.0/
├── README.md                      user-facing download page
├── RELEASE_NOTES.md               what changed in this version
├── SHA256SUMS.txt                 one line per artifact, all platforms
├── windows/MarineOperability-0.1.0-win-portable.zip
├── windows/MarineOperability-0.1.0-win-installer.exe
├── linux/MarineOperability-0.1.0-linux-x64.tar.gz
├── macos/MarineOperability-0.1.0-macos-x64.tar.gz
└── <platform>/build-info-<platform>-<arch>.txt
```

A `.zip` on Windows (what users expect there) and a `.tar.gz` elsewhere: tar
keeps the symlinks and the executable bits inside a macOS `.app`. The Windows
`.exe` is the same portable folder wrapped in a per-user installer.

The artifacts are build output, not sources - regenerate them rather than
committing a new one by hand.

## Windows installer (per-user)

`make_release.py` also compiles `windows/marine_operability.iss` with Inno Setup
when it is available (`ISCC` on `PATH`, under `Program Files (x86)\Inno Setup 6`,
or named by `INNO_SETUP_ISCC`). The result needs **no administrator rights**: the
program goes to `%LOCALAPPDATA%\Programs\Marine Operability Analysis`, the
uninstall entry to `HKCU`, and the installer creates `unins000.exe` plus the
"Apps & features" entry, so it is removed like any other program.

When an installer finds a *different* version already installed it offers to
uninstall it first, runs the old uninstaller silently, and - if the user
declines - **stops** and asks them to uninstall it from Settings > Apps before
running the installer again. A silent install (`/VERYSILENT`) skips the question
and removes the old version itself. The installer is skipped (`--no-installer`,
or simply no Inno Setup) without touching the portable `.zip`; `--installer`
makes a missing Inno Setup an error, which is what CI uses.

## Verifying an artifact

Every build runs `--selftest` on the frozen executable before it is packaged, and
the same command works on a machine that never saw the build:

```bash
MarineOperability.exe --selftest        # Windows
./MarineOperability/MarineOperability --selftest   # Linux
./MarineOperability.app/Contents/MacOS/MarineOperability --selftest
```

It prints the version, whether the build is frozen, the folder the artwork was
found in, and the version of the C++ core; a non-zero exit code means the bundle
cannot run (a missing `res` folder or a missing `markov` library).

The Windows build is a *windowed* executable - it has no console of its own, so
`--version` and `--selftest` attach to the console of the terminal that started
it and print there (started from Explorer there is no terminal to print to, and
the answers are simply lost). The Qt libraries are imported only for the window,
so both commands still answer on a bare container that has none of Qt's system
libraries.

## Notes

- **macOS is built by CI, not here.** PyInstaller cannot cross-compile, so the
  `.app` comes from `.github/workflows/release.yml`, which builds it on
  `macos-15-intel` (x86_64; `macos-13` is retired and its jobs queue forever).
  That leg is optional, so a release is never held back by it, and Apple silicon
  runs the Intel build under Rosetta. The bundle is not signed or notarised: the
  first start needs right-click -> Open, or
  `xattr -dr com.apple.quarantine MarineOperability.app`.
- **Windows without Visual Studio.** `make_release.py` retries the CMake
  configure step with the Ninja generator, which is how it builds here.
- **Linux needs a Python with a shared library.** PyInstaller bundles
  `libpython<version>.so`, and Debian/Ubuntu's `/usr/bin/python3` is built without
  it ("Python shared library ('libpython3.13.so.1.0') was not found"). Either
  `sudo apt install libpython3.12` (the version PyInstaller reports) or build with
  a Python that ships it - `uv python install 3.12` then
  `PYTHON=~/.local/share/uv/python/cpython-3.12.16-linux-x86_64-gnu/bin/python3.12
  ./packaging/build_unix.sh` - or use `pyenv install 3.12` (`--enable-shared`). The
  GitHub runners have such a Python, which is why the workflow does not care.
- **Icons.** `res/icons/app.ico` and `res/icons/app.icns` are used when present
  (`python tools/build_icons.py` regenerates them); the spec still builds without
  them, just with the default icon.
- **Size.** Roughly 60-90 MB per archive: Qt, numpy and pandas dominate. The
  `markov` library and `res/` are a rounding error, so they are always bundled.
