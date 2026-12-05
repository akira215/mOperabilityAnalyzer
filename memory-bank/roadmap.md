# Roadmap - the features that are still open

The thesis names its model the *modular Markov model* (figure 6.12, page 66 of the PDF):

> Module A: Seasonality - Module B: Time-dependency - Module C: Physical feasibility in
> linked chains - Module D: Coupled operations - Module E: Parallel operations

A, B (order 1), C and D are implemented, and so is **E type 1**. **E type 2 is not**, and it is the
only feature left in this file.

**The features that are finished have left this file**: §1 (Module D - coupled operations, thesis
6.4.3), §3 (gaps filled by spline interpolation), §4 (resampling a record to 1 h), §5 (one project
file: save and load everything), §6 (zoom on the Activities Gantt time axis), §7 (the Hs-Tp grid
opened from its table cell), §8 (*Export table as...* on the Downtime tab) and §9 (*Show graph* on
the Downtime tab) are done and recorded in `progress.md` and `activeContext.md`. Their numbers are
**retired, not reused**, so a `roadmap.md` §1 / §3 / §4 / §5 / §6 / §7 / §8 / §9 reference in the
code, in the tests or in the other notes still names the same feature. §2 stays open for its type 2,
which is why the type 1 note lives in `progress.md`.

Each section states today's behaviour, the target, the decision that shapes it and what would
prove it works. Keep this file and `progress.md` in step; the short list stays in
`activeContext.md` (*Next Steps*).

| # | Feature | Comes from | Size |
|---|---|---|---|
| 2 | Module E - parallel operations, **type 2 only** | thesis 6.4.4, figure 6.11 | as large as Module D |

---

## 2. Module E - parallel operations, type 2 (thesis 6.4.4, figure 6.11)

**Today.** Type 1 is done - it left this section, not the file, so the number 2 stays open. The tasks
a `LinkKind.START_TO_START` link joins are **one operation**: `TaskSequence.parallel_groups()` reads
the cluster, `analysis/operability.combine_limits()` merges the members (lowest wind and current,
workable only where every member works, one common duration and mode) and
`analysis/linked.chain_operations()` walks it through the existing linked model, so the Downtime tab
lists one curve (`A + B`) and the Gantt already draws the two bars from the same hour
(`planned_schedule`). Still refused by name: **finish-to-finish** and **two predecessors**.

**The open case.** Type 2 - the operations may run together when the weather allows it, and may have
different durations. The four-state approach of Module D then applies (figure 6.11: `1 & 2`
parallel, then `2 & 3` parallel, then `3` alone), re-deciding at every timestep which operations are
still running together, and optionally falling back to the remaining operation's own two-state
chain for the last stretch.

**Work.**
- `core/src/simulate.cpp`: a second path beside `walk_pair` whose state is the bit mask of the
  workabilities of the operations currently in parallel (`2^k` states), the mask shrinking as each
  operation finishes.
- `core/include/markov.h` + `gui/app/bridge/markov_core.py`: the entry point and its refusal codes.
- `gui/app/analysis/operability.py`: a group whose members differ keeps type 1's union grid and takes
  the **longest** duration, and the shorter member leaves the mask when it is done.
- `gui/app/views/timeline_view.py` / `activity_view.py` / `task_detail.py`: bars that overlap in
  time, and a panel that says which operations are inside one chain.

**Decisions.**
- (a) Type 2 is an **extension, not a reproduction**: the thesis says so itself (parallel
  operations "are not yet incorporated in the proposed model" and are "a recommendation for further
  research"), so its results are labelled as ours and are not compared with a thesis figure.
- (b) One chain, not a new model: the group enters the same estimator as any other operation, so the
  sweep, the DKW band, the monthly frame and the project file keep working without a new concept.
- (c) A group is a *reading* of the sequence (`chain_operations`), never a stored object: an old
  `.mopr` needs no migration and `topological_order()` keeps working.

**Acceptance.**
- The four-state counting test by hand at `k = 2`, and figure 6.11's extra timestep of downtime in
  the shorter operation reproduced on a synthetic record.
- A member that is still running when its shorter peer finishes is not held back by it.
- Type 1 is unchanged: two identical operations still equal one operation of that duration.

---

## What each feature touches

| Feature | Python | C++ core | Tests |
|---|---|---|---|
| 2 Module E (type 2) | `analysis/operability.py`, `analysis/linked.py`, `analysis/schedule.py`, three views | `simulate.cpp`, `markov.h` | `test_linked.py`, `test_sequence.py`, `test_schedule.py` |
