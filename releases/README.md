# Releases

Packaged builds of **Marine Operability Analysis**: each folder holds the
downloadable artifacts of one version, one subfolder per platform.

| Folder | What is in it |
| --- | --- |
| `v0.1.0/windows/` | `MarineOperability-0.1.0-windows-x64.zip` |
| `v0.1.0/linux/` | `MarineOperability-0.1.0-linux-x64.tar.gz` |
| `v0.1.0/macos/` | `MarineOperability-0.1.0-macos-x64.tar.gz` (Intel) and `MarineOperability-0.1.0-macos-arm64.tar.gz` (Apple silicon) |
| `v0.1.0/SHA256SUMS.txt` | the SHA-256 of every archive of that version |

Every bundle is self-contained: Python, Qt, numpy, pandas and the C++ Markov core
are inside it, so nothing has to be installed before starting the application.
Unpack the archive and run the executable - `README.txt` inside it says how, and
`MarineOperability --selftest` reports what the build carries without opening a
window.

Verify a download before running it:

```bash
cd releases/v0.1.0
sha256sum -c SHA256SUMS.txt        # Get-FileHash -Algorithm SHA256 on Windows
```

## How these were built

`packaging/make_release.py` (see [`packaging/README.md`](../packaging/README.md))
builds the C++ core, freezes the GUI with PyInstaller, runs the bundle's own
`--selftest`, and stages + archives the result here. `.github/workflows/release.yml`
runs exactly that on Windows, Linux and macOS runners, because PyInstaller cannot
cross-compile - the macOS `.app`, in particular, can only be produced on a Mac.

Rebuilding one platform (from the repository root):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1   # Windows
./packaging/build_unix.sh                                              # Linux / macOS
```

Artifacts are large binaries produced from the sources in this repository, so
they are regenerated rather than edited - and they are *not* committed (see
`.gitignore`): `SHA256SUMS.txt` is what identifies them, and
`git tag v0.1.0 && git push origin v0.1.0` builds all three platforms and
attaches them to a GitHub release.
