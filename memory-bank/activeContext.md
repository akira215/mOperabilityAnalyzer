# Active Context

## Current Work Focus

**Windows packaging reworked for the next release.** Windows now ships two assets:
`MarineOperability-<ver>-win-portable.zip` (renamed from `-windows-x64`) and a
per-user `MarineOperability-<ver>-win-installer.exe` built with Inno Setup - no
administrator rights, an uninstaller and an "uninstall the older version first"
check. The `macos-arm64` leg is gone; macOS is Intel only (`macos-x64`, Rosetta on
Apple silicon). Validated locally: `py_compile`, `--help`, workflow YAML parse. The
`.iss` compiles only in CI (Inno Setup is not installed here).
**514 tests green** (`python -m pytest tests -q`, ~12 s; exit code after the summary
line can be non-zero - pre-existing Qt/core teardown).

## Last Session - packaging: portable zip + per-user installer

- `packaging/make_release.py` - `artifact_name()` -> `-win-portable`;
  `installer_name()`, `find_iscc()` (`INNO_SETUP_ISCC` -> PATH -> Program Files),
  `build_installer()` (ISCC with `/D` defines); mutually exclusive `--installer` /
  `--no-installer` (default: auto-detect, warn + skip). Checksums cover the `.exe`.
- `packaging/windows/marine_operability.iss` (new) - `PrivilegesRequired=lowest`,
  `{autopf}`, fixed `AppId`, uninstaller + Start-menu/desktop icons, and
  `InitializeSetup`: same version -> "reinstall?"; different -> offer a silent
  uninstall, abort if declined; `/VERYSILENT` auto-takes the yes path.
- `.github/workflows/release.yml` - `macos-arm64` removed; Windows passes
  `--installer` (a missing Inno Setup fails the job); checksum/publish `find`
  also matches `*.exe`.
- `.gitignore` - `releases/*/*/*.exe`; `packaging/README.md` and
  `packaging/build_windows.ps1` document the new assets.

## Release Recipe (repeatable)

1. Bump `gui/app/__init__.py`; write `releases/v<version>/RELEASE_NOTES.md` (+ `README.md`).
2. Commit, `git tag -a v<version> -m "Release version <version>"`.
3. `git push origin main`, `git push origin v<version>`.
4. Watch the run to `completed / success`; `macos-x64` may fail - it is `optional`.
5. Copy the published `SHA256SUMS.txt` into `releases/v<version>/` and push.

## Active Decisions

- **The release body is a tracked file**: `releases/v<version>/RELEASE_NOTES.md` has to be
  committed *before* the tag, because the publish job checks the tag out and reads it.
- **Only the version line moves**: `__version__` is read by the spec, `--version` and
  *About*; no other source mentions a version, so a release is one line + the notes.
- *(kept)* Column statistics read the series, not the table; one gate per view (`has_run`,
  `has_monthly`, `has_daily`); a damaged `.mopr` block costs only its view; no
  `PROJECT_VERSION` bump for display-only data.

## Next Steps

- Nothing open on the release itself.
- Remaining backlog lives in `progress.md`: Module E type 2, higher-order chains, polish.
- Next release exercises the installer in CI: confirm the `.iss` compiles on
  `windows-latest`, then that the installer installs, upgrades (old version removed)
  and uninstalls.

## Blockers / Known Limits

- **No Apple-silicon build exists**: the workflow builds macOS only on `macos-15-intel`
  (`optional`); Apple silicon runs `macos-x64` under Rosetta. Windows (portable + installer)
  and Linux archives are what a release must carry.
- **The numbers describe the record on screen**, not the file: deletions, gap filling and the
  1 h grid move them, exactly as they move the analyses; **another percentile of the monthly
  table needs a run**, and `Timestamp` has no column statistics (a date is not measured).
- **The chains are first order** (the thesis kept order 6 / 8); Module E type 2 is still open.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; Linux needs a shared
  libpython - unchanged.

