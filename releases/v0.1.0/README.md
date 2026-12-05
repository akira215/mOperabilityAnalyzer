# Marine Operability Analysis 0.1.0

First packaged release: the application is shipped as a **self-contained
folder** - Python, Qt, numpy, pandas and the C++ Markov core are inside it, so
there is nothing to install before starting it.

## Download

| Platform | File | Notes |
| --- | --- | --- |
| Windows 10 / 11 (x64) | `windows/MarineOperability-0.1.0-windows-x64.zip` | unzip anywhere, run `MarineOperability.exe` |
| Linux (x64) | `linux/MarineOperability-0.1.0-linux-x64.tar.gz` | untar, run `./MarineOperability/MarineOperability` or `./install.sh` for a menu entry |
| macOS 11+ (Intel) | `macos/MarineOperability-0.1.0-macos-x64.tar.gz` | untar, open `MarineOperability.app`; Apple silicon runs this build under Rosetta |

The macOS archive is built by CI on an Intel runner. If a platform's archive is
missing here, its runner was unavailable in the publishing run - re-running the
workflow adds it without touching the others.

`SHA256SUMS.txt` holds the checksum of every archive:

```bash
sha256sum -c SHA256SUMS.txt
```

On Windows: `Get-FileHash -Algorithm SHA256 windows\MarineOperability-0.1.0-windows-x64.zip`.

## First start

- **Windows** - the build is unsigned, so SmartScreen shows *Windows protected
  your PC*: **More info** -> **Run anyway**. Nothing is installed and no
  registry key is written; the folder *is* the application.
- **Linux** - `chmod +x MarineOperability/MarineOperability` if your unpacker
  dropped the mode, then `./install.sh` for the launcher, icon and desktop entry
  (under `~/.local`).
- **macOS** - the app is not code-signed or notarised: right-click -> **Open**
  once, or `xattr -dr com.apple.quarantine MarineOperability.app`.

## Checking the download without a window

Every archive was verified with this before it was packaged, and it works on any
machine:

```bash
MarineOperability.exe --selftest                              # Windows
./MarineOperability/MarineOperability --selftest              # Linux
./MarineOperability.app/Contents/MacOS/MarineOperability --selftest
```

It prints the version, whether the build is frozen, where the artwork was found
and the version of the C++ core; a non-zero exit code means the bundle cannot
run. `--version` prints just the version number.

## What it does

Import a metocean time series (CSV), look at its exceedance and Hs / Tp
distributions, plan a sequence of activities with their weather limits and
links, and run the linked Markov model to get the downtime distribution of the
whole operation. The complete description - the CSV format, the gap handling,
the plan's link kinds and the model - is in the repository's `README.md`.

## Notes and limitations of 0.1.0

See `RELEASE_NOTES.md` beside this file: the model's limits (first-order chains,
365-day template year, type 1 parallel operations, two-task couplings) apply to
this build exactly as to the source.
