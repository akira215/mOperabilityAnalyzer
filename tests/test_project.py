"""The one project file: the record, the plan and the last run (roadmap §5).

What the file promises, and what these tests pin down:

* the three artefacts come back as they went in - the record's samples and the
  provenance around them, the plan's tasks and links, the downtime table's rows
  and its reported percentiles - so reopening a file is not starting over;
* a block the session does not have is ``null`` and reads back as *nothing*,
  not as an error: a project may be saved before anything was run;
* a file this version cannot read is refused by name, with the file in the
  message, before anything is put on screen;
* the run is restored from the numbers the file carries, so it shows without the
  core library and without simulating a year again.

The last group drives the window itself: :meth:`MainWindow.project` gathers the
three tabs and :meth:`MainWindow.load_project` puts them back.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app.analysis.daily import (
    DAILY_PERCENTILES,
    METRICS,
    PROJECT_LABEL,
    points_of_year,
)
from app.analysis.linked import DowntimeTable, MONTHLY_HEADERS
from app.bridge.markov_core import MarkovCoreError, locate_library
from app.models.activity import Activity, HsTpTable, Link, LinkKind
from app.models.metocean import MetoceanSeries, ValidationIssue
from app.models.project import (
    FILE_SUFFIX,
    PROJECT_VERSION,
    Project,
    ProjectFormatError,
)
from app.models.sequence import TaskSequence
from app.views.main_window import MainWindow


# -- the three blocks ------------------------------------------------------


def _series() -> MetoceanSeries:
    """A short record with provenance: a deleted row and the source's spelling."""
    return MetoceanSeries(
        timestamps=pd.date_range("2020-01-01", periods=4, freq="h"),
        hs=np.array([1.0, 1.5, 2.0, 2.5]),
        tp=np.array([4.0, 5.0, 6.0, 7.0]),
        wind_speed=np.array([5.0, 6.0, 7.0, 8.0]),
        issues=[ValidationIssue(severity="warning", message="1 row deleted")],
        column_names={"hs": "WaveHeight", "tp": "PeakPeriod"},
    )


def _plan() -> TaskSequence:
    """Two tasks, one coupled link: the smallest plan that says something."""
    flags = np.full((2, 2), True)
    table = HsTpTable([0.0, 2.0], [5.0, 10.0], flags)
    first = Activity(
        "Lay cable", table, max_current=1.0, max_wind=12.0, duration_hours=8
    )
    second = Activity("Trench", table, max_current=1.0, max_wind=12.0, duration_hours=6)
    sequence = TaskSequence([first, second])
    sequence.link(first.uid, second.uid, LinkKind.COUPLED)
    return sequence


def _table() -> DowntimeTable:
    """A three-row ECDF with a tight band: small enough to count by hand."""
    return DowntimeTable(
        downtime=np.array([0.0, 5.0, 10.0]),
        probability=np.array([0.2, 0.5, 0.9]),
        lower=np.array([0.1, 0.4, 0.8]),
        upper=np.array([0.3, 0.6, 0.95]),
        n=3,
        alpha=0.05,
        step_hours=1.0,
        tight=True,
    )


def _monthly(points: int = 4, scopes: int = 3) -> dict:
    """A monthly block as :meth:`DowntimeView._monthly_state` writes one.

    One entry per entry of the scope picker - the project and the plan's two
    operations - each the three columns of that table as twelve rows of ``points``
    numbers, and one point no year answered, which JSON spells ``None``.
    """
    rows = [
        [float(month * points + column) for column in range(points)]
        for month in range(12)
    ]
    rows[0][1] = None
    return {
        "level": 50.0,
        "scope": 1,
        "scopes": [
            {header: [list(row) for row in rows] for header in MONTHLY_HEADERS[1:]}
            for _ in range(scopes)
        ],
    }


def _run(table: DowntimeTable) -> dict:
    """A downtime block as :meth:`DowntimeView.run_state` writes one."""
    return {
        "start": {"month": 1, "day": 2, "hour": 12},
        "years": 3,
        "step_minutes": 60,
        "linked": True,
        "seed": 12345,
        "curve": 1,
        "points_per_month": 4,
        "hours": [0, 12],
        "runs": 2,
        "n_ops": 2,
        "steps": 8760,
        "censored": 1,
        "prepared_ms": 5,
        "sweep_ms": 120,
        "curves": [table.to_dict(), table.to_dict()],
        "monthly": _monthly(),
        "daily": _daily(),
    }


def _daily(points: int = 4, scopes: int = 3) -> list:
    """A daily block as :meth:`DowntimeView._daily_state` writes one.

    One entry per entry of the scope picker - the project and the plan's two
    operations - each the three metrics' six curves over the ``12 * points`` days
    of the resolution the file recorded, so a reopened project can draw the whole
    graph. One point of every curve is a day no year answered, which JSON spells
    ``None``.
    """
    levels = [float(level) for level in DAILY_PERCENTILES]
    rows = [[level + day for level in levels] for day in range(12 * points)]
    rows[0][-1] = None
    return [
        {
            metric: {
                "metric": metric,
                "label": PROJECT_LABEL if index == 0 else f"task {index}",
                "levels": list(levels),
                "points_per_month": points,
                "source": f"the 3 simulated year(s) of {index} run(s)",
                "values": [list(row) for row in rows],
            }
            for metric in METRICS
        }
        for index in range(scopes)
    ]


# -- the document ----------------------------------------------------------


def test_a_project_round_trips_through_its_file(tmp_path):
    """Everything on screen comes back: the record, its provenance, the plan, the run."""
    path = tmp_path / f"case{FILE_SUFFIX}"
    plan = _plan()
    written = Project(
        series=_series(),
        sequence=plan,
        downtime=_run(_table()),
        data_notes=["1 gap filled"],
    ).save(path)
    assert written == path
    assert path.exists()

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == PROJECT_VERSION
    assert document["app"]["name"]
    assert document["saved"]

    project = Project.load(path)
    assert list(project.data_notes) == ["1 gap filled"]
    # The record: samples, the quantity it does not carry, and what came with it.
    series = project.series
    assert len(series) == 4
    assert series.hs.tolist() == [1.0, 1.5, 2.0, 2.5]
    assert series.tp.tolist() == [4.0, 5.0, 6.0, 7.0]
    assert series.wind_speed.tolist() == [5.0, 6.0, 7.0, 8.0]
    assert series.current_speed is None
    assert series.column_names == {"hs": "WaveHeight", "tp": "PeakPeriod"}
    assert [(issue.severity, issue.message) for issue in series.issues] == [
        ("warning", "1 row deleted")
    ]
    # The plan: names, order, and the relation between the two tasks.
    assert [task.name for task in project.sequence] == ["Lay cable", "Trench"]
    assert project.sequence.uids == plan.uids
    second = project.sequence[1].uid
    assert [task.name for task, _kind in project.sequence.predecessors(second)] == [
        "Lay cable"
    ]
    # The run: the block is the file's own, and the table rebuilds from its numbers.
    assert project.downtime["start"] == {"month": 1, "day": 2, "hour": 12}
    table = DowntimeTable.from_dict(project.downtime["curves"][0])
    assert table.downtime.tolist() == [0.0, 5.0, 10.0]
    assert table.n == 3
    assert table.tight is True
    assert [point.level for point in table.percentiles()] == [50.0, 80.0, 90.0]
    # The monthly analysis travels beside those rows as its own numbers: every
    # scope at the percentile on screen, and a point no year answered as a null -
    # the only spelling JSON has for it, since a bare NaN is not JSON at all.
    block = project.downtime["monthly"]
    assert block["level"] == 50.0
    assert block["scope"] == 1
    assert len(block["scopes"]) == 3
    january = block["scopes"][0][MONTHLY_HEADERS[1]]
    assert len(january) == 12
    assert january[0][1] is None
    assert january[0][2] == 2.0
    assert "NaN" not in path.read_text(encoding="utf-8")


def test_an_empty_session_is_a_file_of_nulls(tmp_path):
    """A project saved before anything was imported is still a project."""
    path = Project().save(tmp_path / f"empty{FILE_SUFFIX}")
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["metocean"] is None
    assert document["sequence"] is None
    assert document["downtime"] is None

    project = Project.load(path)
    assert project.series is None
    assert project.sequence is None
    assert project.downtime is None
    assert project.data_notes == []


def test_a_file_without_a_version_is_refused(tmp_path):
    path = tmp_path / "other.json"
    path.write_text(json.dumps({"metocean": None}), encoding="utf-8")
    with pytest.raises(ProjectFormatError, match="names no version"):
        Project.load(path)


@pytest.mark.parametrize("version", [PROJECT_VERSION + 1, PROJECT_VERSION - 1])
def test_a_version_this_one_does_not_read_is_refused_by_name(tmp_path, version):
    """Both directions are refused, and the message says which way the file is off."""
    path = tmp_path / f"v{version}{FILE_SUFFIX}"
    path.write_text(json.dumps({"version": version}), encoding="utf-8")
    expected = "newer" if version > PROJECT_VERSION else "older"
    with pytest.raises(ProjectFormatError, match=expected):
        Project.load(path)


def test_a_block_of_the_wrong_type_is_refused(tmp_path):
    path = tmp_path / f"blocks{FILE_SUFFIX}"
    path.write_text(
        json.dumps({"version": PROJECT_VERSION, "metocean": []}), encoding="utf-8"
    )
    with pytest.raises(ProjectFormatError, match="'metocean' block"):
        Project.load(path)

    path.write_text(
        json.dumps({"version": PROJECT_VERSION, "downtime": "run"}), encoding="utf-8"
    )
    with pytest.raises(ProjectFormatError, match="'downtime' block"):
        Project.load(path)


def test_a_record_without_a_frame_is_refused(tmp_path):
    path = tmp_path / f"frame{FILE_SUFFIX}"
    path.write_text(
        json.dumps({"version": PROJECT_VERSION, "metocean": {"column_map": {}}}),
        encoding="utf-8",
    )
    with pytest.raises(ProjectFormatError, match="holds no frame"):
        Project.load(path)


def test_a_plan_that_is_not_a_plan_is_refused(tmp_path):
    path = tmp_path / f"plan{FILE_SUFFIX}"
    path.write_text(
        json.dumps({"version": PROJECT_VERSION, "sequence": {"tasks": "none"}}),
        encoding="utf-8",
    )
    with pytest.raises(ProjectFormatError, match="task plan"):
        Project.load(path)


def test_a_file_that_is_not_a_project_says_so(tmp_path):
    text = tmp_path / f"notes{FILE_SUFFIX}"
    text.write_text("just some notes", encoding="utf-8")
    with pytest.raises(ProjectFormatError, match="not valid JSON"):
        Project.load(text)

    with pytest.raises(ProjectFormatError, match="Unable to read"):
        Project.load(tmp_path / f"gone{FILE_SUFFIX}")


# -- the window ------------------------------------------------------------


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _session(window: MainWindow, run: dict | None = None) -> bool:
    """Put a session on screen the way a user would: record, plan, then the run."""
    window.import_view.set_series(_series(), ["1 gap filled"])
    window.activity_view.set_sequence(_plan())
    window.downtime_view.set_inputs(
        window.import_view.series, window.activity_view.sequence
    )
    return window.downtime_view.set_run(run)


def test_the_window_writes_and_reads_the_whole_session(qapp, tmp_path):
    """Save, open in a fresh window: the record, the plan and the table come back."""
    window = MainWindow()
    assert _session(window, _run(_table())) is True
    assert window.downtime_view.has_run is True
    rows = window.downtime_view.table.rowCount()
    assert rows == 3

    path = tmp_path / f"session{FILE_SUFFIX}"
    assert window.write_project(path) is True
    assert window.project_path == path
    assert path.name in window.windowTitle()

    opened = MainWindow()
    assert opened.load_project(path) is True
    assert opened.project_path == path
    assert len(opened.import_view.series) == 4
    assert opened.import_view.series.hs.tolist() == [1.0, 1.5, 2.0, 2.5]
    assert opened.import_view.data_notes() == ["1 gap filled"]
    assert [task.name for task in opened.activity_view.sequence] == [
        "Lay cable",
        "Trench",
    ]
    # The analysis tabs are fed by the record as well, and the window starts on it.
    assert opened.hstp_view.series is opened.import_view.series
    assert opened.tabs.currentIndex() == 0
    # The run shows from the file's own numbers, and says so.
    view = opened.downtime_view
    assert view.has_run is True
    assert view.table.rowCount() == rows
    assert view.table.item(0, 0).text() == "0.0"
    assert "Read from a project file" in view.log.toPlainText()
    # The controls came back with it, so *Run* would recompute the same sweep.
    written = opened.project().downtime
    assert written["start"] == {"month": 1, "day": 2, "hour": 12}
    assert written["hours"] == [0, 12]
    assert written["curve"] == 1
    # The analysis's resolution travels with the run, and comes back with it.
    assert written["points_per_month"] == 4
    assert view.settings.points_per_month == 4
    assert len(written["curves"]) == 2
    # The monthly analysis comes back as the numbers the file kept - the scope on
    # screen, the percentile it was saved with, and the point no year answered
    # left blank - so the frame is not empty on reopening.
    assert view.has_monthly is True
    assert view.monthly_table.rowCount() == 12 * 4
    assert view.op_combo.currentIndex() == 1
    assert view.monthly_level() == 50.0
    assert view.monthly_table.item(0, 0).text() == "1 January"
    assert view.monthly_table.item(1, 1).text() == ""
    assert view.monthly_table.item(2, 1).text() == "2.00"
    # Its export follows the numbers, not a run, and the graph comes back as the
    # rows it kept, so *Show graph* is live without a simulation: only another
    # percentile of the frame waits for *Run Simulation*, which the log says.
    assert view.monthly_export_button.isEnabled() is True
    assert view.percentile_combo.isEnabled() is False
    assert view.has_daily is True
    assert view.daily_button.isEnabled() is True
    # The graph's own scope picker lists the plan's operations, as a live run's does.
    assert view.daily_scopes() == ["Full project", "Lay cable", "Trench"]
    curves = view.daily_curves(METRICS[0], 1)
    assert curves.label == "task 1"
    assert curves.points_per_month == 4
    assert curves.points == points_of_year(4)
    assert curves.source == "the 3 simulated year(s) of 1 run(s)"
    assert "every scope at the percentile it was saved with" in view.log.toPlainText()
    assert "The daily graph comes back the same way" in view.log.toPlainText()
    # Writing it again yields the blocks it was read from: nothing is lost back.
    assert written["monthly"] == _monthly()
    assert written["daily"] == _daily()
    window.close()
    opened.close()


def test_a_run_that_cannot_be_read_leaves_the_table_empty_and_says_why(qapp, tmp_path):
    """A damaged table is one block lost, not a project that cannot be opened."""
    document = Project(
        series=_series(), sequence=_plan(), downtime=_run(_table())
    ).to_dict()
    document["downtime"]["curves"][0]["probability"] = [0.2, 0.5]
    path = tmp_path / f"broken{FILE_SUFFIX}"
    path.write_text(json.dumps(document), encoding="utf-8")

    window = MainWindow()
    assert window.load_project(path) is True
    assert len(window.import_view.series) == 4
    view = window.downtime_view
    assert view.has_run is False
    assert view.table.rowCount() == 0
    assert "cannot be shown" in view.summary_label.text()
    window.close()


def test_a_run_written_before_the_monthly_analysis_still_shows_its_table(
    qapp, tmp_path
):
    """A file without the monthly block opens as it always did: table, no frame."""
    run = _run(_table())
    del run["monthly"]
    del run["daily"]  # a file written before the graph was kept either
    path = tmp_path / f"older{FILE_SUFFIX}"
    Project(series=_series(), sequence=_plan(), downtime=run).save(path)

    window = MainWindow()
    assert window.load_project(path) is True
    view = window.downtime_view
    assert view.has_run is True
    assert view.table.rowCount() == 3
    # The resolution still shapes the (empty) monthly analysis, as it did before.
    assert view.settings.points_per_month == 4
    assert view.monthly_table.rowCount() == 12 * 4
    assert view.has_monthly is False
    assert view.monthly_table.item(0, 1).text() == ""
    assert "does not carry" in view.log.toPlainText()
    # Nothing to draw either: the graph and the percentile picker wait for a run.
    assert view.has_daily is False
    assert view.daily_button.isEnabled() is False
    assert view._show_daily_chart() is None
    assert "The daily graph needs the simulated years" in view.log.toPlainText()
    # And saving it again writes the blocks the rest of the session now has space
    # for: an empty frame is still a frame, and a graph never computed is null.
    assert window.project().downtime["monthly"] is None
    assert window.project().downtime["daily"] is None
    window.close()


def test_monthly_numbers_that_cannot_be_read_cost_only_the_monthly_frame(
    qapp, tmp_path
):
    """A damaged monthly block loses the frame, never the table above it."""
    document = Project(
        series=_series(), sequence=_plan(), downtime=_run(_table())
    ).to_dict()
    # A row of the second scope holds one number where four belong.
    document["downtime"]["monthly"]["scopes"][1][MONTHLY_HEADERS[2]] = [[1.0]]
    path = tmp_path / f"half{FILE_SUFFIX}"
    path.write_text(json.dumps(document), encoding="utf-8")

    window = MainWindow()
    assert window.load_project(path) is True
    view = window.downtime_view
    # The run is untouched: its table and its percentiles are the file's own, and
    # the project is not refused over one column of the frame beside it.
    assert view.has_run is True
    assert view.table.rowCount() == 3
    assert "Read from a project file" in view.log.toPlainText()
    assert view.has_monthly is False
    assert view.monthly_values(0, view.monthly_level()) is None
    assert view.monthly_table.item(0, 1).text() == ""
    assert view.monthly_export_button.isEnabled() is False
    assert view.monthly_heat_check.isEnabled() is False
    assert "does not carry" in view.log.toPlainText()
    window.close()


def test_daily_curves_that_cannot_be_read_cost_only_the_graph(qapp, tmp_path):
    """A damaged scope of the graph loses that scope's curves, not the run."""
    document = Project(
        series=_series(), sequence=_plan(), downtime=_run(_table())
    ).to_dict()
    # The second scope of the downtime curves holds five numbers where six belong.
    document["downtime"]["daily"][1][METRICS[0]]["values"][3] = [1.0] * 5
    path = tmp_path / f"lines{FILE_SUFFIX}"
    path.write_text(json.dumps(document), encoding="utf-8")

    window = MainWindow()
    assert window.load_project(path) is True
    view = window.downtime_view
    # The table and the frame beside it are untouched, and the graph still opens
    # on the scopes the file could read.
    assert view.has_run is True
    assert view.table.rowCount() == 3
    assert view.has_monthly is True
    assert view.daily_button.isEnabled() is True
    assert view.daily_curves(METRICS[0], 0) is not None
    # The damaged operation has no graph at all - not its neighbour's, which is
    # what a block read by position must never hand over.
    assert view.daily_curves(METRICS[0], 1) is None
    assert view.daily_curves(METRICS[2], 1) is None
    assert view.daily_curves(METRICS[0], 2) is not None
    window.close()


def test_a_graph_that_cannot_be_read_at_all_greys_its_button(qapp, tmp_path):
    """A block of nothing but damage is no block: *Show graph* waits for a run."""
    document = Project(
        series=_series(), sequence=_plan(), downtime=_run(_table())
    ).to_dict()
    document["downtime"]["daily"] = "six curves"
    path = tmp_path / f"blur{FILE_SUFFIX}"
    path.write_text(json.dumps(document), encoding="utf-8")

    window = MainWindow()
    assert window.load_project(path) is True
    view = window.downtime_view
    assert view.has_run is True
    assert view.has_monthly is True
    assert view.has_daily is False
    assert view.daily_button.isEnabled() is False
    assert view._show_daily_chart() is None
    assert "The daily graph needs the simulated years" in view.log.toPlainText()
    # Saving it again writes no graph rather than half of one.
    assert window.project().downtime["daily"] is None
    window.close()


def test_stored_curves_answer_only_at_the_resolution_they_were_written_at(
    qapp, tmp_path
):
    """Another *points per month* is another graph: the stored curves step aside."""
    path = tmp_path / f"resolution{FILE_SUFFIX}"
    Project(series=_series(), sequence=_plan(), downtime=_run(_table())).save(path)

    window = MainWindow()
    assert window.load_project(path) is True
    view = window.downtime_view
    assert view.has_daily is True

    # The settings dialog moves the resolution, as a user would: the run stays on
    # screen, and both the frame and the graph - written at four points a month -
    # have nothing to draw from the file.
    view.settings.points_per_month = 3
    view._fill_monthly()
    assert view.has_run is True
    assert view.has_monthly is False
    assert view.has_daily is False
    assert view.daily_button.isEnabled() is False
    assert view.daily_curves(METRICS[0], 0) is None

    # Put it back and the same numbers answer again: nothing was thrown away.
    view.settings.points_per_month = 4
    view._fill_monthly()
    assert view.has_monthly is True
    assert view.has_daily is True
    assert view.daily_button.isEnabled() is True
    assert view.daily_curves(METRICS[0], 0).points == points_of_year(4)
    window.close()


def test_a_file_that_cannot_be_opened_changes_nothing(qapp, tmp_path, monkeypatch):
    """A refused file leaves the session on screen exactly as it was."""
    seen: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        staticmethod(lambda _parent, _title, message, *args: seen.append(message)),
    )
    window = MainWindow()
    assert _session(window, _run(_table())) is True

    path = tmp_path / f"future{FILE_SUFFIX}"
    path.write_text(json.dumps({"version": PROJECT_VERSION + 1}), encoding="utf-8")
    assert window.load_project(path) is False
    assert seen and "newer" in seen[0]
    assert window.project_path is None
    assert "Untitled" in window.windowTitle()
    assert len(window.import_view.series) == 4
    assert window.downtime_view.has_run is True
    window.close()


def test_a_new_project_empties_the_window_after_asking(qapp, monkeypatch):
    """*New project* throws the session away only once the user says so."""
    answers: list = []
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *args, **kwargs: answers.pop())
    )
    window = MainWindow()
    assert _session(window, _run(_table())) is True

    answers.append(QMessageBox.StandardButton.Cancel)
    assert window.new_project() is False
    assert len(window.import_view.series) == 4
    assert window.downtime_view.has_run is True

    answers.append(QMessageBox.StandardButton.Discard)
    assert window.new_project() is True
    assert window.import_view.series is None
    assert len(window.activity_view.sequence) == 0
    assert window.downtime_view.has_run is False
    assert window.downtime_view.table.rowCount() == 0
    assert "Untitled" in window.windowTitle()
    window.close()


def test_save_as_names_the_file_and_save_writes_it_again(qapp, tmp_path, monkeypatch):
    """A chosen name gets the project suffix; a second *Save* asks nothing."""
    chosen = tmp_path / "chosen"
    asked: list[str] = []

    def fake_dialog(*args):
        asked.append("asked")
        return (str(chosen), "")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_dialog))
    window = MainWindow()
    assert _session(window, _run(_table())) is True

    assert window.save_project_as() is True
    written = tmp_path / f"chosen{FILE_SUFFIX}"
    assert written.is_file()
    assert window.project_path == written

    # The project now has a file: *Save* writes it again, without a dialog.
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *args: pytest.fail("Save asked for a name")),
    )
    assert window.save_project() is True
    assert asked == ["asked"]
    assert json.loads(written.read_text(encoding="utf-8"))["version"] == PROJECT_VERSION
    window.close()


# -- a run that was actually computed --------------------------------------


def _core_available() -> bool:
    try:
        locate_library()
        return True
    except MarkovCoreError:
        return False


needs_core = pytest.mark.skipif(
    not _core_available(), reason="Markov core library not built"
)


def _year_series(periods: int = 8784) -> MetoceanSeries:
    """A year of hourly samples: a windy February and a rough April."""
    timestamps = pd.date_range("2020-01-01", periods=periods, freq="h")
    month = np.asarray(timestamps.month)
    return MetoceanSeries(
        timestamps=timestamps,
        hs=np.where(month == 4, 3.0, 0.5),
        tp=np.full(periods, 6.0),
        wind_speed=np.where(month == 2, 25.0, 5.0),
    )


def _sweep_plan() -> TaskSequence:
    """Two tasks, the second following the first and waiting in its own weather."""
    first = Activity(
        "Export cable",
        HsTpTable.all_workable(5.0),
        max_current=1.0,
        max_wind=20.0,
        duration_hours=745.0,
    )
    second = Activity(
        "Install turbine",
        HsTpTable([0.25, 0.75, 1.25], [5.0], [[True, True, False]]),
        max_current=1.0,
        max_wind=30.0,
        duration_hours=24.0,
        links=[Link(first.uid)],
    )
    return TaskSequence([first, second])


@needs_core
def test_a_computed_run_is_the_table_the_file_shows(qapp, tmp_path):
    """A real sweep, saved and reopened: the same rows, without simulating again."""
    window = MainWindow()
    window.import_view.set_series(_year_series())
    window.activity_view.set_sequence(_sweep_plan())
    view = window.downtime_view
    view.set_inputs(window.import_view.series, window.activity_view.sequence)
    view.settings.years = 2
    assert view._sweep(2) is True  # twice a day: 00:00 and 12:00, the whole year

    computed = [
        [view.table.item(row, column).text() for column in range(4)]
        for row in range(view.table.rowCount())
    ]
    run = view.run_state()
    assert run is not None
    assert computed and computed[0][0] == "0.0"

    path = tmp_path / f"computed{FILE_SUFFIX}"
    assert window.write_project(path) is True
    assert path.is_file()

    opened = MainWindow()
    assert opened.load_project(path) is True
    restored = opened.downtime_view
    # The rows are the numbers the sweep produced, not something recomputed here.
    assert [
        [restored.table.item(row, column).text() for column in range(4)]
        for row in range(restored.table.rowCount())
    ] == computed
    # The monthly analysis comes back the same way - every scope, at the percentile
    # it was written at - so the frame beside the table is not empty either.
    computed_monthly = [
        [view.monthly_table.item(row, column).text() for column in range(4)]
        for row in range(view.monthly_table.rowCount())
    ]
    assert computed_monthly and computed_monthly[0][1]
    assert [
        [restored.monthly_table.item(row, column).text() for column in range(4)]
        for row in range(restored.monthly_table.rowCount())
    ] == computed_monthly
    # And the daily graph comes back with them: *Show graph* is live on the
    # reopened project - no sweep behind it - and the curves it draws are the ones
    # the run computed, for every metric and every scope.
    assert restored.daily_button.isEnabled() is True
    for metric in METRICS:
        for scope in range(restored.op_combo.count()):
            kept = restored.daily_curves(metric, scope)
            computed_curves = view.daily_curves(metric, scope)
            assert kept.label == computed_curves.label
            assert kept.source == computed_curves.source
            np.testing.assert_allclose(
                kept.values, computed_curves.values, equal_nan=True
            )
    graph = restored._show_daily_chart()
    assert graph is not None and graph.isVisible() is True
    graph.close()
    # Writing it again yields the same block: the file loses nothing on the way back.
    assert opened.project().downtime == run
    # The controls came back, and stay frozen until *Run* recomputes the sweep.
    assert restored.date_edit.isEnabled() is False
    assert [restored.hour_combo.itemText(i) for i in range(restored.hour_combo.count())] == [
        "00:00",
        "12:00",
    ]
    assert restored.start_label() == "1 January 00:00"
    assert "P50" in restored.summary_label.text()
    # The run's controls come back in the settings too: *Run Simulation* reproduces it.
    assert restored.settings.years == 2
    assert restored.settings.runs_per_day == 2
    assert restored.settings.step_minutes == 60
    assert restored.settings.linked is True
    window.close()
    opened.close()


def test_a_filled_record_is_saved_with_its_note(qapp, tmp_path):
    """What the record went through is written beside it and shown on reopening."""
    csv = tmp_path / "gap.csv"
    pd.DataFrame(
        {
            "timestamp": pd.date_range("2020-01-01", periods=6, freq="h").delete([2, 3]),
            "Hs": [1.0, 1.2, 1.8, 2.0],
            "Tp": [5.0, 5.0, 5.0, 5.0],
            "Windspeed": [4.0, 4.0, 4.0, 4.0],
        }
    ).to_csv(csv, index=False)

    window = MainWindow()
    view = window.import_view
    view.path_edit.setText(str(csv))
    view._load()
    assert view.fill_button.isEnabled() is True
    view.fill_button.click()  # one press: the hole is bridged by a spline
    filled = len(view.series)
    assert filled == 6
    assert "gaps interpolated from the neighbouring samples" in view.data_notes()

    path = tmp_path / f"filled{FILE_SUFFIX}"
    assert window.write_project(path) is True

    opened = MainWindow()
    assert opened.load_project(path) is True
    record = opened.import_view
    assert len(record.series) == filled
    # The notes come back, and the switches start off: the frame already is filled.
    assert "gaps interpolated from the neighbouring samples" in record.data_notes()
    assert record._fill_gaps is False
    window.close()
    opened.close()

