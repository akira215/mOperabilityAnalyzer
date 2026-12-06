# Active Context

## Current Work Focus

**The daily graph now travels in the `.mopr` too** (documented, tested): the file keeps the six
percentiles (P25 - P90) of every point it draws, for the whole project and every operation, on all
three metrics - so *Show graph* on tab 5's monthly frame is **live straight after opening a project**,
with no run and no core library. Only another *percentile* of the table still waits for
*Run Simulation*. **501 tests green** (`python -m pytest tests -q`, ~12 s; the process sometimes
exits non-zero *after* the summary line - pre-existing Qt/core teardown, reproduced on a clean HEAD
worktree).

## Last Session - the daily graph in the project file

- `analysis/daily.py`: `DailyCurves.to_dict()` / `from_dict()` - the points and one row of six
  numbers per point, `NaN` -> `null`, a row/level short refused by `ValueError`.
- `views/downtime_view.py`: `_daily_state()` writes the block from `run_state()` (one entry per
  scope, each the three metrics); `_restored_daily_block` reads it **by position** (a damaged scope
  is left empty, never shifted); `daily_curves()` answers from `_restored` first;
  `_restored_daily(scope, metric)` matches scope, metric **and** resolution; new `has_daily` gate for
  `daily_button` and the open window; `daily_scopes()` falls back to the monthly picker's entries
  (a restored run prepared no `_inputs`); `_show_daily_chart()` gates on `has_daily`;
  `_restored_log()` says what came back and what did not.
- Tests (485 -> 501): the JSON round trip and eight refusals in `test_daily.py`; `_daily()` block in
  `test_project.py` (round trip, damaged scope, damaged block, resolution moved, older file);
  `test_a_restored_run_opens_its_daily_graph` (smoke, no core) and
  `test_a_real_run_writes_the_graph_and_reads_it_back` (a real sweep read into a second tab).
- Docs: `README.md` (`.mopr` paragraph, *Show graph*, `test_daily.py`), docstrings, `progress.md`.

## Active Decisions

- **The file keeps what is drawn, not the grids it came from**: `(12, points)` per column per scope
  at one percentile for the table, and the six levels of every point per scope and metric for the
  graph. Stored curves belong to the resolution they were written at - moving *points per month*
  greys both the frame and the graph.
- **One gate per view**: `has_run` (the table, the percentile picker), `has_monthly` (the frame, its
  export, its three ramps), `has_daily` (the graph window). Each follows what its view can show.
- **A damaged block costs only its view** - monthly numbers the frame, curves the graph, never the
  table above them and never the project.
- *(kept)* Tab 5 is two frames side by side, one colour ramp per monthly column, the resolution never
  marks a run stale, `null` for every block the session does not have, no `PROJECT_VERSION` bump.

## Next Steps

- Nothing open on this feature; the `.mopr` holds everything tab 5 shows.
- Remaining backlog lives in `progress.md` (*What's Left to Build*): Module E type 2, higher-order
  chains, polish.

## Blockers / Known Limits

- **Another percentile of the monthly table needs a run**: the file keeps the one it was saved at.
- **A one-year hindcast makes its percentiles coincide**: P50 = P90 for window waiting and workability.
- **`set_inputs(None, None)` keeps the run** (a table outlives its inputs) - clearing it is
  `_reset_run()`, which also drops the restored monthly numbers and curves.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; no arm64 macOS build; Linux
  needs a shared libpython - unchanged.
