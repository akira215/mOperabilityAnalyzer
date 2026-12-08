# Releases


## How to proceed to release

Here's the plan:

1. __Bump the version__ (`gui/app/__init__.py`: `0.3.0` → `0.3.1`) — this drives the bundle name, `--version`, the About dialog and the artifact names.
2. __Write the release notes__ (`releases/v0.3.1/RELEASE_NOTES.md`) — the workflow's `publish` job reads exactly that path for `gh release create --notes-file`.
3. __Add a download page__ (`releases/v0.3.1/README.md`) and refresh `releases/README.md`, matching what v0.3.0 carries.
4. __Build the Windows installer here before tagging__ (`INNO_SETUP_ISCC=%TEMP%\InnoSetup671\ISCC.exe`, `python packaging/make_release.py --version 0.3.1 --installer`) and exercise it: a silent install upgrades the copy already here, then `--selftest`, the `HKCU` marker and both shortcuts. The recipe stamps `APP_USER_MODEL_ID` on the shortcuts, which CI only proves by compiling.
5. __Commit, tag `v0.3.1`, push__ the commit and the tag — the tag push triggers `.github/workflows/release.yml`, which builds Windows (portable `.zip` + per-user installer `.exe`) / Linux / macOS and publishes the GitHub release.
6. __Watch the run__ to completion via the GitHub API (no `gh` CLI here) and verify the assets.
7. __Record the checksums__ — copy the published `SHA256SUMS.txt` into `releases/v0.3.1/` and push it.


## Current situation

Packaged builds of **Marine Operability Analysis**: each folder holds the
downloadable artifacts of one version, one subfolder per platform.

| Folder | What is in it |
| --- | --- |
| `v0.3.1/README.md` | the download page of the version (platforms, first start, `--selftest`) |
| `v0.3.1/RELEASE_NOTES.md` | what changed in 0.3.1 - the text of the GitHub release |
| `v0.3.1/windows/` | `MarineOperability-0.3.1-win-portable.zip` and the per-user `MarineOperability-0.3.1-win-installer.exe` |
| `v0.3.1/linux/` | `MarineOperability-0.3.1-linux-x64.tar.gz` |
| `v0.3.1/macos/` | `MarineOperability-0.3.1-macos-x64.tar.gz` (Intel; runs under Rosetta on Apple silicon) |
| `v0.3.1/SHA256SUMS.txt` | the SHA-256 of every asset of that version, the installer included |
| `v0.3.0/README.md` | the download page of the version (platforms, first start, `--selftest`) |
| `v0.3.0/RELEASE_NOTES.md` | what changed in 0.3.0 - the text of the GitHub release |
| `v0.3.0/windows/` | `MarineOperability-0.3.0-win-portable.zip` and the per-user `MarineOperability-0.3.0-win-installer.exe` |
| `v0.3.0/linux/` | `MarineOperability-0.3.0-linux-x64.tar.gz` |
| `v0.3.0/macos/` | `MarineOperability-0.3.0-macos-x64.tar.gz` (Intel; runs under Rosetta on Apple silicon) |
| `v0.3.0/SHA256SUMS.txt` | the SHA-256 of every asset of that version, the installer included |
| `v0.2.0/README.md` | the download page of the version (platforms, first start, `--selftest`) |
| `v0.2.0/RELEASE_NOTES.md` | what changed in 0.2.0 - the text of the GitHub release |
| `v0.2.0/windows/` | `MarineOperability-0.2.0-windows-x64.zip` |
| `v0.2.0/linux/` | `MarineOperability-0.2.0-linux-x64.tar.gz` |
| `v0.2.0/macos/` | `MarineOperability-0.2.0-macos-x64.tar.gz` (Intel; the arm64 leg was refused by the runner plan) |
| `v0.2.0/SHA256SUMS.txt` | the SHA-256 of every archive of that version |
| `v0.1.0/windows/` | `MarineOperability-0.1.0-windows-x64.zip` |
| `v0.1.0/linux/` | `MarineOperability-0.1.0-linux-x64.tar.gz` |
| `v0.1.0/macos/` | `MarineOperability-0.1.0-macos-x64.tar.gz` (Intel; the arm64 leg was refused by the runner plan) |
| `v0.1.0/SHA256SUMS.txt` | the SHA-256 of every archive of that version |

The **0.3.1**, **0.3.0** and **0.2.0** archives are produced by CI
(`.github/workflows/release.yml`) and attached to the GitHub release tagged with their
version, together with the `SHA256SUMS.txt` that run computes (the same list is committed
here); the **0.1.0** ones were built on this machine. On Windows that means two assets
since 0.3.0: the portable `.zip` and the per-user Inno Setup `.exe`, compiled from the
same staged folder.

Every bundle is self-contained: Python, Qt, numpy, pandas and the C++ Markov core
are inside it, so nothing has to be installed before starting the application.
Unpack the archive and run the executable - `README.txt` inside it says how, and
`MarineOperability --selftest` reports what the build carries without opening a
window.

Verify a download before running it:

```bash
cd releases/v0.3.1
sha256sum -c SHA256SUMS.txt        # Get-FileHash -Algorithm SHA256 on Windows
```

## How these were built

`packaging/make_release.py` (see [`packaging/README.md`](../packaging/README.md))
builds the C++ core, freezes the GUI with PyInstaller, runs the bundle's own
`--selftest`, and stages + archives the result here. On Windows it then compiles
`packaging/windows/marine_operability.iss` with Inno Setup into the per-user installer.
`.github/workflows/release.yml` runs exactly that on Windows, Linux and macOS runners,
because PyInstaller cannot cross-compile - the macOS `.app`, in particular, can only be
produced on a Mac.

Rebuilding one platform (from the repository root):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # Windows
./packaging/build_unix.sh                                              # Linux / macOS
```

Artifacts are large binaries produced from the sources in this repository, so
they are regenerated rather than edited - and they are *not* committed (see
`.gitignore`): `SHA256SUMS.txt` is what identifies them, and
`git tag v0.3.1 && git push origin v0.3.1` builds all three platforms and
attaches them to a GitHub release.
