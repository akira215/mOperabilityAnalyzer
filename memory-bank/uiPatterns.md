# UI Patterns (read on demand)

View-level detail moved out of `systemPatterns.md` to keep the core file lean. Read this when working on
a table delegate, a chart, the Gantt widget or the Hs-Tp grid. The model semantics stay in
`systemPatterns.md`.

## Tables and colour

- **The look of a table lives in one module**: `views/range_table.py` (`format_bound()`, the rule width,
  the step limits, `LeftRuleDelegate`) and `views/heat.py` (the `HeatPalette` registry, `HEAT_GAMMA = 0.5`
  alpha of the cell over that table's largest share, `HeatTintMixin` mixed in *before*
  `QAbstractTableModel`). A 0 % cell, an empty month and a non-share column stay plain, so "no data"
  never looks like a colour; toggling the tint or the palette emits one `dataChanged`.
- **The Hs-Tp table is the range table crossed**: only samples carrying **both** values, counted with
  one flat `np.bincount(rows * tp_count + columns)`, margins derived from that matrix; the total column
  moves (`total_column()`); a Tp column publishes bounds and caption roles because `HsTpHeader` paints
  a three-row header itself, and `TotalRuleDelegate` asks the model which column is last.
- **The Hs-Tp grid follows its controls and has one commit path**: Hs down the rows, Tp across, no
  *Rebuild* button (`_rebuild_from_controls` on each spin, `set_table()` re-points the spins behind a
  `_loading` guard, more than `MAX_CELLS = 2500` refused); `ActivityView._edit_grid` is the only writer.
- **A column summary reads the series, not the cells**: `ImportView`'s *Column statistics* panel (above
  the validation summary) is filled on `preview.clicked` / `header.sectionClicked` from
  `field_names` + the series arrays through `numeric_statistics()` - so a re-bound column, a deletion,
  a filled gap or the 1 h grid refreshes the same column, and the names come from `base_headers`
  (unit included, source column in the tooltip), never from a second copy of the numbers.

## Charts

- **Two y axes with only one shown**: a `QLogValueAxis` is *hidden*, never removed, because
  `removeAxis()` deletes it (so the plot area does not jump and `choose_log_floor()` stays
  data-driven); the **x grid is the range step**, labels thinned and re-fitted on resize; the **legend
  is a row of check boxes** (`QLegend` holds no controls), re-checked in `showEvent`.
- **A graph window redraws from the tab, never from its own copy**: `DailyChartDialog.refresh()` asks
  `DowntimeView.daily_curves(metric, scope)`, which answers from the stored `DailyCurves` of a
  reopened project before it touches a grid - so both combos are lookups, and `daily_scopes()` falls
  back to the monthly picker's entries when a restored run prepared no inputs.

## Gantt widget

- **The Gantt's scale is view state, never model state**: `_zoom` (a multiple of *fit*) and
  `_view_start` (the first visible hour) live in `TimelineWidget`, so nothing enters `TaskSequence`,
  the plan JSON or a project - opening a plan comes back fitted. Every gesture goes through
  `hour_to_x` / `x_to_hour`; fit is the floor, the ceiling is **10 h across the chart**
  (`MIN_VISIBLE_HOURS` as a px/h ceiling), each gesture is anchored (cursor, selected bar, middle), and
  the toolbar narrates nothing: a limit is a disabled button.
- **Hours pinned, names pinned, only the bars move**: `GanttPanel` stacks `TimelineRuler` above a
  frame-less `QScrollArea` (vertical rows only) plus one `QScrollBar` hidden at fit; `paint_ruler()`
  draws from the same widget it measures and the names are painted at their own x at every pan.
  `viewChanged` is the one notification for both.
- **A relation is drawn where it acts**: the connector leaves the predecessor's end dot and carries the
  badge `LinkKind.short` asks for (`FS`, `SS`, `FF`, `CO`) - the view never spells a relation itself.
  A coupled pair is the one relation painted in `COUPLED_COLOR`, dot to padlock, because red names what
  it does (no wait allowed), not an error; its source row comes from `coupled_sources()`.

## Controls

- **A period control shows no year, because a year is not a choice**: `views/month_day_calendar.py` -
  `PeriodFields` is the pair **both analysis tabs** show (*Begin* / *End*, one per tab, no shared
  state): two `MonthDayField`s (`QToolButton` reading `1 Jan` behind `setArrowType(DownArrow)`) whose
  press opens `MonthDayPopup` (`QDialog` with `Qt.Popup`, so Escape and a click outside close it) over
  a `MonthDayCalendar` (`QCalendarWidget` with `setNavigationBarVisible(False)` - Qt's only place for
  a year -, `NoVerticalHeader`, `SingleLetterDayNames`) and a bold month `QLabel` between `Prev` /
  `Next`. The arrows wrap December <-> January, the page is pinned to `PERIOD_YEAR = 2000` (leap, so
  29 February exists), and a page the keyboard pushed into another year is turned straight back. The
  pair owns the **clamp** (`begin > end -> begin := end`) and emits `periodChanged` once, while
  `set_month_day` stays silent - which is what lets a tab restore or clamp a pair with one refresh.
  Placement is computed (`mapToGlobal` + screen `availableGeometry`, flipping above near the bottom);
  names avoid Qt's virtuals: `month_day`, `set_month_day`, `shown_month`, `month_label`.

## Menus, tabs and the strip

- **A tab keeps its document and its edits; the menu bar keeps the file verbs**: `&Metocean data` and
  `&Activities` (both right after `&File`) call thin public wrappers (`import_data` / `choose_layout` /
  `save_table`, `open_sequence` / `save_sequence`) over each tab's private handlers, so no tab shows a
  file button and `import_view.path_edit` is read-only (`setText` still works in tests).
- **A menu item that did something brings its tab forward, a cancelled one does not**: the Metocean
  wrappers emit `ImportView.recordShown` only when a record was built or a table written, and
  `ActivityView.sequenceOpened` only when a plan file was read, so `MainWindow._show_metocean_tab` /
  `_show_activity_tab` never move the page for a dialog the user backed out of.
- **One *Edit* frame beside the mapping, each button greyed with its reason**: *Fill gaps* / *Undo*,
  *Resample to 1 h* / *Use original record*, *Remove Negatives*, *Remove above* - `gap_fill_refusal()`
  and `_interpolated_view_reason()` are what disables them, and a derived record keeps saying so (a
  warning row, a status count, `_filled` / `_h`). The two deletions have a second gate: a record with
  nothing below zero has nothing to clean (`remove_negatives_refusal()`), and a record with no quantity
  to compare a value with - or an answer that would delete nothing or everything - cannot be cut down
  either (`remove_above_refusal()`, which takes the field and the value). One refusal string drives
  both the enabled state and the tooltip prefix.
- **A press that needs a parameter opens a dialog and only then deletes**: *Remove above* builds a
  `RemoveAboveDialog` (quantity combo of the record's own `available_value_fields()`, one
  `QDoubleSpinBox` in that quantity's unit, a count line under them, *OK* disabled while the answer is
  refused) and acts on `Accepted` + `choice()` alone - so *Cancel*, a closed window and a refused value
  all leave the record untouched. The count and the gate are read from the model's mask
  (`threshold_mask()`), never recomputed in the view, so the dialog cannot promise a different number
  from the one the deletion then drops.
- ***Simulation* holds the run**: *Simulation Settings...* opens `SimulationSettingsDialog` (five fields -
  the four of the run plus *points per month* - a cost line refreshed by every spin, a tooltip on every
  widget *and* its form label) and *Run Simulation* sweeps the tab's settings; both switch to the
  Downtime tab first.
- **A tab's own pickers sit in its group box, above the table they fill**: the Downtime tab is two
  frames side by side - *Statistical Analysis* (start date / hour / curve on the first row, *Export
  table as...* and *Show graph* on the second, then the table and the lines under it) and *Monthly
  Analysis* (*Scope* - whole project first, then one operation - with *Percentile* P25 - P90, P50
  default, its own two buttons, its table, and the log of the run below it). Both control rows are
  **two rows deep** because the two frames share the tab's width; one row of pickers *and* buttons
  measured ~1800 px. Neither picker simulates anything: `op_combo.currentIndexChanged` /
  `percentile_combo.currentIndexChanged` both land on `_fill_monthly`, which re-reads
  `monthly_values()`. The rows are rebuilt to `12 * points per month` even with nothing run, so the
  table always says which points it would report. **A reopened project fills that frame from the
  file**: `monthly_values()` answers from `_restored` first, `has_monthly` (a run *or* stored numbers)
  gates its export and colour scale, and `has_daily` (a run *or* the six curves a file kept) gates
  *Show graph* - only the percentile picker still waits for a run, one press of *Run Simulation*
  bringing it back. `_fill_monthly()` ends in `_update_actions()`, so a frame that went blank greys
  its own controls instead of leaving them live.
- **A narrow table wraps its headings over two lines**: `views/downtime_view.py` keeps
  `DOWNTIME_HEADER_LABELS` / `MONTHLY_HEADER_LABELS` beside the other display constants - the
  `analysis/linked.py` tuples broken at a word boundary (`"Downtime\n(h)"`) - because Qt wraps a
  `setHorizontalHeaderLabels` entry on `\n` and grows the header itself (268 -> 136 px a section,
  16 -> 30 px tall). The one-line names stay authoritative for the CSV exports, the chart legends and
  the `.mopr` block, and a test pins each pair together (`label.replace("\n", " ") == header`).
- **A colour scale sits under the table it describes, in a row of its own**: `_build_heat_row()` pairs a
  *Colour scale* `QCheckBox` with a `HeatScale` legend under each of tab 5's two tables; the box is checked
  but disabled (legend hidden) until that table has numbers, and it tints **only the share columns** -
  `PERCENT_COLUMNS = (1, 2, 3)` of the statistics table. **A table of different quantities takes one ramp
  per column**: `MONTHLY_HEAT_COLUMNS` / `MONTHLY_HEAT_UNITS` give the monthly frame three `HeatScale`s
  (`monthly_heat_scales` / `monthly_heat_titles`, each caption the column header), each scaled to its own
  `percentage_maximum` from `_monthly_grid` - one maximum over hours and a share of the year would let the
  larger column flatten the others. `HeatScale(unit="h")` prints `12.40 h` instead of a percentage.
  `_paint_statistics_heat()` / `_paint_monthly_heat()` are the only writers: every path that changes the
  numbers, the palette, the box or the plan ends in them, and they repaint backgrounds, never the text.
- ***Settings* holds the look**: `&Settings` sits after `&Simulation` with *Heatmap...*, which opens
  `HeatmapColorsDialog` over the window; a Sequential / Diverging combo refills a `QListWidget` whose
  entries carry a swatch icon (`palette_swatch()` paints the ramp on `Base` with the same alpha ramp)
  and the palette **key** in `UserRole`. Only `Accepted` is applied
  (`MainWindow.set_heatmap_palette` -> every heat view - the two analysis tabs and both downtime
  tables -> model / `HeatScale`), so Cancel changes nothing;
  the dialog is built per use and `deleteLater()`ed, and the action's tooltip names the palette on
  screen.
- ***Help* is the application about itself**: `&Help` closes the bar - *About* (`AboutDialog`: icon
  beside a bold name, `Version <app.__version__>` and `Author: <AUTHOR>` beneath it, then a read-only
  frameless `QTextBrowser` of `PURPOSE_PARAGRAPHS` with a blank line between the paragraphs),
  *Licence* (`LicenceDialog`: the shipped `LICENSE` in a monospace `NoWrap` viewer - the file's path
  is *not* shown, only a `Searched for LICENSE ...` hint when it was not found - or a sentence saying
  the file is missing), and the two links out through `_open_url` -> `QDesktopServices`. Read and
  close, so the dialogs are built, `exec()`ed and dropped, and nothing is applied; every item is live
  from the first second because none of them needs a record, a plan or a run. Naming inside the
  dialogs avoids Qt's own (`name_label`, `version_label`, `author_label`, `summary`, `viewer`,
  `path_label`).
- **The window comes back as it was left, and every dialog reopens where it ended**: `MainWindow`
  loads `app/preferences.py` before it builds anything (the palette is on every heat map from
  the first paint, with no status message - nothing was changed), `_seed_view_folders()` hands each tab the
  folder it should fall back to, `_restore_window_state()` puts the frame back only while its centre is
  on a screen and `showEvent` applies the remembered *maximised* flag once; `closeEvent` writes it all.
  A tab announces the folder a dialog ended in (`folderUsed`) **after** the file was really read or
  written, so a cancelled dialog moves nothing, and every announcement is persisted at once - losing a
  session's last window position is not worth a crash, so a read-only profile is silently ignored.
- **The staleness strip is amber, above the table, and shown only when it has something to say**:
  `DowntimeView._build_stale_banner()` puts a bold title, a detail label (which repeats `STALE_LEAD`
  above the lines) and a hint in one frame beside a *Run Simulation* button - `#fdf3d7` fill,
  `#e0b642` border, `#6b4a00` label text - with `setAttribute(Qt.WA_StyledBackground)`, because a
  stylesheet's `background-color` does not paint a plain `QWidget`; `_refresh_stale()` hides it (not
  empties it) when `changes()` returns nothing, so the table keeps its place.

## Icons and toolbars

- **A glyph is painted in code; the words it replaced live in the tooltip**: `views/icons.py` draws
  each toolbar symbol on a 32-unit grid with `QPainter`, once per size of `ICON_SIZES` and again at
  DPR 2, in `QPalette.ButtonText` - so an icon-only button is crisp on a 4K screen, follows a dark
  theme, and needs neither a shipped file nor a desktop icon theme. What the button no longer says, it
  keeps twice: `toolTip()` for the mouse and `setAccessibleName()` for the screen reader.
- **Every leaf item of the menu bar carries a glyph; no title does**: `MENU_ICONS` holds sixteen named
  drawings (`menu_icon(name)`), `MainWindow._apply_menu_icons()` holds the one table of
  (action, name) pairs, and the bar therefore says twice what an item does. A title stays a word -
  a picture beside it would only repeat it - and the icon column is all-or-none per menu, so no label
  is ever shifted sideways. Glyphs differ by **silhouette**, not by detail: strokes only, ≤ ~7 per
  glyph, nothing filled, everything inside the 4.0 - 28.0 band of the grid (a menu asks for 16 px,
  where 2 px apart is 1 px of white and anything finer merges).
- **The disabled state is painted, not faded**: Qt greys a Normal pixmap down to ~1.8:1, where a
  1.5 px stroke is a smudge. `_icon()` therefore renders `QIcon.Mode.Disabled` pixmaps of its own from
  `menu_disabled_color()` / `default_disabled_color()`, i.e. `QPalette.Disabled/Text` lifted by
  `readable()` to `DISABLED_CONTRAST = 3.0` (WCAG) against `menu_background()` / `Button`. The colour
  is *greyed by the palette, not by Qt*, so a greyed entry still looks greyed - only legibly.
- **A palette change repaints the bar**: colour on a pixmap cannot follow a theme, and PySide6 gives a
  `QIconEngine` no palette, so `MainWindow.changeEvent` catches `ApplicationPaletteChange` /
  `PaletteChange` and rebuilds the sixteen icons - guarded by `hasattr(self, "update_action")` (the
  event arrives before the bar exists) and by remembering the last `(menu, disabled)` pair, since Qt
  sends the event generously and a rebuild is ~320 small pixmaps. Any new icon source must stay inside
  this module: no `QStyle.standardIcon`, no `QIcon.fromTheme`, no bundled set (nothing to attribute,
  `res/` stays the application's identity).

