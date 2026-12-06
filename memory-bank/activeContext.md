# Active Context

## Current Work Focus

**0.3.0 is published** (run 47671999599, all four jobs green) - the first release whose Windows
installer was installed, reinstalled and uninstalled *here* before tagging. The fix that unblocked
it is `224fefd`, and the tag was re-pointed to it, so the published tree contains the fix.
**514 tests green** (`python -m pytest tests -q`, ~12 s; exit code after the summary
line can be non-zero - pre-existing Qt/core teardown).

## Last Session - 0.3.0: the Windows installer, and the build that proved it

- Tagged and pushed 0.3.0; the Windows job failed in step 9 (`Build, verify and package`),
  so `publish` was skipped.
- Cause: `ISCC.exe` -> *Unknown preprocessor directive* at `.iss` line 127 - a `[Code]`
  continuation line began with `#13#10`. Fixed with a `NewLine` const.
- Diagnosed without `gh` or credentials: annotations are public, but a step shows only ten
  and keeps the *first* ten emitted - so `release.yml` now emits `tail -n 10`, not 40.
- Building and **installing** the `.exe` here found two more defects: no
  `DefaultGroupName` -> a Start-menu folder literally named `(Default)`, and a silent
  same-version reinstall still raised its question. Both fixed and verified (install ->
  reinstall -> uninstall, all silent, key + shortcuts gone).
- Inno Setup 6.7.1 now installed per-user here (`%TEMP%\InnoSetup671`, via
  `INNO_SETUP_ISCC`), so the recipe compiles locally instead of only in CI.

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

- Nothing is open on 0.3.0: the published `SHA256SUMS.txt` is committed in `releases/v0.3.0/`.
- Next release: **compile and install the installer before tagging** - `ISCC` now runs here, and
  the two defects this cycle found were both invisible to a reading of the `.iss`.
- Remaining backlog lives in `progress.md`: Module E type 2, higher-order chains, polish.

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

