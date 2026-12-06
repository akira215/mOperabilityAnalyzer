# Active Context

## Current Work Focus

**A glyph on every item of the menu bar.** `views/icons.py` now holds sixteen named drawings
(`MENU_ICONS`, `menu_icon(name)`) beside the six toolbar ones; `MainWindow._apply_menu_icons()`
pairs its sixteen actions with them and `changeEvent()` repaints them when the palette changes.
**439 tests green** (`python -m pytest tests -q`, ~9 s; the process sometimes exits
0xC0000005 *after* "439 passed" - pre-existing Qt/core teardown).

## Last Session - the menu bar's glyphs

- `views/icons.py`: `new-project` (sheet + plus), `open-project` (folder), `save-project`
  (tray + arrow), `save-project-as` (sheet + arrow), `import` (arrow onto two rows), `layout`
  (four rows, the first `HEAVY`), `save-metocean` (sheet + a **sideways** arrow), `open-sequence`
  (arrow over two offset `BAR`s), `save-sequence` (bars over an arrow into a tray), `settings`
  (two sliders with `KNOB_RADIUS` knobs), `run` (outlined play triangle), `heatmap` (baseline +
  three rising bars), `about` (ring + `i`), `licence` (open book), `repository` (box + arrow
  leaving), `updates` (arc from `UPDATE_START` by `UPDATE_SPAN` + a head on the tangent).
- Colour: `menu_color()` (`Text`), `menu_background()` (`Window`), `menu_disabled_color()` /
  `default_disabled_color()` -> `_disabled_color()` -> `readable()`, a pure lift to
  `DISABLED_CONTRAST = 3.0` (`contrast_ratio()` / `_luminance()` are WCAG's own numbers;
  `DARK_SURFACE` decides black-ward or white-ward). `_icon()` renders **Normal + Disabled**
  pixmaps for both sizes and both DPRs, so the six toolbar glyphs get the treatment too.
- `views/main_window.py`: the four File actions are attributes now (`new_action` ... `save_as_action`
  - the icon table needs them), `_apply_menu_icons()` at the end of `_build_menus()`, and
  `changeEvent()` on `ApplicationPaletteChange` / `PaletteChange` with the
  `hasattr(self, "update_action")` guard and the `_menu_icon_colors` cache.
- Tests (421 -> 439): `tests/test_icons.py` +15 (16 drawings, none blank, no two alike, a disabled
  pixmap each with the same silhouette, nothing clipped at 16/20/24/32/48, strokes only in the tint,
  `KeyError` for a wrong name, the 3:1 floor on light *and* dark, the smallest lift, `contrast_ratio`
  against the WCAG anchors, the six toolbar glyphs, the DPR-2 pairs); `test_gui_smoke.py` +3 (glyph
  per leaf and none per title, the four greyed items keep a picture, a palette change repaints all).
- Legibility was checked on a throwaway contact sheet (16 px at 5x, light/dark, normal/disabled)
  before wiring: `save-metocean` and `save-sequence` were redrawn from it, `about`'s dot and
  `heatmap`'s bar feet fixed.
- README: a paragraph after the workflow list and a sentence in *Tests*.

## Active Decisions

- **One unique drawing per leaf action**, never a shared verb glyph; none on the six titles.
- **The disabled colour is floored at 3:1**, overriding the palette's own grey when it is weaker
  (Qt's `#bebebe` on `#efefef` is 1.75:1); a colour that already reads is returned untouched.
- **Original `QPainter` code only** - no Octocat/Primer, Font Awesome, Material Symbols, Feather,
  Lucide or Bootstrap Icons; nothing to attribute and `res/` untouched.
- *(kept)* The Help items are about the application, never the work; the licence is the shipped
  file, found by `licence_path()`; the version shown is `app.__version__` (`0.1.0`), while
  `resources.APP_VERSION = "1.0"` is the `.mopr` format stamp and still drifts from it.
- *(kept)* The heat map palette is session state applied on *OK* only, pushed to both views by
  `MainWindow`, never written to a `.mopr`; a menu item that did something brings its tab forward,
  a cancelled one does not.

## Blockers / Known Limits

- **macOS draws no menu-bar icons** - the platform's native menu bar has no action icons and Qt
  does not paint them there, so the bar is text-only on macOS (no regression; nothing else changes).
- **No arm64 macOS build** - the arm64 images refuse this repository (see `progress.md`); the
  `.app` is unsigned and un-notarised, so first start needs right-click -> Open.
- **Linux needs a Python with a shared libpython** - Debian's `/usr/bin/python3` fails with
  *"Python shared library ('libpython3.13.so.1.0') was not found"*; `uv python install 3.12` is the
  workaround, documented in `packaging/README.md`.

## Next Steps

1. Look at the bar on real hardware once available - especially `import` vs `open-sequence` (both
   an arrow over two lines) and `save-project` vs `save-sequence`, the two pairs that differ least.
2. Launch the macOS `.app` on real hardware (the only unverified platform behaviour).
3. Module E type 2 (`roadmap.md` §2, figure 6.11) - unchanged, see `progress.md`.

