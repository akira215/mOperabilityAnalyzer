# Product Context

## Why It Exists

Marine and offshore operations (installation, maintenance, transport sequences) are
governed by the weather. Planning a sequence does not only need "how often is the sea
calm" - it needs "how often does it stay calm long enough to finish task *n*, and what
does waiting for that window do to the tasks behind it".

That analysis is done today in a legacy Excel/VBA workbook driving a Win32 Markov DLL,
with a Python prototype beside it. This project replaces it with a cross-platform
application: a clean PySide6 input workflow over a performant C++ computation core. The
legacy sources and the MSc thesis describing the method are kept read-only as the
reference (where they live is in `techContext.md`).

## Problems It Solves

- **Input gathering is manual and error-prone** - the hindcast (Hs, Tp, wind, sometimes
  current) and the per-task operational limits are typed into spreadsheets by hand.
- **No data-quality checks** - nothing verifies a constant interval, gaps, missing records
  or ordering before the numbers are used.
- **The computation is slow and opaque** - a probabilistic downtime analysis over a
  100 000-sample hindcast has to be fast, repeatable and inspectable.
- **The answer is only per activity** - a plan is a *sequence*, and the existing tools
  cannot say how weather over one task delays the next.

## How It Works (target flow)

1. **Import the hindcast** - the user declares the file's layout (which line holds the
   column names, where the data starts) and binds one CSV column per quantity; the app
   validates the interval, gaps and ordering. A quantity the file does not carry is bound
   to *"Not available"*: it loads with a warning and its operational limit is skipped.
2. **Describe the record** - range tables for Hs / wind / current (an editable band step,
   one row of percentages per band and per month) and the joint Hs-Tp frequency table.
3. **Define the plan** - an ordered, linked list of tasks; per task an Hs-Tp operability
   grid, a maximum current, a maximum wind, the hours it needs (uninterruptible, or
   continuous with suspend / resume costs) and the relations to its predecessors.
4. **Compute operability** - the linked model of the thesis walks the whole sequence: one
   chain per operation, an influence period for every finish, one simulated year per sample.
5. **Read the result** - the downtime against its cumulative probability, with a 95 % band,
   plus the per-month workability and waiting time of every operation.

## User Experience Goals

- Guided input flow: import -> validate -> define -> run.
- Validation messages that say what to fix, not just that something is wrong.
- Fast feedback on every input - the range tables and the Hs-Tp grids redraw as the user
  types, and no limit already entered is silently dropped by a range change.
- A thin GUI over the heavy core; one CSV writer, one band convention, one wording per
  concept, so the tabs cannot drift apart.
