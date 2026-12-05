# UI Patterns (read on demand)

View-level detail moved out of `systemPatterns.md` to keep the core file lean. Read this when working on
a table delegate, a chart, the Gantt widget or the Hs-Tp grid. The model semantics stay in
`systemPatterns.md`.

## Tables and colour

- **The look of a table lives in one module**: `views/range_table.py` (`format_bound()`, the rule width,
  the step limits, `LeftRuleDelegate`) and `views/heat.py` (blue ramp, alpha `HEAT_GAMMA = 0.5` of the
  cell over that table's largest share, `HeatTintMixin` mixed in *before* `QAbstractTableModel`). A 0 %
  cell, an empty month and a non-share column stay plain, so "no data" never looks like a colour;
  toggling emits one `dataChanged`.
- **The Hs-Tp table is the range table crossed**: only samples carrying **both** values, counted with
  one flat `np.bincount(rows * tp_count + columns)`, margins derived from that matrix; the total column
  moves (`total_column()`); a Tp column publishes bounds and caption roles because `HsTpHeader` paints
  a three-row header itself, and `TotalRuleDelegate` asks the model which column is last.
- **The Hs-Tp grid follows its controls and has one commit path**: Hs down the rows, Tp across, no
  *Rebuild* button (`_rebuild_from_controls` on each spin, `set_table()` re-points the spins behind a
  `_loading` guard, more than `MAX_CELLS = 2500` refused); `ActivityView._edit_grid` is the only writer.

## Charts

- **Two y axes with only one shown**: a `QLogValueAxis` is *hidden*, never removed, because
  `removeAxis()` deletes it (so the plot area does not jump and `choose_log_floor()` stays
  data-driven); the **x grid is the range step**, labels thinned and re-fitted on resize; the **legend
  is a row of check boxes** (`QLegend` holds no controls), re-checked in `showEvent`.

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

## Icons and toolbars

- **A glyph is painted in code; the words it replaced live in the tooltip**: `views/icons.py` draws
  each toolbar symbol on a 32-unit grid with `QPainter`, once per size of `ICON_SIZES` and again at
  DPR 2, in `QPalette.ButtonText` - so an icon-only button is crisp on a 4K screen, follows a dark
  theme, and needs neither a shipped file nor a desktop icon theme. What the button no longer says, it
  keeps twice: `toolTip()` for the mouse and `setAccessibleName()` for the screen reader.
