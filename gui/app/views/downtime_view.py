"""Downtime view: the linked-model downtime table of the whole sequence.

One row per downtime value and its cumulative probability, with the
Dvoretzky-Kiefer-Wolfowitz band. It is *one* table for the whole sequence, not
one per operation: the point of the linked model is that the operations are not
independent, and the downtime of the project is not the sum of what each
operation would wait for on its own.

The run is cheap (one simulated year is one sample, and a thousand of them cost
milliseconds), so the **Simulation** menu owns it: *Simulation Settings* holds
**how many simulations to run a day** - 1 to 24, spread evenly from 00:00
(:mod:`app.views.simulation_settings_dialog`) with the years, the step and the
linked mode - and *Run Simulation* simulates one year per sample for *every day
of the year at those hours*: 1 is 00:00 alone, 2 is 00:00 and 12:00, and so on.
One run already yields the downtime of each operation, the project's duration and
the total downtime, so the sweep keeps all of them: after it, the start date - a
calendar control over the whole year - and the hour, whose combo lists only the
hours the sweep computed, name a start that is already in memory, and choosing
another one is a lookup, not a simulation.

Every run also reports what it cost - the number that tells the analyst how many
samples are enough.

The curve combo chooses what the samples are: the sequence's total downtime, the
project's duration, or one task's own downtime. Switching it re-reads the run that
is already in memory - no new simulation - and the table, the graph and the export
all follow the chosen column.

The tab is two frames side by side. **Statistical Analysis** on the left holds the
run's controls, the table and the sentence under it; **Monthly Analysis** on the
right holds its own two pickers, its table and the log of the run. Each frame keeps
the controls and the words of the numbers it shows next to them, and neither depends
on the other - only the run behind them is shared. Both tables wrap their column
headers over two lines (*Downtime* over *(h)*, *Cumulative* over *probability*),
which keeps a column narrow enough for the frames to stand beside each other; the
exports and the graph legends keep the one-line names.

Under each table sits the same **Colour scale** the two percentage tables of the
analysis tabs carry (:mod:`app.views.heat`): the check box tints the numbers of
that table with the palette chosen in *Settings > Heatmap...*, and the legend
beside it draws the ramp they are tinted on. A ramp describes one table and only
the cells that are a share of it: the downtime of the left table is a value
rather than a share, so it keeps its plain background - exactly as the bound
columns of the exceedance table do. The two tables keep a ramp of their own,
because they are two views of the run rather than one: the strongest shade of the
left table is its own largest probability. The right table holds three different
quantities, so it carries **one ramp per column** instead: the downtime, the
window waiting time and the workability are each scaled to their own largest
value and each legend names its column and prints its unit (``h``, ``h``,
``%``). One maximum over the three would let whichever column happens to hold the
larger number decide the shade of the others, and 30 hours would read paler than
30 %.

Two buttons sit under the controls of the left frame, on a row of their own. *Export
table as...* writes the table on screen to a CSV file
(:func:`~app.analysis.linked.downtime_frame` supplies the columns, as percentages
with the table's own two decimals) and *Show graph* opens the same numbers as three
curves against downtime - the cumulative probability and the two edges of the band
(see :mod:`app.views.downtime_chart`). Both stay disabled until there is a table,
and an open graph follows the tab: it is redrawn by every sweep, by every other
curve and by every other start, and it is closed when a run is refused or the data
goes away.

A run stays on screen until the next one replaces it, so the table can be older
than the settings, the record or the plan behind it. The tab says so instead of
throwing the numbers away: the coloured strip above the table names every
difference (:mod:`app.analysis.staleness`) and offers the one button that ends it,
*Run Simulation*. Until then the combos keep the run's own operations, because
they are the columns of that table.

The **Monthly Analysis** frame beside it asks a finer question in the same breath:
not *what does the year look like* but *what does one point of a month look like*.
The month is cut into as many equal parts as the settings say (*points per month*,
1 to 20), the first day of each part stands for it, and every row reports that
day at the chosen percentile - the downtime of the model, and the window waiting
time and workability of the hindcast - for the whole project or for one
operation. It is the same run either way: the sweep computes every day, so the
scope, the percentile and the points a month are lookups, never a simulation.
*Export table as...* writes the rows on screen (:func:`~app.analysis.linked.monthly_frame`),
and *Show graph* opens the graph (:mod:`app.views.daily_chart`): the same points,
six curves for P25 ... P90. The window follows the tab the same way - redrawn by
another hour, closed when the run goes. Under its table sits the log of the run -
the model's library, the sweep and what it took, the mode and the operations with
their influence periods - the part of the run its two tables do not show.

What that frame shows is also what a project file keeps of it
(:mod:`app.models.project`): the three columns of every scope, at the percentile
on screen, as the numbers themselves rather than as the ``(day, year)`` grids
behind them, and the six curves of its graph for every scope and metric, point by
point. A reopened project therefore prints the same rows *and* opens the same
graph without the simulated years and without the core library; another
percentile of the table is the one thing left that needs *Run Simulation*, which
is exactly what the run's controls are for.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..analysis import daily, staleness
from ..analysis.linked import (
    DEFAULT_POINTS_PER_MONTH,
    DOWNTIME_HEADERS,
    MAX_POINTS_PER_MONTH,
    MIN_POINTS_PER_MONTH,
    MONTHLY_HEADERS,
    DowntimeTable,
    LinkedModelError,
    Percentile,
    SimulationSettings,
    date_label,
    downtime_frame,
    downtime_table,
    hours_label,
    linked_inputs,
    monthly_frame,
    operation_names,
    start_step,
    sweep_hours,
    sweep_starts,
    timestep_minutes,
)
from ..bridge.markov_core import MarkovCore, MarkovCoreError
from ..models.metocean import MetoceanFormatError, MetoceanSeries, write_csv_frame
from ..models.sequence import TaskSequence
from .daily_chart import DailyChartDialog
from .downtime_chart import DowntimeChartDialog
from .heat import (
    DEFAULT_PALETTE,
    HeatPalette,
    HeatScale,
    heat_colour,
    percentage_maximum,
)
from .simulation_settings_dialog import SimulationSettingsDialog


#: The simulated year is a non-leap one, so the calendar control offers exactly it.
YEAR = 2001
FIRST_DAY = QDate(YEAR, 1, 1)
LAST_DAY = QDate(YEAR, 12, 31)

#: Hint shown before anything has been run.
EMPTY_MESSAGE = (
    "Use Simulation > Run Simulation: every day of the year is simulated at the "
    "hours of the simulation settings, from 00:00, and the table lists the "
    "downtime of the sequence from the selected start against its cumulative "
    "probability, with the 95 % DKW band."
)

#: The percentile the monthly analysis reports until another one is picked: the
#: median, the number the tab's summary leads with.
MONTHLY_LEVEL = 50.0

#: Seed of the random stream. Fixed, so the same inputs give the same table.
SEED = 1

#: The coloured strip above the table: the run is older than the settings, the
#: record or the plan the tab holds now. Amber - the colour the import tab's
#: status line gives a warning - because it is a warning the next run ends, not
#: an error the analyst has to answer.
STALE_TITLE = (
    "These results are out of date - they were computed before the changes below."
)
STALE_LEAD = "Changed since this run:"
STALE_HINT = (
    "Use Simulation > Run Simulation - or the button on the right - to simulate "
    "again and clear this warning."
)

#: The two-line spelling the two tables show, so that a column stays narrow enough
#: for the *Statistical Analysis* and *Monthly Analysis* frames to stand side by
#: side. They are :data:`~app.analysis.linked.DOWNTIME_HEADERS` and
#: :data:`~app.analysis.linked.MONTHLY_HEADERS` broken over two lines: the CSV
#: exports, the graph legends and the stored tables keep the one-line spelling, and
#: a test pins each pair together so the two cannot drift apart.
DOWNTIME_HEADER_LABELS = (
    "Downtime\n(h)",
    "Cumulative\nprobability",
    "95 %\nlower bound",
    "95 %\nupper bound",
)
MONTHLY_HEADER_LABELS = (
    "Month",
    "Downtime\n(h)",
    "Window\nWaiting (h)",
    "Workability\n(%)",
)

#: The columns of the downtime table the colour scale tints: its three
#: percentages. The downtime itself is a value rather than a share of the table,
#: so it keeps its plain background - exactly as the bound columns of the
#: exceedance table do.
PERCENT_COLUMNS = (1, 2, 3)

#: The columns of the monthly analysis the colour scale tints: all three, each
#: against the ramp of its own. The downtime, the window waiting time and the
#: workability share no unit, so one maximum over the table would let whichever
#: column happens to hold the larger number flatten the other two - a point of 30
#: hours would be the palest cell of the lot beside a workability of 100 %.
MONTHLY_HEAT_COLUMNS = (1, 2, 3)

#: The unit each of those ramps is labelled with, in the order of
#: :data:`MONTHLY_HEAT_COLUMNS`: the table's own units, so the legend of a column
#: can never claim a unit the column does not print.
MONTHLY_HEAT_UNITS = ("h", "h", "%")


class DowntimeView(QWidget):
    """The Downtime tab: the linked model, swept over the start dates of a year."""

    #: Message for the window's status bar (results of an export, mostly).
    statusMessage = Signal(str)

    #: Emitted with the folder an export was written to, so the window can
    #: remember it for the next run (``app.preferences``). A cancelled dialog
    #: never emits.
    folderUsed = Signal(object)  # emits a Path

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.series: MetoceanSeries | None = None
        self.sequence: TaskSequence | None = None
        self._markov: MarkovCore | None = None
        self._inputs = None
        #: The run of the selected start, and every run of the last sweep.
        self._result: dict | None = None
        self._results: dict[tuple[int, int, int], dict] = {}
        #: What *Run Simulation* would run now: the years, the step, the linked
        #: mode and the runs a day. The Simulation menu's settings dialog edits
        #: it; a project file's run and the record's interval fill it in.
        self.settings = SimulationSettings()
        #: The hours the last sweep computed (one entry per run a day).
        self._hours: list[int] = []
        #: What the last sweep cost: the simulated years, the model, the time.
        self._sweep_years = 0
        self._sweep_linked = True
        self._sweep_ms = 0
        self._table = None
        #: The monthly analysis on screen, keyed by its headers (``None`` when the
        #: frame holds nothing): what its colour scale is scaled against.
        self._monthly_grid: dict[str, np.ndarray] | None = None
        #: Palette the two colour scales take their hues from - the window's
        #: *Settings > Heatmap...* choice, pushed in by ``set_heatmap_palette``.
        self._heat_palette = DEFAULT_PALETTE
        self._periods: list = []
        self._prepared_ms = 0
        self._start_step = 0
        self._signature = None
        #: What the run on screen was computed from - its settings, its record and
        #: its plan (:class:`~app.analysis.staleness.RunSnapshot`) - so the strip
        #: above the table can name what moved since. ``None`` while nothing is run.
        self._snapshot: staleness.RunSnapshot | None = None
        #: The run a project file carried, while the tab shows a stored table
        #: instead of one it computed: ``{"numbers", "tables", "reported",
        #: "monthly", "daily"}``, the monthly analysis and the graph's curves
        #: being ``None`` for a file that kept neither. ``None`` as soon as the tab
        #: owns its runs again (a sweep, a new plan).
        self._restored: dict | None = None
        #: True while the controls are filled - that is not the user's choice.
        self._syncing = False
        #: Graph window, created on first use and parented to the tab.
        self._chart_dialog: DowntimeChartDialog | None = None
        #: Daily graph window, created on first use and parented to the tab.
        self._daily_dialog: DailyChartDialog | None = None
        #: Folder of the last CSV export - the fallback for the next dialog when the
        #: analysed series has no source file (the imported file's folder wins).
        #: The window seeds it with the folder it remembers from the last run.
        self._export_dir = Path.home()
        self._build()

    # -- what the rest of the application sees -----------------------------

    def set_inputs(self, series, sequence) -> None:
        """Take the series and the sequence to analyse.

        A run already on screen **stays**: its numbers belong to the settings, the
        record and the plan it was made with, and dropping them would throw away
        what the analyst is reading. What moved is said instead - the coloured
        strip above the table names every difference
        (:func:`~app.analysis.staleness.changes`) - and the next *Run Simulation*
        replaces the table and clears the strip. The combos keep that run's own
        operations until then, because they are the columns of its table.

        With nothing on screen the combos list the **operations** the model runs
        and not the tasks: tasks a ``START_TO_START`` link joins are one operation
        (section 6.4.4, type 1) and get one curve, named after its members
        (``"A + B"``). The step follows the record's own interval, which is the
        only one the model accepts.
        """
        self.series = series
        self.sequence = sequence
        if series is not None:
            # The model reads one sample as one step, so the settings start from the
            # record's own interval - the dialog shows it and *Run* uses it.
            self.settings.step_minutes = timestep_minutes(series)
        if self.has_run:
            self._refresh_stale()
            return

        names = operation_names(sequence) if sequence is not None else []
        signature = (
            id(series) if series is not None else None,
            tuple(names),
        )
        if signature == self._signature:
            self._refresh_stale()
            return
        self._signature = signature

        self._reset_run()  # nothing to show: the empty state, no graph of an old run
        self._fill_curve_choices(names)
        self._refresh_stale()

    def _fill_curve_choices(self, names: list[str]) -> None:
        """Offer the curves the model reports: the two totals and one per operation.

        The monthly analysis offers the whole project first and then the same
        operations, so its default scope is the project rather than its last task.
        """
        self.curve_combo.clear()
        self.curve_combo.addItem("Total downtime")
        self.curve_combo.addItem("Project duration")
        self.op_combo.clear()
        self.op_combo.addItem(daily.PROJECT_LABEL)
        for name in names:
            self.curve_combo.addItem(name)
            self.op_combo.addItem(name)
        self.op_combo.setCurrentIndex(0)
        self._update_actions()  # the scope picker lives again with a plan on screen

    # -- naming what moved since the run on screen -------------------------

    def stale_changes(self) -> list[str]:
        """What moved since the run on screen, one short line per change.

        Empty while nothing is run, and while the run still answers for the
        settings, the record and the plan the tab holds
        (:func:`~app.analysis.staleness.changes`). The strip above the table shows
        the same lines, and the rest of the application asks here.
        """
        if self._snapshot is None:
            return []
        return staleness.changes(
            self._snapshot, self.settings, self.series, self.sequence
        )

    def _analysed_series(self):
        """The record the run on screen read - not necessarily the one loaded now.

        A table stays when the record is replaced, and its diagnostics still belong
        to the record it was computed from: the timestamps behind ``workable`` and
        the folder its exports default to are that record's, while the strip above
        the table says the two are no longer the same data.
        """
        if self._snapshot is not None and self._snapshot.series is not None:
            return self._snapshot.series
        return self.series

    def _refresh_stale(self) -> None:
        """Show or hide the strip, and write the differences it names.

        Called whenever an input can move: a new record or plan, the settings
        dialog's OK, the end of a run (which clears it) and the tab's own
        re-entry. The strip is hidden - not emptied - when there is nothing to
        say, so the table keeps its place.
        """
        found = self.stale_changes()
        self._stale_banner.setVisible(bool(found))
        if not found:
            return
        lines = "\n".join(f"    -  {change}" for change in found)
        self._stale_detail.setText(f"{STALE_LEAD}\n{lines}")

    # -- a run handed over by a project file (roadmap §5) -------------------

    @property
    def has_run(self) -> bool:
        """True while the tab shows a run - one computed here or read from a file."""
        return self._table is not None

    @property
    def has_monthly(self) -> bool:
        """True while the monthly analysis reports numbers - a run, or a file's own.

        The frame's export, its graph and its colour scale follow this rather than
        :attr:`has_run`, because a project file carries the monthly numbers
        themselves: they come back with the table, without the simulated years.
        Another percentile still needs those years - the file keeps the one
        percentile it shows, not the six its graph draws - so the percentile
        picker waits for *Run Simulation*, while the graph has curves of its own
        (:attr:`has_daily`).

        A stored resolution answers only at the resolution it was written for
        (:meth:`_restored_monthly`), so settings that moved *points per month*
        away from it leave nothing to report until the runs are computed again.
        """
        if self._result is not None and self._inputs is not None:
            return True
        return (
            self._restored_monthly(self.op_combo.currentIndex(), self.monthly_level())
            is not None
        )

    @property
    def has_daily(self) -> bool:
        """True while the daily graph has curves - a run's, or a file's own.

        The graph draws six percentiles of every point of the year, which only
        the ``(day, year)`` grids of a run can make; a project file therefore
        keeps the curves themselves (:meth:`_daily_state`), so a reopened project
        opens the same picture without simulating anything again. A run in memory
        answers from its grids, and needs the record behind them, exactly as
        before.
        """
        if self._restored_daily(0, daily.DOWNTIME_METRIC) is not None:
            return True
        return (
            self._result is not None
            and self._inputs is not None
            and self._analysed_series() is not None
        )

    def run_state(self) -> dict | None:
        """The run on screen as plain JSON, for a project file (roadmap §5).

        The controls say how the run was made - the start, the simulated years,
        the timestep, the mode, the seed, the curve on screen - and ``curves``
        holds the ECDF rows and the reported percentiles of *every* curve of that
        start, so a reopened project shows the same table without the core library
        and without simulating anything (decision (c)). ``monthly`` holds what the
        frame beside it holds, as the numbers of the table (:meth:`_monthly_state`),
        and ``daily`` the six curves of its graph for every scope and metric
        (:meth:`_daily_state`): the two parts of the tab the run's rows could not
        do without.
        ``None`` when there is no table to write. A table that has gone out of
        date is still written: it is what the tab shows, and its own
        ``years``/``step_minutes``/``linked`` say how it was made, while the strip
        above it in the session says what moved.
        """
        numbers = self._run_numbers()
        key = self.start_key()
        if numbers is None or key is None:
            return None
        tables = self._tables()
        if not tables:
            return None
        month, day, hour = key
        return {
            "start": {"month": month, "day": day, "hour": hour},
            "years": numbers["years"],
            "step_minutes": numbers["step_minutes"],
            "linked": numbers["linked"],
            "seed": SEED,
            "curve": self.curve_combo.currentIndex(),
            "points_per_month": self.points_per_month(),
            "hours": list(self._hours),
            "runs": numbers["runs"],
            "n_ops": numbers["n_ops"],
            "steps": numbers["steps"],
            "censored": numbers["censored"],
            "prepared_ms": numbers["prepared_ms"],
            "sweep_ms": numbers["sweep_ms"],
            "curves": [table.to_dict() for table in tables],
            "monthly": self._monthly_state(),
            "daily": self._daily_state(),
        }

    def _monthly_state(self) -> dict | None:
        """The monthly analysis as plain JSON, beside the table it belongs to.

        The table and its three colour ramps are drawn from ``(day, year)`` grids
        that only a run can make, so what is written is the numbers themselves:
        every scope of the picker at the percentile on screen, one ``(12, points)``
        grid per column, and a point no year answered left ``null`` - which is
        also the only spelling JSON has for a missing number.

        Every scope and not just the one on screen, so the scope picker keeps
        working after reopening (a lookup either way, never a simulation), while
        the percentile picker beside it waits for *Run Simulation*: the file
        carries the one percentile it shows, and the six the graph draws are
        :meth:`_daily_state`'s own block.

        ``None`` when the frame holds nothing - before a run, and after a project
        whose own file kept no monthly numbers was opened.
        """
        level = self.monthly_level()
        scopes = []
        for index in range(self.op_combo.count()):
            values = self.monthly_values(index, level)
            if values is None:
                return None
            scopes.append(
                {
                    header: _grid_to_json(values[header])
                    for header in MONTHLY_HEADERS[1:]
                }
            )
        if not scopes:
            return None
        return {
            "level": level,
            "scope": self.op_combo.currentIndex(),
            "scopes": scopes,
        }

    def _daily_state(self) -> list | None:
        """The daily graph as plain JSON: six curves per scope and per metric.

        The graph draws six percentiles of every point of the year, which only
        the ``(day, year)`` grids of a run can make - so what a project file keeps
        is the curves themselves (:meth:`~app.analysis.daily.DailyCurves.to_dict`):
        the project and every operation, all three metrics, at the points of the
        resolution on screen. That is exactly what *Show graph* draws, so a
        reopened project opens the same picture without the simulated years and
        without this record.

        A run in memory answers from its grids, and a run read from a file
        carries its own curves forward - resaving a reopened project therefore
        loses nothing back. A scope that cannot be drawn is written as ``null`` in
        its own place, so it neither invents curves nor shifts its neighbour's;
        ``None`` for the whole block when no scope can be drawn at all, which is
        also what a file written before the graph was kept reads as.
        """
        entries = []
        for index in range(self.op_combo.count()):
            curves = {}
            for metric in daily.METRICS:
                found = self.daily_curves(metric, index)
                if found is None:
                    curves = None  # this scope has no graph: a null in its place
                    break
                curves[metric] = found.to_dict()
            entries.append(curves)
        return entries if any(entries) else None

    def _run_numbers(self) -> dict | None:
        """The counts and timings of the run on screen - what the file and the tab say."""
        if self._restored is not None:
            return dict(self._restored["numbers"])
        if self._result is None or self._inputs is None:
            return None
        return {
            "years": self._sweep_years,
            "linked": self._sweep_linked,
            "step_minutes": self._inputs.step_minutes,
            "runs": len(self._results),
            "n_ops": self._inputs.n_ops,
            "steps": int(self._result["steps"]),
            "censored": int(self._result["censored"]),
            "prepared_ms": self._prepared_ms,
            "sweep_ms": self._sweep_ms,
        }

    def _tables(self) -> list:
        """Every curve's table of the run on screen, in the curve combo's order.

        A run in memory builds them from its samples - one ECDF per curve, no new
        simulation - and a run read from a file returns the tables it carried.
        Empty when there is nothing to write: no run, or a core that cannot make
        the tables (the project is then saved without results).
        """
        if self._restored is not None:
            return list(self._restored["tables"])
        if self._markov is None or self._result is None or self._inputs is None:
            return []
        step = self._inputs.step_hours
        try:
            return [
                downtime_table(self._markov, self._samples_of(self._result, index), step)
                for index in range(self.curve_combo.count())
            ]
        except (MarkovCoreError, ValueError):
            return []

    def set_run(self, data) -> bool:
        """Show the run a project file carries: its table and its controls, no run.

        Nothing is simulated and the core library is not needed - the ECDF rows of
        every curve are rebuilt from the file, and the monthly analysis comes back
        as the numbers it kept - so the tab shows what the sweep that wrote the
        file produced (roadmap §5, decision (c)). The controls come back with it,
        so *Run Simulation* recomputes that sweep; the daily graph needs the runs
        themselves (six percentiles of every point, not the one the file kept) and
        waits for that run, at the resolution the file recorded, since that one it
        does carry.

        Returns ``True`` when a table was restored, and ``False`` - with the tab
        left empty - for a project without a run or one whose tables cannot be
        read, saying why under the table.

        The restored run becomes the tab's reference point, exactly as a sweep
        does: the settings, the record and the plan it came back with are what the
        strip above the table compares against, so a project whose record or plan
        was edited after it was saved says what moved, and *Run Simulation*
        replaces the stored table with a computed one.
        """
        self._restored = None
        if not data:
            self._reset_run()  # a project without a run leaves the tab empty
            return False
        try:
            start = data["start"]
            numbers = {
                "years": int(data["years"]),
                "linked": bool(data["linked"]),
                "step_minutes": int(data["step_minutes"]),
                "runs": int(data["runs"]),
                "n_ops": int(data["n_ops"]),
                "steps": int(data["steps"]),
                "censored": int(data["censored"]),
                "prepared_ms": int(data.get("prepared_ms", 0)),
                "sweep_ms": int(data.get("sweep_ms", 0)),
            }
            month = int(start["month"])
            day = int(start["day"])
            hour = int(start["hour"])
            hours = [int(value) for value in data["hours"]]
            curve = int(data["curve"])
            blocks = list(data["curves"])
            # A file written before the monthly analysis existed carries no
            # resolution: it gets the tab's own default, and a hand-edited one is
            # clamped to what the settings form offers.
            points = int(data.get("points_per_month", DEFAULT_POINTS_PER_MONTH))
            points = min(max(points, MIN_POINTS_PER_MONTH), MAX_POINTS_PER_MONTH)
        except (KeyError, TypeError, ValueError) as exc:
            return self._refuse_restore(f"its controls cannot be read ({exc})")
        if not QDate(YEAR, month, day).isValid():
            return self._refuse_restore(
                f"its start date ({day}/{month}) is not a day of the year"
            )
        if not hours or hour not in hours:
            return self._refuse_restore(
                f"its start hour ({hour:02d}:00) is not one of the hours it computed"
            )
        if not blocks:
            return self._refuse_restore("it holds no curve")
        try:
            tables = [DowntimeTable.from_dict(block) for block in blocks]
        except ValueError as exc:
            return self._refuse_restore(f"its table cannot be read ({exc})")
        # The monthly analysis travels as the numbers of its own table: every
        # scope at the percentile the file was saved at. A block that cannot be
        # read costs those numbers alone - the table above it is worth more than
        # the frame beside it - so it falls back to the empty monthly analysis.
        monthly = _restored_monthly_block(data.get("monthly"), points)
        # The daily graph travels as its six curves, one set per scope and
        # metric: the percentiles of the same points, which only the simulated
        # years could compute again. A block that cannot be read costs the graph
        # alone, and a file that kept none greys *Show graph* until a run.
        graph = _restored_daily_block(data.get("daily"))

        self._restored = {
            "numbers": numbers,
            "tables": tables,
            "reported": [_stored_percentiles(block) for block in blocks],
            "monthly": monthly,
            "daily": graph,
        }
        # The controls come back with the run, so *Run Simulation* recomputes the
        # sweep the file carries and the settings dialog shows it.
        self.settings = SimulationSettings(
            years=numbers["years"],
            step_minutes=numbers["step_minutes"],
            linked=numbers["linked"],
            runs_per_day=len(hours),
            points_per_month=points,
        )
        self._hours = hours
        self._sweep_years = numbers["years"]
        self._sweep_linked = numbers["linked"]
        self._sweep_ms = numbers["sweep_ms"]
        self._prepared_ms = numbers["prepared_ms"]
        self._syncing = True
        try:
            self.hour_combo.clear()
            for value in hours:
                self.hour_combo.addItem(f"{value:02d}:00")
            self.hour_combo.setCurrentIndex(hours.index(hour))
            self.date_edit.setDate(QDate(YEAR, month, day))
            if 0 <= curve < self.curve_combo.count():
                self.curve_combo.setCurrentIndex(curve)
            # The two monthly pickers come back where they were saved: the scope
            # the frame showed, and the one percentile the file carries.
            if monthly is not None:
                if monthly["scope"] < self.op_combo.count():
                    self.op_combo.setCurrentIndex(monthly["scope"])
                self.percentile_combo.setCurrentIndex(
                    list(daily.DAILY_PERCENTILES).index(monthly["level"])
                )
        finally:
            self._syncing = False
        self._show_restored()
        # The frame beside the table shows the numbers the file kept - or, for a
        # file written before the monthly analysis was kept, stays empty at the
        # resolution it recorded until *Run Simulation* recomputes the runs.
        self._fill_monthly()
        # The run the file carried is the tab's reference point from here on.
        self._snapshot = staleness.take(self.settings, self.series, self.sequence)
        self._refresh_stale()
        return True

    def _refuse_restore(self, reason: str) -> bool:
        """Say why a project's run cannot be shown, under the emptied table."""
        self._table = None
        self._snapshot = None  # nothing on screen: nothing to be out of date
        self._clear_tables()
        self.summary_label.setText(
            f"The downtime run of the project cannot be shown: {reason}. Restore "
            "its metocean data and plan and use Simulation > Run Simulation to "
            "compute it again."
        )
        self.log.setPlainText("")
        self._update_actions()
        self._refresh_stale()
        return False

    # -- construction ------------------------------------------------------

    def _build(self) -> None:
        # Two frames side by side, each with the controls of its own numbers: the
        # run's statistics on the left, the monthly analysis (and the log of the run)
        # on the right. Only the run behind them is shared, so neither frame has to
        # know what the other one is showing.
        layout = QHBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(self._build_statistics_frame(), 1)
        layout.addWidget(self._build_monthly_frame(), 1)

    def _build_statistics_frame(self) -> QGroupBox:
        """*Statistical Analysis*: the run's controls, its table and its summary."""
        frame = QGroupBox("Statistical Analysis")
        column = QVBoxLayout(frame)
        column.addLayout(self._build_controls())
        column.addWidget(self._build_stale_banner())

        self.table = QTableWidget(0, len(DOWNTIME_HEADERS))
        # Two-line headings: they keep the four columns narrow enough for the
        # monthly analysis to stand beside them (see DOWNTIME_HEADER_LABELS).
        self.table.setHorizontalHeaderLabels(list(DOWNTIME_HEADER_LABELS))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        column.addWidget(self.table, 1)
        column.addLayout(self._build_heat_row())

        self.summary_label = QLabel(EMPTY_MESSAGE)
        self.summary_label.setWordWrap(True)
        column.addWidget(self.summary_label)
        return frame

    def _build_monthly_frame(self) -> QGroupBox:
        """*Monthly Analysis*: its pickers, its table and the log of the run."""
        frame = QGroupBox("Monthly Analysis")
        column = QVBoxLayout(frame)
        column.addLayout(self._build_monthly_controls())
        self.monthly_table = QTableWidget(0, len(MONTHLY_HEADERS))
        self.monthly_table.setHorizontalHeaderLabels(list(MONTHLY_HEADER_LABELS))
        self.monthly_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # The analysis takes the room of a table, and the log below it - a fixed
        # handful of lines - the room of a note.
        column.addWidget(self.monthly_table, 3)
        column.addLayout(self._build_monthly_heat_row())
        self._clear_monthly()
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        column.addWidget(self.log, 2)
        return frame

    def _build_heat_row(self) -> QHBoxLayout:
        """*Colour scale* and the legend of the downtime table's ramp.

        The two sit together, right under the table they describe: the check box
        turns the tint off for a plain table and the legend says what its
        strongest shade means. Only the percentage cells take the ramp - a
        downtime is a value rather than a share of the table - so the ramp can
        never be read as a comment on a number of hours.
        """
        row = QHBoxLayout()
        self.heat_check = QCheckBox("Colour scale")
        self.heat_check.setChecked(True)
        self.heat_check.setToolTip(
            "Tint the percentage cells of the table by their value: the strongest "
            "shade is the largest percentage on screen, a 0 % cell stays plain. "
            "The downtime column keeps its normal background."
        )
        self.heat_check.toggled.connect(self._on_heat_toggled)
        row.addWidget(self.heat_check)
        self.heat_scale = HeatScale()
        self.heat_scale.setToolTip(
            "The ramp of the table: the left end is 0 % and the right end the "
            "largest percentage on screen. The tint follows the square root of a "
            "percentage, so the small ones stay visible too."
        )
        row.addWidget(self.heat_scale)
        row.addStretch(1)
        # Nothing to shade and nothing to describe before a table.
        self.heat_check.setEnabled(False)
        self.heat_scale.setVisible(False)
        return row

    def _build_monthly_heat_row(self) -> QVBoxLayout:
        """*Colour scale* and one legend per column of the monthly table.

        The three columns are three different quantities - hours twice and a share
        of the year once - so they cannot share a ramp: each is tinted against its
        own largest value, and each legend names the column it describes and the
        unit that column prints. A single bar over the three would have to be read
        against a maximum that belongs to one column only, which is exactly the
        mistake the two frames side by side are built to avoid.
        """
        block = QVBoxLayout()
        row = QHBoxLayout()
        self.monthly_heat_check = QCheckBox("Colour scale")
        self.monthly_heat_check.setChecked(True)
        self.monthly_heat_check.setToolTip(
            "Tint every column of the table by its own values: the strongest shade "
            "of a column is that column's largest value on screen, a 0 point stays "
            "plain. Each column is scaled to itself, so hours and percentages "
            "never share a ramp. The dates keep their normal background."
        )
        self.monthly_heat_check.toggled.connect(self._on_monthly_heat_toggled)
        row.addWidget(self.monthly_heat_check)
        row.addStretch(1)
        block.addLayout(row)
        # One bar per column, named after the column and written in its unit.
        self.monthly_heat_titles: dict[int, QLabel] = {}
        self.monthly_heat_scales: dict[int, HeatScale] = {}
        for column, unit in zip(MONTHLY_HEAT_COLUMNS, MONTHLY_HEAT_UNITS):
            line = QHBoxLayout()
            title = QLabel(MONTHLY_HEADERS[column])
            line.addWidget(title)
            self.monthly_heat_titles[column] = title
            scale = HeatScale(unit=unit)
            scale.setToolTip(
                f"The ramp of the {MONTHLY_HEADERS[column]} column: the left end is "
                "0 and the right end this column's largest value on screen. The "
                "tint follows the square root of a value, so the small ones stay "
                "visible too."
            )
            line.addWidget(scale, 1)
            block.addLayout(line)
            self.monthly_heat_scales[column] = scale
            # Nothing to describe before a table, for any of the three.
            title.setVisible(False)
            scale.setVisible(False)
        self.monthly_heat_check.setEnabled(False)
        return block

    def _build_stale_banner(self) -> QWidget:
        """The strip that says the table is older than its inputs (hidden at first).

        Amber, the colour of a warning rather than an error, with the warning and
        its two lines of detail on the left and the one button that ends it on the
        right. It is a *label* rather than a modal message on purpose: the table
        behind it stays readable - that is the whole point of keeping the run on
        screen.
        """
        banner = QWidget()
        banner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        banner.setStyleSheet(
            "background-color: #fdf3d7; border: 1px solid #e0b642; border-radius: 4px;"
        )
        row = QHBoxLayout(banner)
        row.setContentsMargins(10, 8, 10, 8)
        words = QVBoxLayout()
        self._stale_title = QLabel(STALE_TITLE)
        self._stale_title.setWordWrap(True)
        self._stale_title.setStyleSheet(
            "border: none; background: transparent; color: #6b4a00; "
            "font-weight: bold;"
        )
        words.addWidget(self._stale_title)
        self._stale_detail = QLabel("")
        self._stale_detail.setWordWrap(True)
        self._stale_detail.setStyleSheet(
            "border: none; background: transparent; color: #6b4a00;"
        )
        words.addWidget(self._stale_detail)
        hint = QLabel(STALE_HINT)
        hint.setWordWrap(True)
        hint.setStyleSheet("border: none; background: transparent; color: #6b4a00;")
        words.addWidget(hint)
        row.addLayout(words, 1)
        self._stale_button = QPushButton("Run Simulation")
        self._stale_button.setToolTip(
            "Simulate the year again with the settings, the record and the plan the "
            "tab holds now - the same sweep as Simulation > Run Simulation."
        )
        self._stale_button.setStyleSheet(
            "QPushButton { background-color: #e0b642; color: #3d2a00; "
            "border: 1px solid #b8901f; border-radius: 4px; padding: 5px 12px; "
            "font-weight: bold; }"
            " QPushButton:hover { background-color: #ecc75c; }"
        )
        self._stale_button.clicked.connect(self.run_simulation)
        row.addWidget(self._stale_button)
        banner.setVisible(False)
        self._stale_banner = banner
        return banner

    def _build_controls(self) -> QVBoxLayout:
        """Which run is on screen, then the two things to do with its table.

        Two rows, not one: the frame shares the tab with the monthly analysis, so a
        single row of pickers *and* the two buttons - the buttons are the widest
        things in it - would set the whole tab wider than the window it opens in.
        """
        controls = QVBoxLayout()
        pickers = QHBoxLayout()
        pickers.addWidget(QLabel("Start date:"))
        self.date_edit = QDateEdit(FIRST_DAY)
        self.date_edit.setDisplayFormat("d MMMM")
        self.date_edit.setCalendarPopup(True)
        # The model simulates one non-leap year, so the calendar offers that year.
        self.date_edit.setMinimumDate(FIRST_DAY)
        self.date_edit.setMaximumDate(LAST_DAY)
        self.date_edit.setToolTip(
            "The day of the year to show: pick it in the calendar. The last sweep "
            "computed every day of the year at every one of its hours, so choosing "
            "another day only re-reads its run - no simulation."
        )
        self.date_edit.setEnabled(False)
        self.date_edit.dateChanged.connect(self._on_start_changed)
        pickers.addWidget(self.date_edit)
        self.hour_combo = QComboBox()
        self.hour_combo.setMinimumWidth(80)
        self.hour_combo.setToolTip(
            "The hours the last sweep computed, for every day of the year: one entry "
            "per run a day, from 00:00. Only a computed hour can be picked."
        )
        self.hour_combo.setEnabled(False)
        self.hour_combo.currentIndexChanged.connect(self._on_start_changed)
        pickers.addWidget(self.hour_combo)

        pickers.addWidget(QLabel("Curve:"))
        self.curve_combo = QComboBox()
        self.curve_combo.currentIndexChanged.connect(self._fill_table)
        pickers.addWidget(self.curve_combo, 1)
        controls.addLayout(pickers)

        # Both act on the table below, so they stay grey until there is one.
        buttons = QHBoxLayout()
        self.export_button = QPushButton("Export table as...")
        self.export_button.setToolTip(
            "Write the table to a new CSV file: one row per downtime value, with "
            "the cumulative probability and the two bounds of the 95 % band, as "
            "the percentages the table shows."
        )
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self._export_table)
        buttons.addWidget(self.export_button)
        self.chart_button = QPushButton("Show graph")
        self.chart_button.setToolTip(
            "Plot the same numbers against downtime: the cumulative probability as "
            "one curve, with the two edges of the 95 % band around it."
        )
        self.chart_button.setEnabled(False)
        self.chart_button.clicked.connect(self._show_chart)
        buttons.addWidget(self.chart_button)
        buttons.addStretch(1)
        controls.addLayout(buttons)
        return controls

    def _build_monthly_controls(self) -> QVBoxLayout:
        """What the monthly analysis measures - and the two ways out of it.

        Two rows for the same reason as :meth:`_build_controls`, so that the two
        frames keep the same shape.
        """
        controls = QVBoxLayout()
        pickers = QHBoxLayout()
        pickers.addWidget(QLabel("Scope:"))
        self.op_combo = QComboBox()
        self.op_combo.setToolTip(
            "What the table measures: the whole project at once, or one operation "
            "of the sequence and its own hours of downtime."
        )
        self.op_combo.currentIndexChanged.connect(self._fill_monthly)
        pickers.addWidget(self.op_combo, 1)
        pickers.addWidget(QLabel("Percentile:"))
        self.percentile_combo = QComboBox()
        self.percentile_combo.setToolTip(
            "The percentile every point reports: P50 is the median, P90 the "
            "unlucky year that one point in ten is worse than."
        )
        for level in daily.DAILY_PERCENTILES:
            self.percentile_combo.addItem(daily.percentile_label(level))
        self.percentile_combo.setCurrentIndex(
            list(daily.DAILY_PERCENTILES).index(MONTHLY_LEVEL)
        )
        self.percentile_combo.setEnabled(False)
        self.percentile_combo.currentIndexChanged.connect(self._fill_monthly)
        pickers.addWidget(self.percentile_combo)
        controls.addLayout(pickers)

        # Both act on the monthly analysis, so they wait for a run as well.
        buttons = QHBoxLayout()
        self.monthly_export_button = QPushButton("Export table as...")
        self.monthly_export_button.setToolTip(
            "Write the monthly analysis to a new CSV file: one row per point - "
            "the downtime, the window waiting time and the workability of the "
            "selected scope at the selected percentile - as the table shows them."
        )
        self.monthly_export_button.setEnabled(False)
        self.monthly_export_button.clicked.connect(self._export_monthly)
        buttons.addWidget(self.monthly_export_button)
        self.daily_button = QPushButton("Show graph")
        self.daily_button.setToolTip(
            "Plot the points of the monthly analysis as six percentiles - P25 to "
            "P90 - of the model's downtime, or of the hindcast's own window "
            "waiting and workability, for one task or the whole project."
        )
        self.daily_button.setEnabled(False)
        self.daily_button.clicked.connect(self._show_daily_chart)
        buttons.addWidget(self.daily_button)
        buttons.addStretch(1)
        controls.addLayout(buttons)
        return controls

    # -- the settings and the sweep ----------------------------------------

    def edit_simulation_settings(self) -> bool:
        """Open *Simulation > Simulation Settings*: the controls of the next run.

        The dialog starts from the settings the tab holds and writes them back in
        one go, so a cancelled dialog changes nothing and an accepted one changes
        the next run only - the table on screen still says what it was run with.

        Returns ``True`` when the settings were changed.
        """
        dialog = SimulationSettingsDialog(self, self.settings)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            self.set_settings(dialog.settings())
            return True
        finally:
            dialog.deleteLater()

    def set_settings(self, settings: SimulationSettings) -> None:
        """Take the settings of the next run (what the dialog's OK writes).

        A table already on screen stays, and the strip above it starts naming what
        the new settings changed - the table is older than them now. The monthly
        analysis is the one exception: it is drawn from the run in memory at a
        resolution the settings choose, so another *points per month* re-reads it
        on the spot and nothing is simulated again
        (:meth:`points_per_month`).
        """
        self.settings = settings
        self._fill_monthly()
        self._refresh_stale()

    def run_simulation(self) -> bool:
        """Sweep the year with the settings (what *Run Simulation* does).

        Returns ``True`` when a table was produced: a refused run leaves the
        table on screen as it was.
        """
        return self._sweep(self.settings.runs_per_day)

    def _sweep(self, runs_per_day: int | None = None) -> bool:
        """Simulate one year per sample for every day of the year, at its hours.

        ``runs_per_day`` 1 ... 24 is how many starts a day to compute, spread
        evenly from 00:00: 1 is 00:00 alone, 2 is 00:00 and 12:00, 24 one every
        hour; ``None`` means "what the settings say". The years, the step and the
        linked mode come from the settings, so the tab, the dialog and the table
        speak of one run. One run already yields the downtime of each operation,
        the project's duration and the total downtime, so the sweep keeps all of
        them: after it, picking another day or hour is a lookup, not a
        simulation.

        Returns ``True`` when a table was produced. A refusal, or a sweep the user
        cancelled, keeps the table and the graph that were on screen.
        """
        if runs_per_day is None:
            runs_per_day = self.settings.runs_per_day
        if self.series is None:
            return self._refuse("No metocean data", "Load a metocean series first.")
        try:
            inputs = linked_inputs(
                self.series,
                self.sequence,
                step_minutes=self.settings.step_minutes,
            )
        except LinkedModelError as exc:
            return self._refuse("Downtime analysis", str(exc))
        try:
            starts = sweep_starts(runs_per_day)
        except ValueError as exc:
            return self._refuse("Downtime analysis", str(exc))

        if self._markov is None:
            try:
                self._markov = MarkovCore()
            except MarkovCoreError as exc:
                return self._refuse("Downtime analysis", str(exc), critical=True)

        try:
            model = inputs.prepare(self._markov)
        except (MarkovCoreError, ValueError) as exc:
            return self._refuse("Downtime analysis", str(exc), critical=True)

        years = self.settings.years
        linked = self.settings.linked
        results: dict[tuple[int, int, int], dict] = {}
        periods: list = []
        cancelled = False
        prepared_ms = 0
        progress = QProgressDialog(
            f"Simulating {len(starts)} start date(s) at "
            f"{hours_label(sweep_hours(runs_per_day))}...",
            "Cancel",
            0,
            len(starts),
            self,
        )
        progress.setWindowTitle("Downtime analysis")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(300)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        try:
            try:
                for done, (number, day, hour) in enumerate(starts):
                    first = start_step(number, day, hour, inputs.step_minutes)
                    results[(number, day, hour)] = self._markov.run(
                        model, years, first, seed=SEED, linked=linked
                    )
                    progress.setValue(done + 1)
                    QApplication.processEvents()
                    if progress.wasCanceled():
                        cancelled = True
                        break
                if not cancelled:
                    periods = [
                        model.influence(parent, op) if parent >= 0 else None
                        for op, parent in enumerate(inputs.predecessors)
                    ]
            finally:
                prepared_ms = model.elapsed_ms
                model.close()
                progress.close()
        except (MarkovCoreError, ValueError) as exc:
            return self._refuse("Downtime analysis", str(exc), critical=True)

        if cancelled:
            return False

        self._inputs = inputs
        self._results = results
        # The sweep that is now on screen is the one the settings describe, so a
        # second *Run Simulation* repeats it and the dialog shows it.
        self.settings.runs_per_day = int(runs_per_day)
        self._hours = sweep_hours(runs_per_day)
        self._sweep_years = years
        self._sweep_linked = linked
        self._sweep_ms = sum(int(result["elapsed_ms"]) for result in results.values())
        self._periods = periods
        self._prepared_ms = prepared_ms
        self._restored = None  # a fresh sweep replaces whatever a file carried
        # This run is the tab's own, made with exactly these settings, this record
        # and this plan: anything that moves from here on is what the strip names.
        self._snapshot = staleness.take(self.settings, self.series, self.sequence)
        self._refresh_stale()  # the strip goes: the table is the run it describes
        self._fill_hours()
        self._select_start()
        return True

    def _reset_run(self) -> None:
        """Forget the runs of the previous plan, with its table and its graph."""
        self._inputs = None
        self._result = None
        self._results = {}
        self._hours = []
        self._sweep_years = 0
        self._sweep_ms = 0
        self._start_step = 0
        self._table = None
        self._periods = []
        self._prepared_ms = 0
        self._snapshot = None  # nothing on screen: no run to be older than its inputs
        self._restored = None  # the runs a project file carried go with the plan
        self._close_chart()  # the graph of the old plan goes with the table
        self._syncing = True
        try:
            self.hour_combo.clear()
            self.date_edit.setDate(FIRST_DAY)
        finally:
            self._syncing = False
        self.date_edit.setEnabled(False)
        self.hour_combo.setEnabled(False)
        self._clear_tables()
        self.summary_label.setText(EMPTY_MESSAGE)
        self.log.setPlainText("")
        self._update_actions()
        self._refresh_stale()  # no table, so nothing to warn about

    def _refuse(self, title: str, message: str, critical: bool = False) -> bool:
        """Report a refused run and close the graph of the previous one.

        Always returns ``False``, so every refusal path ends the same way: no
        table was produced, and the picture of the old one goes with it - a graph
        left open would show the run the message just refused to repeat.
        """
        self._close_chart()
        box = QMessageBox.critical if critical else QMessageBox.warning
        box(self, title, message)
        return False

    # -- what the graph window writes through to ----------------------------

    def set_curve_index(self, index: int) -> None:
        """Show another curve of the run in memory (the table follows on its own)."""
        if 0 <= index < self.curve_combo.count():
            self.curve_combo.setCurrentIndex(index)

    def set_start(self, date, hour: int = 0) -> bool:
        """Select a computed start, e.g. ``QDate(2001, 3, 15)`` at ``hour`` 12.

        The graph's own controls write through here, so the tab and the window
        cannot show two different starts. Only a day and an hour the last sweep
        computed can be picked, and nothing is simulated again. Returns ``False``
        for a start that was not computed.
        """
        try:
            month, day = int(date.month()), int(date.day())
        except AttributeError:
            month, day = int(date[0]), int(date[1])
        hour = int(hour)
        target = QDate(YEAR, month, day)
        if not target.isValid() or hour not in self._hours:
            return False
        key = (month, day, hour)
        if key not in self._results:
            return False
        self._syncing = True
        try:
            self.date_edit.setDate(target)
            self.hour_combo.setCurrentIndex(self._hours.index(hour))
        finally:
            self._syncing = False
        self._select_start()
        return True

    def start_label(self) -> str:
        """The selected start in the tab's own words: ``"15 March 00:00"``."""
        key = self.start_key()
        if key is None:
            return "no start date"
        number, day, hour = key
        return f"{date_label(number, day)} {hour:02d}:00"

    def computed_hours(self) -> list[int]:
        """The hours the last sweep computed, for every day of the year."""
        return list(self._hours)

    def start_key(self) -> tuple[int, int, int] | None:
        """The selected ``(month, day, hour)``, or ``None`` when nothing is computed."""
        hour = self.current_hour()
        if hour is None:
            return None
        date = self.date_edit.date()
        return (int(date.month()), int(date.day()), hour)

    def current_hour(self) -> int | None:
        """The hour the combo shows, or ``None`` when the combo is empty."""
        index = self.hour_combo.currentIndex()
        if not 0 <= index < len(self._hours):
            return None
        return self._hours[index]

    def _fill_hours(self) -> None:
        """Offer exactly the hours the sweep computed for every day, and nothing else.

        The calendar goes back to 1 January, the sweep's first day, because that
        is the run whose table is about to be shown.
        """
        self._syncing = True
        try:
            self.hour_combo.clear()
            for hour in self._hours:
                self.hour_combo.addItem(f"{hour:02d}:00")
            self.hour_combo.setCurrentIndex(0 if self._hours else -1)
            self.date_edit.setDate(FIRST_DAY)
        finally:
            self._syncing = False
        self.date_edit.setEnabled(bool(self._results))
        self.hour_combo.setEnabled(bool(self._hours))

    def _on_start_changed(self, *_args) -> None:
        """Another computed day or hour was picked: re-read that run, no simulation."""
        if self._syncing:
            return
        self._select_start()

    def _select_start(self) -> None:
        """Show the run of the start the controls name: table, monthlies, summary, log."""
        if self._inputs is None:
            return
        key = self.start_key()
        result = self._results.get(key) if key is not None else None
        if result is None:
            return
        self._result = result
        self._start_step = start_step(*key, self._inputs.step_minutes)
        self._fill_table()
        self._fill_monthly()
        self._fill_summary()
        self.log.setPlainText(self._log_text())

    def _samples(self):
        """The downtime samples of the curve the tab is showing, or ``None``."""
        if self._result is None:
            return None
        return self._samples_of(self._result, self.curve_combo.currentIndex())

    @staticmethod
    def _samples_of(result: dict, index: int):
        """The samples of curve ``index`` in ``result``: total, project, or a task."""
        if index == 1:
            return result["project"]
        if index >= 2:
            return result["downtime"][:, index - 2]
        return result["total"]

    def _fill_table(self) -> None:
        """Fill the downtime table for the selected curve (no new simulation).

        A run read from a project file is shown from the rows the file carries; a
        run in memory is re-read from its samples - one ECDF over the year's
        samples, never one simulation per row.
        """
        if self._restored is not None:
            self._show_restored()
            return
        samples = self._samples()
        if samples is None or self._inputs is None:
            return
        try:
            table = downtime_table(self._markov, samples, self._inputs.step_hours)
        except (MarkovCoreError, ValueError) as exc:
            self._refuse("Downtime analysis", str(exc), critical=True)
            return
        self._show_table(table)

    def _show_table(self, table) -> None:
        """Put ``table`` in the widget, with the reported percentiles in bold."""
        self._table = table
        highlighted = self._percentile_rows(table)
        self.table.setRowCount(int(table.downtime.size))
        for row in range(int(table.downtime.size)):
            values = (
                f"{table.downtime[row]:.1f}",
                f"{table.probability[row] * 100:.2f}",
                f"{table.lower[row] * 100:.2f}",
                f"{table.upper[row] * 100:.2f}",
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if row in highlighted:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self._update_actions()

    def _show_restored(self) -> None:
        """Show the curve of the run read from a project file, from the file's rows."""
        tables = self._restored["tables"]
        index = self.curve_combo.currentIndex()
        if not 0 <= index < len(tables):
            self._table = None
            self.table.setRowCount(0)
            self.summary_label.setText(EMPTY_MESSAGE)
            self.log.setPlainText("")
            self._update_actions()
            return
        self._show_table(tables[index])
        self.summary_label.setText(self._restored_summary(index))
        self.log.setPlainText(self._restored_log())

    def _restored_summary(self, index: int) -> str:
        """The four-line summary under a table read from a project file."""
        state = self._restored
        numbers = state["numbers"]
        table = state["tables"][index]
        reported = state["reported"][index] or table.percentiles()
        years = numbers["years"]
        runs = numbers["runs"]
        censored = numbers["censored"]
        censored_text = (
            f", {censored} of {years} censored (the 10-year cap)" if censored else ""
        )
        p50, p80, p90 = (point.text() for point in reported)
        return "\n".join(
            [
                f"{numbers['n_ops']} operation(s) from {self.start_label()}, "
                f"{years} simulated year(s) of {numbers['step_minutes']} min "
                f"timesteps; every day of the year was computed at "
                f"{hours_label(self._hours)} ({runs} start date(s)).",
                f"Prepared in {numbers['prepared_ms']} ms; the {runs} run(s) took "
                f"{numbers['sweep_ms']} ms in all, {numbers['steps']:,} timesteps each.",
                f"{table.n} sample(s) with a finite answer{censored_text}; "
                f"DKW epsilon = {table.epsilon:.2%} at alpha = {table.alpha:g}.",
                f"P50 = {p50}, P80 = {p80}, P90 = {p90} (95 % band).",
            ]
        )

    def _restored_log(self) -> str:
        """What the file says about the run, and what it does not carry."""
        numbers = self._restored["numbers"]
        mode = (
            "linked (influence periods)"
            if numbers["linked"]
            else "independent baseline"
        )
        lines = [
            "Read from a project file: the table and its percentiles are the "
            "ones the run produced, kept as numbers, so they show without the "
            "core library and without simulating anything.",
            f"Sweep: every day of the year at {hours_label(self._hours)} "
            f"({numbers['runs']} start date(s)), {numbers['years']} simulated "
            f"year(s) each; prepared in {numbers['prepared_ms']} ms, simulated "
            f"in {numbers['sweep_ms']} ms. Seed: {SEED}.",
            f"Start: {self.start_label()}, timestep {numbers['step_minutes']} min",
            f"Mode: {mode}",
            "",
        ]
        if (self._restored or {}).get("monthly"):
            lines.append(
                "The monthly analysis comes back as the numbers the file kept - "
                "every scope at the percentile it was saved with - so its table "
                "and its three ramps show without the simulated years."
            )
        else:
            lines.append(
                "The monthly analysis needs the simulated years themselves, "
                "which this file does not carry."
            )
        if (self._restored or {}).get("daily"):
            lines.append(
                "The daily graph comes back the same way: the six percentiles "
                "(P25 - P90) of every point it was saved with are in the file, "
                "for the project and for every operation, on all three metrics. "
                "Another percentile of the monthly table still needs the years."
            )
        else:
            lines.append(
                "The daily graph needs the simulated years themselves, which "
                "this file does not carry."
            )
        lines.append(
            "Use Simulation > Run Simulation to compute the run again and get "
            "them all back."
        )
        return "\n".join(lines)

    def _update_actions(self) -> None:
        """Follow the table: grey the buttons out, refresh or close an open graph."""
        has_table = self._table is not None
        has_run = self._result is not None and self._inputs is not None
        # The monthly frame answers from a run or from a file's own numbers, and
        # the daily graph from a run or from a file's own curves: each control
        # follows what it can actually show, so a reopened project keeps its
        # export, its ramps and *Show graph* while another percentile waits.
        has_monthly = self.has_monthly
        has_daily = self.has_daily
        self.export_button.setEnabled(has_table)
        self.chart_button.setEnabled(has_table)
        self.monthly_export_button.setEnabled(has_monthly)
        self.daily_button.setEnabled(has_daily)
        # The scope and the percentile act on the monthly analysis of that run.
        self.op_combo.setEnabled(self.op_combo.count() > 0)
        self.percentile_combo.setEnabled(has_run)
        # Each colour scale follows its own table: no table, nothing to shade and
        # nothing to describe.
        self.heat_check.setEnabled(has_table)
        self.monthly_heat_check.setEnabled(has_monthly)
        self._paint_statistics_heat()
        self._paint_monthly_heat()
        # A run read from a file has one start - the one it was saved with - so
        # neither control can pick another until *Run Simulation* recomputes the
        # sweep.
        restored = self._restored is not None
        self.date_edit.setEnabled(bool(self._results) and not restored)
        self.hour_combo.setEnabled(bool(self._hours) and not restored)
        # A run that went away leaves a stale picture: the windows are closed rather
        # than drawn again, and a live one is redrawn in place.
        dialog = self._chart_dialog
        if dialog is not None and dialog.isVisible():
            if has_table:
                dialog.set_table(self._table)
            else:
                dialog.close()
        daily_dialog = self._daily_dialog
        if daily_dialog is not None and daily_dialog.isVisible():
            if has_daily:
                daily_dialog.refresh()
            else:
                daily_dialog.close()

    @staticmethod
    def _percentile_rows(table) -> set[int]:
        """The rows where the reported percentiles are reached."""
        rows = set()
        last = int(table.downtime.size) - 1
        for percentile in table.percentiles():
            index = int(np.searchsorted(table.downtime, percentile.downtime))
            rows.add(min(max(index, 0), last))
        return rows

    # -- the two colour scales ----------------------------------------------

    @property
    def heatmap_palette(self) -> HeatPalette:
        """Palette every ramp of the tab is drawn with."""
        return self._heat_palette

    def set_heatmap_palette(self, palette: HeatPalette) -> None:
        """Recolour both tables and all four legends - *Settings > Heatmap...*.

        The numbers, the peaks and the scroll position stay as they are: only the
        hue of every tinted background changes, so a palette can be tried without
        rebuilding either table.
        """
        chosen = palette or DEFAULT_PALETTE
        self._heat_palette = chosen
        self.heat_scale.set_heat_palette(chosen)
        for scale in self.monthly_heat_scales.values():
            scale.set_heat_palette(chosen)
        self._paint_statistics_heat()
        self._paint_monthly_heat()

    def _on_heat_toggled(self, *_args) -> None:
        """Show or hide the tint of the downtime table, and its legend."""
        self._paint_statistics_heat()

    def _on_monthly_heat_toggled(self, *_args) -> None:
        """Show or hide the tint of the monthly analysis and its three legends."""
        self._paint_monthly_heat()

    def _paint_statistics_heat(self) -> None:
        """Tint the percentage cells of the downtime table, or give them back.

        The ramp is scaled to the largest percentage the table prints, so the
        strongest cell of a short table is as deep as the strongest cell of a
        long one; a 0 % cell stays plain, which is what keeps "no samples" apart
        from "a small share". The cells are recoloured in place - the numbers and
        the scroll position are never touched.
        """
        table = self._table
        arrays = (
            ()
            if table is None
            else tuple(
                (column, np.asarray(values, dtype=float) * 100.0)
                for column, values in zip(
                    PERCENT_COLUMNS, (table.probability, table.lower, table.upper)
                )
            )
        )
        peak = percentage_maximum(*(values for _column, values in arrays))
        self.heat_scale.set_maximum(peak)
        self.heat_scale.setVisible(table is not None and self.heat_check.isChecked())
        if table is None:
            return
        shaded = self.heat_check.isChecked()
        for column, values in arrays:
            for row in range(min(self.table.rowCount(), int(values.size))):
                self._tint(
                    self.table,
                    row,
                    column,
                    float(values[row]),
                    peak if shaded else None,
                )

    def _paint_monthly_heat(self) -> None:
        """Tint every column of the monthly analysis against the ramp of its own.

        The three columns hold three different quantities - the downtime and the
        window waiting time in hours, the workability as a share of the year - so
        each is scaled to its own largest value instead of to one maximum over the
        table. A ramp shared by the three would let the column holding the larger
        number decide the shade of the others, and 30 hours would read paler than
        30 %. Each legend says which column it describes and in which unit. The
        cells are recoloured in place: the numbers, the export and the pickers are
        never touched, and a 0 point or a NaN point stays plain.
        """
        grid = self._monthly_grid
        shaded = self.monthly_heat_check.isChecked()
        for column in MONTHLY_HEAT_COLUMNS:
            values = (
                None
                if grid is None
                else np.asarray(grid[MONTHLY_HEADERS[column]], dtype=float)
            )
            peak = 0.0 if values is None else percentage_maximum(values)
            scale = self.monthly_heat_scales[column]
            scale.set_maximum(peak)
            # A column without numbers has no ramp to describe, and an unticked
            # scale has none to show either: bar and caption wait together.
            scale.setVisible(values is not None and shaded)
            self.monthly_heat_titles[column].setVisible(values is not None and shaded)
            if values is None:
                continue
            for row, value in enumerate(
                values.ravel()[: self.monthly_table.rowCount()]
            ):
                self._tint(
                    self.monthly_table,
                    row,
                    column,
                    float(value),
                    peak if shaded else None,
                )

    def _tint(self, table: QTableWidget, row: int, column: int, value, peak) -> None:
        """Tint one cell of ``table`` with the ramp; a ``None`` peak clears it.

        A cell that is not there, a NaN point (a day no year answered) and a peak
        of zero all leave the normal background, so an empty cell never looks
        like a colour.
        """
        item = table.item(row, column)
        if item is None:
            return
        colour = None if peak is None else heat_colour(value, peak, self._heat_palette)
        item.setBackground(QBrush(colour) if colour is not None else QBrush())

    def points_per_month(self) -> int:
        """The days of each month the monthly analysis reports, clamped to the form.

        The resolution is the settings dialog's (*points per month*, 1 ... 20) and
        never part of the run: the sweep computes every day of the year, so this
        only decides how many of them the table and the graph print. A settings
        object from an older project or a hand-edited file is clamped rather than
        refused, so the table always has a row count it can draw.
        """
        try:
            count = int(self.settings.points_per_month)
        except (AttributeError, TypeError, ValueError):
            return DEFAULT_POINTS_PER_MONTH
        return min(max(count, MIN_POINTS_PER_MONTH), MAX_POINTS_PER_MONTH)

    def monthly_level(self) -> float:
        """The percentile the monthly analysis reports: P50 until another is picked."""
        index = self.percentile_combo.currentIndex()
        levels = daily.DAILY_PERCENTILES
        return levels[index] if 0 <= index < len(levels) else MONTHLY_LEVEL

    def monthly_values(
        self, scope: int = 0, level: float = MONTHLY_LEVEL
    ) -> dict[str, np.ndarray] | None:
        """The three columns of the monthly analysis, keyed by their headers.

        ``scope`` 0 is the whole project and ``k`` operation ``k``; ``level`` is
        the percentile every point reports. Each column is a ``(12, points)`` grid
        in the order of :func:`~app.analysis.daily.month_points`: the model's own
        downtime from the runs of the sweep (:func:`~app.analysis.daily.sweep_grid`),
        and the hindcast's window waiting time and workability
        (:func:`~app.analysis.daily.record_grid`), each percentiled over the years
        of the point - a lookup on the run in memory, never a simulation.

        One place computes what the table prints and what the export writes, so
        the file cannot say something the screen does not. The core counts waiting
        time in timesteps, so both hindcast grids are given the length of a step:
        the headers say hours, and a 3-hourly record would otherwise report a third
        of the wait it measured. A project file's own numbers answer first
        (:meth:`_restored_monthly`), so a reopened project prints what it was saved
        with - nothing is recomputed, and no core library is needed. ``None`` when
        there is no run to read.
        """
        stored = self._restored_monthly(scope, level)
        if stored is not None:
            return stored
        if self._result is None or self._inputs is None:
            return None
        hour = self.current_hour()
        series = self._analysed_series()
        if hour is None or not self._results or series is None:
            return None
        scope = int(scope)
        project = not 0 < scope <= self._inputs.n_ops
        column = None if project else scope - 1
        points = self.points_per_month()

        def samples(result):
            """The chosen scope's one value per simulated year."""
            if column is None:
                return result["total"]
            return result["downtime"][:, column]

        workable = (
            np.all(self._inputs.workable.astype(bool), axis=0)
            if project
            else self._inputs.workable[scope - 1].astype(bool)
        )
        grids = {
            MONTHLY_HEADERS[1]: daily.sweep_grid(self._results, hour, samples),
        }
        for header, metric in (
            (MONTHLY_HEADERS[2], daily.WAITING_METRIC),
            (MONTHLY_HEADERS[3], daily.WORKABILITY_METRIC),
        ):
            grids[header] = daily.record_grid(
                workable,
                series.timestamps,
                metric,
                step_hours=self._inputs.step_hours,
            )
        return {
            header: daily.monthly_points(grid, level, points)
            for header, grid in grids.items()
        }

    def _restored_monthly(self, scope, level) -> dict[str, np.ndarray] | None:
        """The monthly numbers a project file carried - or ``None`` when they cannot answer.

        A file keeps one percentile, the one on screen when it was written, and
        every scope at it: so the scope picker keeps working after reopening,
        while the percentile picker beside it waits for *Run Simulation*. The
        stored grids belong to the table they were written for - twelve rows of
        the resolution the file recorded - so a resolution the settings have
        moved since is another table, not one to stretch them over.
        """
        block = (self._restored or {}).get("monthly")
        if not block or float(level) != block["level"]:
            return None
        scopes = block["scopes"]
        index = int(scope)
        if not 0 <= index < len(scopes):
            return None
        points = self.points_per_month()
        shape = (len(daily.month_points(points)), points)
        if any(grid.shape != shape for grid in scopes[index].values()):
            return None
        return dict(scopes[index])

    def _fill_monthly(self, *_args) -> None:
        """Fill the monthly analysis of the scope and percentile on screen."""
        values = self.monthly_values(self.op_combo.currentIndex(), self.monthly_level())
        if values is None:
            self._clear_monthly()
            # Nothing to export and nothing to shade: the frame greys its own two
            # controls with it, which is what a stored resolution the settings have
            # moved away from leaves behind.
            self._update_actions()
            return
        self._monthly_grid = values
        self._layout_monthly()
        row = 0
        for number, days in enumerate(
            daily.month_points(self.points_per_month()), start=1
        ):
            for offset, day in enumerate(days):
                self.monthly_table.setItem(
                    row, 0, QTableWidgetItem(date_label(number, day))
                )
                for column, header in enumerate(MONTHLY_HEADERS[1:], start=1):
                    item = QTableWidgetItem(
                        _number_text(values[header][number - 1, offset])
                    )
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.monthly_table.setItem(row, column, item)
                row += 1
        self.monthly_table.resizeColumnsToContents()
        self._paint_monthly_heat()
        self._update_actions()  # there are numbers now: its two controls may act

    def _clear_monthly(self) -> None:
        """Empty the monthly analysis, keeping its points and the headers.

        The rows stay - one per point of the current resolution - and only their
        numbers go: an empty table still says which points it would report, and
        the colour scale of the frame is left with nothing to shade.
        """
        self._monthly_grid = None
        self._layout_monthly()
        row = 0
        for number, days in enumerate(
            daily.month_points(self.points_per_month()), start=1
        ):
            for day in days:
                self.monthly_table.setItem(
                    row, 0, QTableWidgetItem(date_label(number, day))
                )
                for column in range(1, len(MONTHLY_HEADERS)):
                    self.monthly_table.setItem(row, column, QTableWidgetItem(""))
                row += 1
        # The frame holds half the tab, so the empty table fits its content as well:
        # four default-width columns would scroll where the numbers do not.
        self.monthly_table.resizeColumnsToContents()
        self._paint_monthly_heat()

    def _layout_monthly(self) -> None:
        """Give the monthly table one row per point of the current resolution."""
        self.monthly_table.setRowCount(
            len(daily.month_points(self.points_per_month()))
            * self.points_per_month()
        )

    def _clear_tables(self) -> None:
        """Empty both tables, keeping their headers."""
        self.table.setRowCount(0)
        self._clear_monthly()

    def _fill_summary(self) -> None:
        """The four-line summary under the table."""
        table = self._table
        if table is None or self._result is None or self._inputs is None:
            self.summary_label.setText(EMPTY_MESSAGE)
            return
        result = self._result
        years = self._sweep_years
        runs = len(self._results)
        censored = int(result["censored"])
        p50, p80, p90 = (percentile.text() for percentile in table.percentiles())
        censored_text = (
            f", {censored} of {years} censored (the 10-year cap)" if censored else ""
        )
        self.summary_label.setText(
            "\n".join(
                [
                    f"{self._inputs.n_ops} operation(s) from {self.start_label()}, "
                    f"{years} simulated year(s) of {self._inputs.step_minutes} min "
                    f"timesteps; every day of the year was computed at "
                    f"{hours_label(self._hours)} ({runs} start date(s)).",
                    f"Prepared in {self._prepared_ms} ms; the {runs} run(s) took "
                    f"{self._sweep_ms} ms in all, {int(result['steps']):,} timesteps "
                    "each.",
                    f"{table.n} sample(s) with a finite answer{censored_text}; "
                    f"DKW epsilon = {table.epsilon:.2%} at alpha = {table.alpha:g}.",
                    f"P50 = {p50}, P80 = {p80}, P90 = {p90} (95 % band).",
                ]
            )
        )

    def _log_text(self) -> str:
        """Everything the table does not say: the model it came from."""
        if self._inputs is None:
            return ""
        inputs = self._inputs
        step_hours = inputs.step_hours
        linked = self._sweep_linked
        runs = len(self._results)
        lines = [
            f"Core library: {self._markov.library_path}",
            f"Hindcast: {inputs.n_samples} samples of {inputs.step_minutes} min, "
            f"{inputs.n_ops} operation(s)",
            f"Sweep: every day of the year at {hours_label(self._hours)} "
            f"({runs} start date(s)), {self._sweep_years} simulated year(s) each; "
            f"prepared in {self._prepared_ms} ms, simulated in {self._sweep_ms} ms",
            f"Start: {self.start_label()}, timestep {self._start_step + 1} "
            "of the simulated year",
            "Mode: "
            + ("linked (influence periods)" if linked else "independent baseline")
            + (
                f"; {sum(inputs.coupled)} coupled pair(s) as one joint chain"
                if any(inputs.coupled)
                else ""
            ),
            "",
            "Operations:",
        ]
        for index, name in enumerate(inputs.names):
            parent = inputs.predecessors[index]
            mode = "continuous" if inputs.modes[index] else "uninterruptible"
            line = f'  {index + 1}. "{name}": {inputs.duration_hours[index]:g} h, {mode}'
            if parent < 0:
                line += ", starts with the project"
            else:
                line += f', follows "{inputs.names[parent]}"'
                if inputs.coupled[index]:
                    line += "; coupled: one joint chain over the pair's four states"
                periods = self._periods[index]
                if periods is not None and periods.size:
                    line += (
                        f"; {periods.size} influence period(s), "
                        f"{periods.min() * step_hours:.0f} - "
                        f"{periods.max() * step_hours:.0f} h "
                        f"(median {float(np.median(periods)) * step_hours:.0f} h)"
                    )
                else:
                    line += "; the record holds no influence period for the pair"
            lines.append(line)
        if inputs.notes:
            lines.append("")
            lines.extend(f"Note: {note}" for note in inputs.notes)
        return "\n".join(lines)

    # -- the daily graph ------------------------------------------------------

    def daily_scopes(self) -> list[str]:
        """What the daily graph can describe: the whole project, then each task.

        The entries are the scope combo's, in its order: index 0 is
        :data:`~app.analysis.daily.PROJECT_LABEL` and index ``k`` is task ``k``.
        Empty until a plan is set, which is also when the graph has nothing to say.

        A run in memory names the operations it prepared; a run read from a
        project file prepared nothing, so its scopes are the monthly picker's
        entries - the plan's own operations, which is what the file's curves were
        written under.
        """
        if self._inputs is not None:
            return [daily.PROJECT_LABEL] + list(self._inputs.names)
        if self._restored is not None:
            return [
                self.op_combo.itemText(index)
                for index in range(self.op_combo.count())
            ]
        return []

    def daily_curves(
        self, metric: str, scope: int = 0
    ) -> daily.DailyCurves | None:
        """The percentile curves of ``metric`` for a task, or the project at 0.

        Nothing is simulated: downtime comes from the runs the sweep already
        computed (:func:`~app.analysis.daily.sweep_grid`, at the hour on screen),
        and the record's two diagnostics from the hindcast's workable states
        (:func:`~app.analysis.daily.record_grid`). Changing the metric or the scope
        in the graph window is therefore a lookup, and the window can be redrawn on
        every change of the tab without cost.

        The curves are drawn on the same points the monthly analysis reports
        (:meth:`points_per_month`, 1 ... 20 days a month), so the graph and the
        table above it describe one and the same set of days.

        A project file's own curves answer first (:meth:`_restored_daily`), so a
        reopened project draws what it was saved with - every scope, all three
        metrics - and nothing is recomputed.

        ``None`` when there is nothing to draw - no run, or a metric the record
        cannot supply because no series is loaded.
        """
        if metric not in daily.METRICS:
            return None
        stored = self._restored_daily(scope, metric)
        if stored is not None:
            return stored
        if self._inputs is None or self._result is None:
            return None
        scope = int(scope)
        project = not 0 < scope <= self._inputs.n_ops
        label = daily.PROJECT_LABEL if project else self._inputs.names[scope - 1]
        if metric == daily.DOWNTIME_METRIC:
            hour = self.current_hour()
            if hour is None or not self._results:
                return None
            column = None if project else scope - 1

            def samples(result):
                """The chosen curve's one value per simulated year."""
                if column is None:
                    return result["total"]
                return result["downtime"][:, column]

            grid = daily.sweep_grid(self._results, hour, samples)
            source = (
                f"the {self._sweep_years} simulated year(s) of the "
                f"{hour:02d}:00 run of every day"
            )
        else:
            series = self._analysed_series()
            if series is None:
                return None
            workable = (
                np.all(self._inputs.workable.astype(bool), axis=0)
                if project
                else self._inputs.workable[scope - 1].astype(bool)
            )
            grid = daily.record_grid(
                workable,
                series.timestamps,
                metric,
                step_hours=self._inputs.step_hours,
            )
            source = f"the {grid.shape[1]} year(s) of the hindcast"
        return daily.daily_curves(
            metric,
            label,
            grid,
            source,
            points_per_month=self.points_per_month(),
        )

    def _restored_daily(self, scope, metric) -> daily.DailyCurves | None:
        """The daily curves a project file carried - or ``None`` when they cannot answer.

        A file keeps six percentiles of every point for the whole project and for
        each operation, on all three metrics, at the resolution on screen when it
        was written. Curves written for another resolution are another graph, not
        one to stretch them over - the same rule the monthly numbers follow, since
        both are drawn on the days of :func:`~app.analysis.daily.month_points`.

        ``None`` for a file that kept none, for a scope past the last one it kept,
        and for a metric it never carried: the graph then has nothing to draw and
        *Show graph* stays grey until a run.
        """
        block = (self._restored or {}).get("daily")
        if not block or not isinstance(metric, str):
            return None
        index = int(scope)
        if not 0 <= index < len(block):
            return None
        curves = block[index].get(metric)
        if curves is None or curves.points_per_month != self.points_per_month():
            return None
        return curves

    # -- exporting and plotting ---------------------------------------------

    def _curve_slug(self) -> str:
        """The curve on screen, as a file name: ``total``, ``project`` or a task."""
        index = self.curve_combo.currentIndex()
        if index == 1:
            return "project"
        if index >= 2:
            return _slug(self.curve_combo.currentText()) or "task"
        return "total"

    def set_export_dir(self, folder) -> None:
        """Export the next table into ``folder`` (the window's remembered one).

        Only the fallback changes: while the analysed series has a source file,
        the export still lands beside it (``None`` or ``""`` restores the home
        folder this tab starts with).
        """
        self._export_dir = Path(folder) if folder else Path.home()

    def _default_export_path(self) -> Path:
        """``downtime_<curve>.csv`` in the folder of the imported file.

        The dialog opens where the analysed CSV was read from, so the export lands
        beside its source. A series without a file (built in memory) falls back to
        the folder of the last export - the one remembered from the previous run
        until this session exports something itself.
        """
        source = getattr(self._analysed_series(), "source_path", None)
        folder = Path(source).parent if source is not None else self._export_dir
        return folder / f"downtime_{self._curve_slug()}.csv"

    def _export_table(self) -> Path | None:
        """Ask for a file name and write the table on screen there.

        The file holds what the table shows - one row per downtime value with its
        cumulative probability and the two bounds of the band, as percentages - so
        it can be opened as-is in a spreadsheet. Returns the file written, or
        ``None`` when the user cancelled or nothing has been run.
        """
        table = self._table
        if table is None:
            return None
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Export the downtime table",
            str(self._default_export_path()),
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return None  # cancelled
        target = Path(path)
        try:
            write_csv_frame(downtime_frame(table), target)
        except MetoceanFormatError as exc:
            self.statusMessage.emit("The table could not be exported.")
            QMessageBox.critical(self, "Cannot export the table", str(exc))
            return None
        self._export_dir = target.parent
        self.folderUsed.emit(target.parent)
        self.statusMessage.emit(
            f"Exported {table.downtime.size} row(s) to {target.name}."
        )
        return target

    def _show_chart(self) -> DowntimeChartDialog | None:
        """Open the graph window (one instance, kept in step with the table)."""
        if self._table is None:
            return None
        if self._chart_dialog is None:
            # Parented to the tab, so closing the window closes the graph with it.
            self._chart_dialog = DowntimeChartDialog(self, self)
        self._chart_dialog.set_table(self._table)
        self._chart_dialog.show()
        self._chart_dialog.raise_()
        self._chart_dialog.activateWindow()
        return self._chart_dialog

    def _monthly_slug(self) -> str:
        """The scope on screen, as a file name: ``project`` or an operation's name."""
        if self.op_combo.currentIndex() <= 0:
            return "project"
        return _slug(self.op_combo.currentText()) or "task"

    def _default_monthly_path(self) -> Path:
        """``monthly_<scope>.csv`` in the folder of the imported file."""
        source = getattr(self._analysed_series(), "source_path", None)
        folder = Path(source).parent if source is not None else self._export_dir
        return folder / f"monthly_{self._monthly_slug()}.csv"

    def _export_monthly(self) -> Path | None:
        """Ask for a file name and write the monthly analysis there.

        The file holds what the monthly table shows - one row per point of every
        month, with the downtime, the window waiting time and the workability of
        the scope and percentile on screen - so it can be opened as-is in a
        spreadsheet. Returns the file written, or ``None`` when the user cancelled
        or nothing has been run.
        """
        values = self.monthly_values(
            self.op_combo.currentIndex(), self.monthly_level()
        )
        if values is None:
            return None
        frame = monthly_frame(
            values[MONTHLY_HEADERS[1]],
            values[MONTHLY_HEADERS[2]],
            values[MONTHLY_HEADERS[3]],
            daily.month_points(self.points_per_month()),
        )
        path, _filter = QFileDialog.getSaveFileName(
            self,
            "Export the monthly analysis",
            str(self._default_monthly_path()),
            "CSV files (*.csv);;All files (*)",
        )
        if not path:
            return None  # cancelled
        target = Path(path)
        try:
            write_csv_frame(frame, target)
        except MetoceanFormatError as exc:
            self.statusMessage.emit("The monthly analysis could not be exported.")
            QMessageBox.critical(self, "Cannot export the table", str(exc))
            return None
        self._export_dir = target.parent
        self.folderUsed.emit(target.parent)
        self.statusMessage.emit(
            f"Exported the monthly analysis of {self.op_combo.currentText()} "
            f"at {daily.percentile_label(self.monthly_level())} to {target.name}."
        )
        return target

    def _show_daily_chart(self) -> DailyChartDialog | None:
        """Open the daily graph (one instance, kept in step with the run).

        A run in memory draws from its ``(day, year)`` grids, and a project file's
        own curves draw the same picture without them: both are what
        :attr:`has_daily` says.
        """
        if not self.has_daily:
            return None
        if self._daily_dialog is None:
            # Parented to the tab, so closing the window closes the graph with it.
            self._daily_dialog = DailyChartDialog(self, self)
        # Re-reads the tab itself when it is shown: showing it also redraws it.
        self._daily_dialog.show()
        self._daily_dialog.raise_()
        self._daily_dialog.activateWindow()
        return self._daily_dialog

    def _close_chart(self) -> None:
        """Close the graph windows, if any are open."""
        if self._chart_dialog is not None:
            self._chart_dialog.close()
        if self._daily_dialog is not None:
            self._daily_dialog.close()


def _stored_percentiles(block) -> list[Percentile]:
    """The percentiles a project file wrote, as :class:`~app.analysis.linked.Percentile`.

    A file written by :meth:`~app.analysis.linked.DowntimeTable.to_dict` carries
    the three reported points as they were reported. They are read back as-is -
    not recomputed from the table - because the summary line and the bold rows
    must say what the run said, and a file that was written by hand may report
    points its own rows cannot reach. A block without them reports none.
    """
    reported = []
    for entry in block.get("percentiles") or []:
        try:
            reported.append(
                Percentile(
                    level=float(entry["level"]),
                    downtime=float(entry["downtime"]),
                    low=float(entry["low"]),
                    high=float(entry["high"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            return []
    return reported


def _number_text(value) -> str:
    """``"12.34"``: a monthly number as the table prints it, ``""`` where it is empty.

    Two decimals is every digit the export writes, so the file and the screen
    cannot disagree, and a point no year answered is an empty cell rather than a
    ``nan`` in a table of hours.
    """
    number = float(value)
    return f"{number:.2f}" if np.isfinite(number) else ""


def _grid_to_json(grid) -> list[list[float | None]]:
    """A monthly grid as plain JSON rows: a point no year answered is ``null``.

    ``NaN`` is not a number of JSON - ``json.dumps`` would write a bare ``NaN``,
    which a strict reader refuses - and it is also how a point no simulated year
    answered is spelled here, so both are written as ``null`` and read back as
    ``NaN`` by :func:`_scopes_from_json`. Everything else is the float the table
    and the export were computed from, digit for digit.
    """
    values = np.asarray(grid, dtype=float)
    return [
        [float(cell) if np.isfinite(cell) else None for cell in row] for row in values
    ]


def _scopes_from_json(entry, points: int) -> dict[str, np.ndarray] | None:
    """One scope of a stored monthly analysis, or ``None`` if it is not what it says.

    The block holds one twelve-row grid per column of the table, each row
    ``points`` numbers long - the resolution the file recorded - and ``None``
    where no year answered a point. Anything else (a missing column, a short row,
    a string where a number belongs) makes the whole scope unusable rather than
    half-drawn: a table with a column missing would print nothing in its place.
    """
    if not isinstance(entry, dict):
        return None
    months = len(daily.month_points(points))
    grids = {}
    for header in MONTHLY_HEADERS[1:]:
        rows = entry.get(header)
        if not isinstance(rows, list) or len(rows) != months:
            return None
        values = np.full((months, points), np.nan)
        for row, cells in enumerate(rows):
            if not isinstance(cells, list) or len(cells) != points:
                return None
            for column, cell in enumerate(cells):
                if cell is None:
                    continue
                try:
                    values[row, column] = float(cell)
                except (TypeError, ValueError):
                    return None
        grids[header] = values
    return grids


def _restored_monthly_block(block, points: int) -> dict | None:
    """Read the ``monthly`` block of a project file; ``None`` when it cannot be used.

    The block is ``{"level", "scope", "scopes"}``: the percentile the frame
    reported (one of the six, since that is what the picker offers), the scope it
    showed, and one entry per entry of the scope picker, each the three columns of
    the table (:meth:`~app.views.downtime_view.DowntimeView._monthly_state`).

    A block that says anything else is dropped rather than half-read, and dropped
    *silently*: the run it sits in is the table above it, which is worth more than
    the frame beside it, so the tab falls back to the empty monthly analysis
    instead of refusing a whole project over a damaged column.
    """
    if not isinstance(block, dict):
        return None
    try:
        level = float(block["level"])
        scope = int(block.get("scope", 0))
    except (KeyError, TypeError, ValueError):
        return None
    if level not in daily.DAILY_PERCENTILES:
        return None
    entries = block.get("scopes")
    if not isinstance(entries, list) or not entries:
        return None
    scopes = []
    for entry in entries:
        grids = _scopes_from_json(entry, points)
        if grids is None:
            return None
        scopes.append(grids)
    return {
        "level": level,
        "scope": min(max(scope, 0), len(scopes) - 1),
        "scopes": scopes,
    }


def _restored_daily_block(block) -> list[dict] | None:
    """Read the ``daily`` block of a project file; ``None`` when it cannot be used.

    The block is one entry per entry of the scope picker, each a mapping of the
    three metrics to the curves
    :meth:`~app.analysis.daily.DailyCurves.to_dict` wrote for that scope: the six
    percentiles of every point of the resolution the file recorded.

    An entry that cannot be read keeps its place and is left empty, rather than
    dropped: the block is read by the scope picker's index, so a damaged task must
    cost that task's curves and not hand its neighbour's curves to its slot. A
    block without a single readable entry is no block at all. Either way the cost
    is the graph alone - the table above it, the monthly frame and the project
    itself are untouched - because a file's *Show graph* is worth less than what
    it is a view of.
    """
    if not isinstance(block, list):
        return None
    entries = []
    for entry in block:
        curves = {}
        if isinstance(entry, dict):
            for metric in daily.METRICS:
                try:
                    curves[metric] = daily.DailyCurves.from_dict(entry[metric])
                except (KeyError, TypeError, ValueError):
                    curves = {}
                    break
        entries.append(curves)
    return entries if any(entries) else None


def _slug(text: str) -> str:
    """``"Install turbine"`` -> ``"install_turbine"``: a task's name in a file name."""
    return "_".join(
        "".join(char if char.isalnum() else " " for char in text).lower().split()
    )

