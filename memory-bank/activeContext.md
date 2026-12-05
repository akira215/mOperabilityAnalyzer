# Active Context

## Current Work Focus

`roadmap.md` §2 (module E) is **half done: type 1 is in**. The tasks a `START_TO_START` link joins
are one operation under the strictest limits of the group (thesis §6.4.4, type 1), walked by the
existing linked model - no new core path. **388 tests green**; type 2 (figure 6.11) is what remains.

## Last Session - module E, type 1 (parallel groups)

- **`models/sequence.py`** - `parallel_groups()` / `parallel_group(uid)` / `parallel_peers(uid)`:
  union-find over the start-to-start links, so a group is the **cluster** of tasks, not one link,
  and neither the authoring order nor the direction of the links changes it.
- **`analysis/operability.py`** - `PARALLEL_SEPARATOR` (`" + "`), `HOURS_TOLERANCE` (1e-9) and
  `combine_limits(tasks, name=None)`: lowest `max_wind` / `max_current`, one Hs-Tp grid on the union
  of the members' axes (`_band_bounds` / `_band_dots` give a representative per cell) with a cell
  workable only where **every** member works over the whole of it (`_strict_cells`), one common
  duration, mode, suspend and resume - anything else is a `ValueError` naming both tasks.
- **`analysis/linked.py`** - `operation_groups()` / `_operation_link()` / `ChainOperation`
  (`name`, `uids`, `activity`, `link`, `is_group`) / `chain_operations()` / `operation_names()` /
  `_parallel_note()`; `coupled_flags` is **gone** and `unsupported_couplings(sequence, operations)`
  works on operations, so a group can be a coupled member; `linked_inputs` loops over operations
  (per-operation workable row, predecessor through a uid -> operation map, coupled flag from
  `operation.link`). `unsupported_links` now **accepts** start-to-start and refuses only
  finish-to-finish and two predecessors.
- **`views/downtime_view.py`** - `curve_combo` / `op_combo` list the operations (`"A + B"`), the
  reset signature is `(id(series), tuple(names))` so forming or breaking a group clears the tables,
  and the log prints `_parallel_note`. Index mapping is unchanged: curve `n + 2` is operation `n`.
- **Tests** - `test_linked.py`: the group as one operation over the conjunction of the members'
  masks, the leader rule, a group as the second half of a coupled pair, duration and mode
  mismatches, a member following its peer (a cycle), both `combine_limits` rules; the GUI: the tab
  lists one curve per group and splits them again when the link goes.

## Active Decisions

- **A group is the cluster, not the link** - two tasks that start together need not be linked to
  each other (`B` SS`A` and `C` SS`B` is one group of three), and the thesis's type 1 is about the
  timestep they share, not about the link that says so.
- **Strictest limits, exactly the thesis's type 1** - minimum wind and current, the conjunction of
  the workability grids, one duration; the parametric uncertainty then falls instead of doubling,
  and no estimator changes.
- **The sequence keeps its tasks** - the tabs still edit every task on its own; only the model sees
  one operation, so a group is a *reading* of the sequence (`chain_operations`), never a stored
  object, and an old `.mopr` needs no migration.
- **One predecessor per group is structural, not a rule to police** - a task carries at most one
  link, and a link from one member to another closes a cycle that `problems()` already refuses, so
  no separate refusal is needed; `_operation_link` documents why it cannot have to choose.
- **Wording is the thesis's** - "start in the same timestep", "one operation", "section 6.4.4" in
  the log note.
- *(kept)* **A session is one document** (`MainWindow.project()`), **restore order is the
  dependency order**, **a missing block is `null`**, **no dirty flag**, **one source of truth per
  concept**.

## Blockers

None. Nothing is half-applied in the tree.

## Next Steps

1. **Module E, type 2** (`roadmap.md` §2, figure 6.11) - operations of different durations that run
   together while the weather allows it, re-decided every timestep: a `2^k`-state chain in
   `core/src/simulate.cpp` beside `walk_pair`, labelled as our extension (the thesis calls it a
   recommendation).
2. Optional polish: a read-only timestep spin; higher-order chains; best / median / worst of a sweep
   in one table; packaging; the README's stale `c45159` mention plus its missing *Licence* section.
