# Active Context

## Current Work Focus

**v0.2.0 is released.** Tag `v0.2.0` (annotated, "Release version 0.2.0") on the release
commit plus a follow-up commit recording the checksums; CI run **47608848911** built
`windows-x64`, `linux-x64`, `macos-x64` and published the GitHub release
(`MarineOperability-0.2.0-*`: windows 77.8 MB, linux 114.6 MB, macos-x64 64.6 MB, plus
`SHA256SUMS.txt`). `macos-arm64` failed at job creation - the arm64 runner is refused on
this plan, `optional` in the workflow, and v0.1.0 has no arm64 asset either.
**514 tests green** (`python -m pytest tests -q`, ~12 s; the process sometimes exits
non-zero *after* the summary line - pre-existing Qt/core teardown).

## Last Session - cutting the 0.2.0 release

- `gui/app/__init__.py` -> `0.2.0` (drives bundle / artifact names, `--version`, *About*,
  the Windows file properties).
- `releases/v0.2.0/RELEASE_NOTES.md` - the body the workflow's `gh release create
  --notes-file` reads, so it must exist *in the tag*; `README.md` the download page;
  `SHA256SUMS.txt` copied from the published release; `releases/README.md` lists 0.2.0.
- Commit "Release 0.2.0", `git tag -a v0.2.0`, then `git push origin main` and
  `git push origin v0.2.0` - the tag push is what builds and publishes.
- No `gh` CLI on this machine: the workflow publishes with `GH_TOKEN: ${{ github.token }}`,
  and progress is watched through the public API (`/actions/runs/<id>`,
  `/actions/runs/<id>/jobs`, `/releases/tags/v0.2.0`).

## Release Recipe (repeatable)

1. Bump `gui/app/__init__.py`; write `releases/v<version>/RELEASE_NOTES.md` (+ `README.md`).
2. Commit, `git tag -a v<version> -m "Release version <version>"`.
3. `git push origin main`, `git push origin v<version>`.
4. Watch the run to `completed / success`; `macos-arm64` may fail - it is `optional`.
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
- Optional: re-run the release workflow if an arm64 macOS runner becomes available - the
  publish step is idempotent and adds only the missing archive.

## Blockers / Known Limits

- **No arm64 macOS build is published**: the `macos-arm64` job is `optional` and the runner
  is refused on this plan (v0.1.0 and v0.2.0 both ship only `macos-x64`, which runs under
  Rosetta). Windows and Linux archives are what a release must carry.
- **The numbers describe the record on screen**, not the file: deletions, gap filling and the
  1 h grid move them, exactly as they move the analyses; **another percentile of the monthly
  table needs a run**, and `Timestamp` has no column statistics (a date is not measured).
- **The chains are first order** (the thesis kept order 6 / 8); Module E type 2 is still open.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; Linux needs a shared
  libpython - unchanged.

