# Active Context

## Current Work Focus

**Settings > Heatmap...: one palette for every heat map.** `&Settings` closes the menu bar
(`&File`, `&Meteocean data`, `&Activities`, `&Simulation`, `&Settings`) and its single
*Heatmap...* opens `HeatmapColorsDialog` - Sequential (7) / Diverging (6) palettes, each with a
gradient swatch; *OK* pushes the choice to both analysis tabs and their legends, *Cancel* leaves
them alone. The default is still the held blue, so nothing looks different until asked.
**411 tests green** (`python -m pytest -q`, ~6 s; the process sometimes exits 0xC0000005 *after*
"411 passed" - pre-existing Qt/core teardown).

## Last Session - the heat map palette

- `views/heat.py`: frozen `HeatPalette(key, name, kind, stops)`, `SEQUENTIAL` / `DIVERGING`,
  `SEQUENTIAL_PALETTES` (Ocean = default, one stop `#1f77b4`) / `DIVERGING_PALETTES`, and
  `palettes_for()` / `find_palette()` / `palette_colour()` (clamped linear RGB interpolation).
  `heat_fraction()` split out of `heat_alpha()`; `heat_colour(value, maximum, palette=None)`.
  `HeatTintMixin.heat_palette` + `set_heat_palette()` and `HeatScale.set_heat_palette()` repaint
  `BackgroundRole` only (no reset).
- `views/heatmap_colors_dialog.py` (new): `HeatmapColorsDialog` + `palette_swatch()` (the ramp
  over `Base` with the same alpha ramp); type combo refills the list, the entry chosen per type is
  remembered, key in `UserRole`, `selected_palette()`.
- `views/main_window.py`: `self.heatmap_palette = DEFAULT_PALETTE`, `&Settings` -> `&Heatmap...`
  (status tip + "Currently ..." tooltip), `show_heatmap_settings()` (applies only on
  `QDialog.DialogCode.Accepted`, then `deleteLater()`), `set_heatmap_palette()` (both views,
  status bar, tooltip).
- `exceedance_view` / `hstp_view`: `heatmap_palette` + `set_heatmap_palette()` forwarding to the
  model and the legend; "strongest blue" -> "strongest shade" in docs and tooltips.
- Tests: `test_heat.py` +5 (registry, interpolation/clamping, hue-only change, model repaint,
  legend palette); `test_gui_smoke.py` +2 (dialog lists/previews/type memory, the menu applies on
  *OK* and not on *Cancel*) and both menu-list assertions now end with `&Settings` (404 -> 411).
- README: the workflow line, both heat-map paragraphs, a new *Settings > Heatmap...* paragraph and
  the menu note.

## Active Decisions

- **The heat map palette is session state, applied on *OK* only**: window-wide, pushed to both
  views by `MainWindow`, never written to a `.mopr`; `HEAT_COLOR` still colours the Gantt bars and
  remains the default ramp, and the square-root alpha ramp is the same for every palette.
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
