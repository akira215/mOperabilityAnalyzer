# Active Context

## Current Work Focus

**The window remembers itself between two runs.** New `gui/app/preferences.py` (Qt-free) writes one
per-user JSON file - geometry + maximised flag, heat map palette, last folder of each file dialog -
and `MainWindow` is its only writer. **475 tests green** (`python -m pytest tests -q`, ~9 s; the
process sometimes exits non-zero *after* the summary line - pre-existing Qt/core teardown).

## Last Session - what the window remembers

- `gui/app/preferences.py`: `PREFERENCES_VERSION = 1`, `FOLDER_KEYS = (metocean, project, sequence,
  export)`, `WindowState` (x/y/width/height/maximized, `rect()` -> `None` without a size),
  `Preferences` (`folder()` / `set_folder()` -> "did it change", `to_dict` / `from_dict` drop unknown
  keys and wrong types), `config_dir()` (APPDATA -> `Library/Application Support` -> `XDG_CONFIG_HOME`
  -> `~/.config`; `MARINE_CONFIG_DIR` wins, read on every call), `usable_directory()`,
  `load_preferences()` (any error -> defaults), `save_preferences()` (`False`, never raises; `.tmp`
  + `replace`).
- `main_window.py`: `self.preferences` loaded before the views (restored palette pushed to both heat
  maps without a status message), `_seed_view_folders()`, `_start_directory()` / `_start_path()` for
  the two project dialogs, `_remember_folder()`, `_window_state()` (a maximised window keeps the frame
  it was restored to, `_normal_frame`, with `normalGeometry()` as the fallback), `_restore_window_state()`
  (`_visible_area()` looks the rect's centre up on every screen, otherwise `_center_on_primary_screen(rect)`),
  `showEvent` applies `maximized` once, `closeEvent` saves. `set_heatmap_palette`, `load_project` /
  `write_project` and the six `folderUsed` connections persist as they happen.
- Views: `ImportView`, `ActivityView`, `ExceedanceView`, `HsTpView`, `DowntimeView` gained
  `folderUsed = Signal(object)` (emitted after a dialog really ended in a file) and
  `set_folder()` / `set_export_dir()`; the export tabs keep home as their fallback, so nothing changes
  when the profile is empty.
- Tests (439 -> 475): `tests/conftest.py` autouse fixture points `MARINE_CONFIG_DIR` at
  `tmp_path/profile`; `tests/test_preferences.py` (21) pins the three platform paths, the override,
  "never in a system folder", round trip, corrupt / wrong-shape / newer documents, atomic save, an
  unwritable profile and `usable_directory`; `tests/test_preferences_gui.py` (15) pins geometry
  restore, the off-screen fallback, maximised round trip, the palette surviving a restart, the seeded
  and cancelled dialogs and a read-only profile.
- README: *What the window remembers* after the workflow, plus a paragraph in *Tests*.

## Active Decisions

- **A plain JSON file, not `QSettings`**: inspectable, diffable, the same shape as `Project.save`, and
  hermetic in tests through `MARINE_CONFIG_DIR` (`QSettings` writes the registry on Windows and has no
  seam for a temporary profile).
- **Never a machine-wide location**: roaming profile / user library / XDG, so an install under
  `Program Files` or `/usr` needs no administrator.
- **Failure is silent**: no dialog, no status message - a lost memory is not a broken session, and
  `main()` never learns that the write failed.
- **The window is the single writer**; a view only announces the folder a dialog ended in, and a
  cancelled dialog announces nothing.
- *(kept)* Palette applied on *OK* only, pushed to both views by the window; now also remembered.
- *(kept)* One unique glyph per leaf menu item, none on the six titles; Help is about the application.

## Blockers / Known Limits

- **Wayland cannot place a window**: `move()` is a no-op there, so the *position* half of the restore
  only works on X11 / Windows / macOS; the size still comes back.
- **`_normal_frame` only knows frames this session set up**: it holds the rectangle the window was
  restored to, so a window the user maximises after resizing comes back to the restored frame; on a real
  platform `normalGeometry()` is used instead when `_normal_frame` is unset. The offscreen plugin reports
  the maximised rectangle for both, which is why the tests assert the flag rather than the frame.
- **macOS draws no menu-bar icons**; no arm64 macOS build; Linux needs a shared libpython - unchanged.

## Next Steps

1. Round of `python gui/main.py` on real hardware: close maximised, reopen; import a file from another
   drive, restart, check the dialog opens there.
2. Look at the bar on real hardware (`import` vs `open-sequence` differ least).
3. Module E type 2 (`roadmap.md` §2, figure 6.11) - unchanged, see `progress.md`.

