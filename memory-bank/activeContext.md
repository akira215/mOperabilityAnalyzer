# Active Context

## Current Work Focus

**The plan's verbs moved to a `&Activities` menu** beside `&Metocean data`; the Activities tab's
two file buttons (*Open plan...* / *Save plan...*) are gone. **396 tests green**
(`python -m pytest tests -q`).

## Last Session - the plan's verbs moved to the menu bar

- `main_window._build_menus()` adds `&Activities` -> *Open Sequence* (`self.open_sequence_action`,
  always enabled) and *Save Sequence* (`self.save_sequence_action`, starts disabled), each with a
  status tip and no keyboard shortcut.
- `activity_view` gained `sequenceChanged = Signal(object)` (emits the `TaskSequence`), emitted by
  **`_reload_sequence()` only** - the one path every structural change takes (add / duplicate /
  remove / move / link, `set_sequence` from *Open Sequence*, `new_project`, `set_project`).
- `activity_view` gained two thin public wrappers - `open_sequence()` / `save_sequence()` -
  delegating to the unchanged `_open_plan()` / `_save_plan()` (same dialogs, same JSON, same
  messages), mirroring `import_data` / `choose_layout` / `save_table`.
- Enable state has one owner: `MainWindow._sync_activity_actions(sequence)` greys *Save Sequence*
  while `len(sequence) == 0`, so an added task, an opened plan, a restored project and *New
  project* all arrive through the same signal.
- The tab's toolbar is now just the **Task edit** and **Zoom** frames (the stretch stays, so they
  stay left).
- Tests: `test_metocean_menu_mirrors_the_file_actions` expects `&Activities` in the menu-bar list;
  new `test_activities_menu_opens_and_saves_the_sequence` (items, no tab buttons, disabled /
  enabled, add via a monkeypatched `ActivityDialog.exec`, save then open through the actions).
- Docs: `README.md` (tab 4), `projectbrief.md`, `systemPatterns.md`, `progress.md`.

## Active Decisions

- **The tab holds the record / the plan, the menu bar holds what is done with the file** - a file
  verb that needs no record of the tab's is not a tab button.
- **"No data loaded" means `series is None`**; **"no plan to save" means `len(sequence) == 0`** -
  never "a path is typed" or "a row is selected".
- **One signal slot owns each menu's enable state** (`_sync_metocean_actions` on
  `seriesLoaded`, `_sync_activity_actions` on `sequenceChanged`) - nothing writes an enable flag
  twice, and the two tab-level owners stay separate.
- **No invented shortcuts**: the menu items carry status tips only.
- *(kept)* `--selftest` is the release gate; publishing must be repeatable; checksums describe the
  uploaded bytes; no binaries in git; shell scripts must be LF; a session is one `.mopr`; restore
  order is the dependency order; one source of truth per concept; a group is the cluster, not the link.

## Blockers / Known Limits

- **No arm64 macOS build** - the arm64 images refuse this repository (see `progress.md`);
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
