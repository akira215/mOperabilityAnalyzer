# Active Context

## Current Work Focus

**v0.1.0 is published** (https://github.com/akira215/mOperabilityAnalyzer/releases/tag/v0.1.0):
`windows-x64.zip`, `linux-x64.tar.gz`, `macos-x64.tar.gz`, `SHA256SUMS.txt`. **395 tests green.**

## Last Session - the release actually shipped

- **`macos-13` is retired** - GitHub no longer offers the image, so its jobs queue
  forever and never start; that (not load) is what stalled two runs for 25+ min.
  The label is now **`macos-15-intel`**, the supported Intel replacement.
- **arm64 macOS is unavailable to this repo** - `macos-14`/`macos-15`/`macos-latest`
  come back as *"The configuration 'macos-14-arm64-us-default' is not supported"*
  (job cancelled at creation). So the macOS job is **Intel-only**, and Apple silicon
  runs that build under Rosetta. `optional: true` + `continue-on-error` keeps a bad
  macOS runner from blocking the Windows/Linux release.
- **`publish` runs when `build` succeeded** (`always() && needs.build.result == 'success'`),
  refuses to publish an empty run, and is **idempotent** (`gh release view` ->
  `gh release upload --clobber`, else `gh release create`).
- **Checksums are computed in `publish` from the downloaded archives** - the previous
  merge of the per-artifact `SHA256SUMS.txt` published *this machine's* stale hashes
  and lost macOS, because that file is committed and every artifact carried a copy at
  the same relative path (`merge-multiple` overwrites, it does not merge).
- **Actions bumped to the Node 24 majors** - `checkout@v7`, `setup-python@v7`,
  `upload-artifact@v7`, `download-artifact@v8`.
- **Verified end to end** - run `47496636339` green on all three runners; the three
  published hashes match the downloaded assets byte for byte; the CI Linux tarball
  extracted in WSL runs `--selftest` (0.1.0, frozen, 10/10 icons, core + model found,
  `rc=0`).

## Active Decisions

- **`--selftest` is the release gate** - `make_release.py` refuses to package a bundle
  it cannot run, so a broken artifact never reaches `releases/`.
- **The console answers must never need Qt** - the gate runs on a container with no
  `libGL` / `libglib`; only the window may require them.
- **Publishing must be repeatable** - the tag can be re-pointed and the workflow
  re-run to add what a missing runner could not build; nothing is created twice.
- **Release checksums describe the uploaded bytes**, never a working copy.
- **No binaries in git** - archives are rebuildable; `SHA256SUMS.txt` identifies them.
- **Shell scripts must be LF** (`.gitattributes`) - a CRLF `build_unix.sh` dies under `dash`.
- *(kept)* A session is one `.mopr`; restore order is the dependency order; one source
  of truth per concept; a group is the cluster, not the link.

## Blockers / Known Limits

- **No arm64 macOS build** - the arm64 images refuse this repository (see above);
  the `.app` is also unsigned and un-notarised, so first start needs right-click ->
  Open or `xattr -dr com.apple.quarantine`.
- **Linux needs a Python with a shared libpython** - Debian's `/usr/bin/python3` fails
  with *"Python shared library ('libpython3.13.so.1.0') was not found"*; `uv python
  install 3.12` (or `pyenv --enable-shared`) is the workaround, documented in
  `packaging/README.md`.
- **The macOS `.app` has never been launched** - CI only proves it built and that its
  `--selftest` passed.

## Next Steps

1. Launch the macOS `.app` on real hardware once one is available (the only unverified
   platform behaviour).
2. Module E type 2 (`roadmap.md` §2, figure 6.11) - unchanged, see `progress.md`.
