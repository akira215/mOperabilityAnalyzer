# Active Context

## Current Work Focus

**A Metocean menu item that did something brings tab 1 forward**: `ImportView.recordShown` - emitted
by the three wrappers only, after a record was built or a table written - reaches
`MainWindow._show_metocean_tab`, so *Import Data*, *Headers & data rows* and *Save Metocean data* show
their result on tab 1 and a cancelled dialog leaves the page alone. **404 tests green**
(`python -m pytest tests -q`, ~6 s; the process sometimes exits 0xC0000005 *after* "404 passed" -
pre-existing Qt/core teardown).

## Last Session - the record's own page

- `views/import_view.py`: new `recordShown = Signal()`; the three wrappers announce a real result
  (`import_data` / `choose_layout` when `_browse` / `_on_choose_layout` return `True`, `save_table` when
  `_save_table` returns a path). Those handlers now return `bool` - `_load()` answers
  `series is not None` (a failed load clears it in `_apply_mapping`) - so a cancelled file dialog, a
  cancelled layout window or an unreadable file announces nothing.
- `views/main_window.py`: `import_view.recordShown.connect(self._show_metocean_tab)`;
  `_show_metocean_tab` is `tabs.setCurrentWidget(import_view)`, resolved by widget, beside
  `_show_activity_tab` and the two Simulation slots.
- Tests: `test_a_metocean_menu_item_brings_the_import_tab_forward` walks all three verbs, accepted and
  cancelled each (403 -> 404 passed); it fails with the connection removed.

## Active Decisions

- **The table on screen is never thrown away by an input change** - it is what the analyst is reading;
  the strip says what moved and the next *Run Simulation* replaces table and strip together. Task
  **ordering** is not a change (the same graph is the same downtime); a rebuilt record with the same
  numbers is not a change either (digest), a filled gap or a resampled grid is.
- **The strip is a label with a button, not a modal** - the run stays readable; the hint points at
  *Simulation > Run Simulation* too, and the button calls the same `run_simulation()`.
- **The settings are the tab's state, not a saved document**: they live while the session runs (a
  saved run carries its own numbers and refills them), so `PROJECT_VERSION` stays 1.
- **Simulation Settings stays enabled with no record or plan; only Run greys out**; a changed setting
  affects the next run only, and the step still follows the record's interval (`set_inputs`).
- **A Metocean menu item shows its result on tab 1** - a record that was read or a table that was
  written is what tab 1 holds, so the page comes forward *then*, never when a dialog is cancelled; the
  signal belongs to the three wrappers, not to `set_series`, so a restored project still lands on
  tab 1 through `set_project` alone.
- *(kept)* an opened file brings its tab forward, a restored project does not; the tab holds the
  record / plan, the menu bar holds the file verbs; one signal slot owns each menu's enable state;
  `MainWindow._on_tab_changed` is what refreshes the strip after an edit on another tab.

## Blockers / Known Limits

- **No arm64 macOS build** - the arm64 images refuse this repository (see `progress.md`);
  the `.app` is also unsigned and un-notarised, so first start needs right-click ->
  Open or `xattr -dr com.apple.quarantine`.
- **Linux needs a Python with a shared libpython** - Debian's `/usr/bin/python3` fails
  with *"Python shared library ('libpython3.13.so.1.0') was not found"*; `uv python install 3.12`
  (or `pyenv --enable-shared`) is the workaround, documented in `packaging/README.md`.
- **The macOS `.app` has never been launched** - CI only proves it built and that its
  `--selftest` passed.

## Next Steps

1. Launch the macOS `.app` on real hardware once one is available (the only unverified
   platform behaviour).
2. Module E type 2 (`roadmap.md` §2, figure 6.11) - unchanged, see `progress.md`.
