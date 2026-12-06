# Active Context

## Current Work Focus

**Tab 5's colour scales are finished** (documented, tested): a *Colour scale* box under each of the two
frames, and under the **Monthly Analysis** one ramp per column (downtime, window waiting, workability),
each with its own `HeatScale` legend in that column's unit. **482 tests green**
(`python -m pytest tests -q`, ~10 s; the process sometimes exits non-zero *after* the summary line -
pre-existing Qt/core teardown, reproduced on a clean HEAD worktree).

## Last Session - one heat map per monthly column

- `views/heat.py`: `HeatScale(unit="%")` takes the unit of its column; `_maximum_label()` writes
  `12.40 h` / `100.00 %` / `0.00` (empty unit prints the bare number).
- `views/downtime_view.py`: `MONTHLY_HEAT_COLUMNS = (1, 2, 3)` and `MONTHLY_HEAT_UNITS = ("h", "h", "%")`
  beside `PERCENT_COLUMNS`; `_build_monthly_heat_row()` now stacks one caption (`monthly_heat_titles`,
  the column header) + one `HeatScale` per column into `monthly_heat_scales`; `_paint_monthly_heat()`
  scales each column to its own `percentage_maximum` from `_monthly_grid` and shows/hides the three
  legends with the box.
- `views/main_window.py`: unchanged in behaviour - the one palette still reaches every ramp.
- Tests (481 -> 482): `test_the_monthly_analysis_shades_each_column_against_its_own_ramp` (every cell of
  every column against its own peak, three peaks that differ, unit per legend, viridis recolour) and
  `test_the_legend_is_written_in_the_unit_of_its_column` in `tests/test_heat.py`; the empty-state and
  frame-ownership GUI tests now walk the three legends.
- Docs: `README.md` (tab 5 paragraph), `heat.py` / `heatmap_colors_dialog.py` / `icons.py` docstrings,
  `uiPatterns.md`, `progress.md`.

## Active Decisions

- **One ramp per quantity, not per table**: the statistics band edges share their table's largest share,
  the monthly columns each take their own - hours and a share of the year are not comparable, so a
  common maximum would let the larger column flatten the others. No shade ever crosses columns (the
  legend carries the unit, so a colour always reads with its own scale).
- **The box is checked but disabled until its table has numbers**; the legends follow the box, and a
  repaint only ever touches backgrounds - numbers, exports, pickers and an open graph are untouched.
- **A colour scale is view state**: it is not saved in the `.mopr` and does not mark a run stale.
- *(kept)* Tab 5 is two frames side by side, wrapped headers, the log in the monthly frame, the
  resolution never marks a run stale, 1 point = 1 row, workability in percent.

## Next Steps

- Nothing open on this feature; `heat_alpha` / `HeatScale` are reused as they are.
- Remaining backlog lives in `progress.md` (*What's Left to Build*): Module E type 2, higher-order
  chains, polish.

## Blockers / Known Limits

- **A restored run carries no monthly numbers**: they need the simulated years, so the monthly table
  (and its three ramps) stays empty until *Run Simulation*.
- **A one-year hindcast makes its percentiles coincide**: P50 = P90 for window waiting and workability.
- **`set_inputs(None, None)` keeps the run** (a table outlives its inputs) - clearing it is
  `_reset_run()`, which the tests use for the empty state.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; no arm64 macOS build; Linux
  needs a shared libpython - unchanged.
