# Active Context

## Current Work Focus

***Remove above* joins the *Edit* frame** (done, documented, tested): a fourth button that opens
`views/remove_above_dialog.py` -> `RemoveAboveDialog` (a quantity combo over the record's own
`available_value_fields()`, a `QDoubleSpinBox` in that quantity's unit, the count of what the answer
would drop under it, *OK* greyed while `remove_above_refusal()` refuses) and then excludes every row
whose chosen quantity is at or above the value - the sentinel sitting on it included.
**514 tests green** (`python -m pytest tests -q`, ~12 s; the process sometimes exits non-zero *after*
the summary line - pre-existing Qt/core teardown, reproduced with these tests excluded).

## Last Session - *Remove above* a value the user picks

- `models/metocean.py`: `MetoceanSeries.threshold_mask(field_name, threshold)` (`>=`, `NaN` never
  matches, a field the record does not carry flags nothing), `VALUE_FIELDS` / `_VALUE_FIELDS` /
  `value_field_spec()` / `available_value_fields()` (the dialog's menu), and `remove_above_refusal()`
  (no record, nothing to compare with, or an answer that would delete every row).
- `views/remove_above_dialog.py` (new): `field_name()`, `threshold()`, `choice()` -> `(field, value)`
  or `None`; the value starts at 0, where *OK* is greyed, so a fast *OK* cannot empty the record.
- `views/import_view.py`: `REMOVE_ABOVE_LABEL` / `REMOVE_ABOVE_HINT`, the button after *Remove
  Negatives*, `_update_series_actions` extended with
  `_interpolated_view_reason() or remove_above_refusal(series)`, and `_on_remove_above_clicked()` -
  the same exclusion path as *Remove Negatives* (`_excluded_rows` -> `_row_positions` ->
  `_apply_mapping`), so the file on disk is untouched and *Restore deleted row(s)* brings rows back.
- Tests (507 -> 514): four in `test_metocean.py` (the mask is `>=` and ignores `NaN`, the offered
  fields, both refusals); four in `test_gui_smoke.py` (`_sentinel_csv()`, the dialog's options / unit /
  count / gate, the deletion + restore, the cancel, the interpolated-record refusal), and the two
  layout tests now expect four buttons.
- Docs: `README.md` (the *Edit* paragraph gains a *Remove above* one), `uiPatterns.md`, `progress.md`.

## Active Decisions

- **One refusal string per press, again**: `remove_above_refusal()` feeds both the greyed state and
  the tooltip prefix, and the dialog's count/message comes from the same mask - so the message, the
  spin and the button cannot disagree.
- **The threshold is the user's decision**: no guessed default and no sentinel heuristic - 0 is
  refused, so the first *OK* needs a value that deletes something but not everything.
- **A deletion is an exclusion of preview rows**: the record is rebuilt from the kept positions, the
  CSV is never written, and the derived state (`_filled`, `_hourly`, the statistics panel) refreshes
  through `_apply_mapping`.
- *(kept)* Column statistics read the series, not the table; one gate per view (`has_run`,
  `has_monthly`, `has_daily`); a damaged `.mopr` block costs only its view; no `PROJECT_VERSION` bump.

## Next Steps

- Nothing open on this feature.
- Remaining backlog lives in `progress.md` (*What's Left to Build*): Module E type 2, higher-order
  chains, polish.

## Blockers / Known Limits

- **`>=` is the rule, not `>`**: a sample sitting exactly on the value is dropped - the value is the
  limit named, not a measurement to keep. A `NaN` is never at or above anything, so it survives.
- **The numbers describe the record on screen**, not the file: deletions, gap filling and the 1 h
  grid move them, exactly as they move the analyses.
- **Another percentile of the monthly table needs a run**; **`Timestamp` has no statistics** (by
  design: a date is not a measured quantity).
- **The chains are first order** (the thesis kept order 6 / 8); Module E type 2 is still open.
- **Wayland cannot place a window**; **macOS draws no menu-bar icons**; no arm64 macOS build;
  Linux needs a shared libpython - unchanged.

