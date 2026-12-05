"""The Activities tab: the table, the panel and the Gantt over one shared sequence.

Nothing here builds a plan twice: every test edits *the same*
:class:`~app.models.sequence.TaskSequence` the three views show, and then looks at what
the other two make of the change - that is the property the tab exists for.
"""
import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QPalette, QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog, QGroupBox, QPushButton

from app.models.activity import Activity, ExecutionMode, HsTpTable, LinkKind
from app.models.sequence import COPY_SUFFIX, TaskSequence
from app.views.activity_view import TOOL_BUTTON_SIZE, ActivityView
from app.views.sequence_model import (
    DURATION_COLUMN,
    END_COLUMN,
    GRID_COLUMN,
    HEADERS,
    MODE_COLUMN,
    NAME_COLUMN,
    PREDECESSORS_COLUMN,
    RESUME_COLUMN,
    START_COLUMN,
    SUSPEND_COLUMN,
    SequenceTableModel,
)
from app.views.task_detail import HsTpDialog, TaskDetailPanel
from app.views.timeline_view import (
    GanttPanel,
    HEADER_HEIGHT,
    MIN_VISIBLE_HOURS,
    NAME_WIDTH,
    TimelineRuler,
    TimelineWidget,
)



@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _table() -> HsTpTable:
    return HsTpTable([0.0, 1.0], [4.0, 8.0], np.ones((2, 2), dtype=bool))


def _task(name: str, duration: float = 6.0, **kwargs) -> Activity:
    return Activity(
        name, _table(), max_current=1.0, max_wind=12.0, duration_hours=duration, **kwargs
    )


@pytest.fixture
def sequence() -> TaskSequence:
    """Survey (8 h) -> Install (12 h, continuous) -> Commission (6 h, coupled)."""
    survey = _task("Survey", 8.0)
    install = _task(
        "Install", 12.0, mode=ExecutionMode.CONTINUOUS, suspend_hours=2.0, resume_hours=1.0
    )
    commission = _task("Commission", 6.0)
    seq = TaskSequence([survey, install, commission])
    seq.link(survey.uid, install.uid)
    seq.link(install.uid, commission.uid, LinkKind.COUPLED)
    return seq


def _dispose(*widgets) -> None:
    """Close and drop the widgets, so the suite exits without Qt complaining."""
    for widget in widgets:
        widget.close()
        widget.deleteLater()
    QApplication.instance().processEvents()


def _render(widget) -> QPixmap:
    widget.resize(
        max(360, widget.sizeHint().width()), max(120, widget.sizeHint().height())
    )
    pixmap = QPixmap(widget.size())
    pixmap.fill()
    widget.render(pixmap)
    return pixmap


# -- the table -------------------------------------------------------------


def test_the_table_prints_the_plan_and_the_relations(qapp, sequence):
    model = SequenceTableModel()
    model.set_sequence(sequence)

    assert model.rowCount() == 3
    assert model.columnCount() == len(HEADERS)
    assert model.headerData(NAME_COLUMN, Qt.Orientation.Horizontal) == "Task"
    assert model.data(model.index(0, NAME_COLUMN)) == "Survey"
    assert model.data(model.index(0, MODE_COLUMN)) == "Uninterruptible"
    assert model.data(model.index(0, START_COLUMN)) == "0.00"
    assert model.data(model.index(0, END_COLUMN)) == "8.00"
    # The coupled relation forbids the wait: row 3 starts where row 2 ends.
    assert model.data(model.index(2, START_COLUMN)) == model.data(model.index(1, END_COLUMN))
    assert model.data(model.index(1, PREDECESSORS_COLUMN)) == "Survey - Finish to Start"
    assert (
        model.data(model.index(2, PREDECESSORS_COLUMN))
        == "Install - Finish to Start (Coupled)"
    )
    # Stop costs are shown where they are charged, and as "-" where they are not.
    assert model.data(model.index(0, SUSPEND_COLUMN)) == "-"
    assert model.data(model.index(1, SUSPEND_COLUMN)) == "2"


def test_a_typed_cell_writes_through_to_the_shared_sequence(qapp, sequence):
    model = SequenceTableModel()
    model.set_sequence(sequence)
    changed, refused = [], []
    model.sequenceChanged.connect(lambda: changed.append(True))
    model.editRejected.connect(refused.append)

    assert model.setData(model.index(0, DURATION_COLUMN), "10") is True
    assert sequence[0].duration_hours == 10.0
    # ... and the plan of the following rows moved with it.
    assert model.data(model.index(0, END_COLUMN)) == "10.00"
    assert model.data(model.index(1, START_COLUMN)) == "10.00"
    assert changed == [True]
    assert refused == []


def test_a_refused_value_leaves_the_row_as_it_was(qapp, sequence):
    model = SequenceTableModel()
    model.set_sequence(sequence)
    refused = []
    model.editRejected.connect(refused.append)

    assert model.setData(model.index(0, DURATION_COLUMN), "0") is False
    assert sequence[0].duration_hours == 8.0
    assert model.data(model.index(0, DURATION_COLUMN)) == "8"
    assert refused and "duration_hours" in refused[0]


def test_the_stop_cost_columns_are_editable_only_on_a_continuous_task(qapp, sequence):
    model = SequenceTableModel()
    model.set_sequence(sequence)
    editable = Qt.ItemFlag.ItemIsEditable

    assert not model.flags(model.index(0, SUSPEND_COLUMN)) & editable
    assert model.flags(model.index(1, SUSPEND_COLUMN)) & editable

    # Switching the mode through the cell turns the two columns back on.
    assert model.setData(model.index(0, MODE_COLUMN), "Continuous") is True
    assert sequence[0].is_continuous
    assert model.flags(model.index(0, RESUME_COLUMN)) & editable


# -- the panel -------------------------------------------------------------


def test_the_panel_edits_the_task_it_shows(qapp, sequence):
    panel = TaskDetailPanel()
    panel.set_sequence(sequence)
    panel.set_task(sequence[1].uid)
    changed = []
    panel.changed.connect(lambda: changed.append(True))

    assert panel.name_edit.text() == "Install"
    assert ExecutionMode(panel.mode_combo.currentData()) is ExecutionMode.CONTINUOUS
    assert panel.suspend_spin.isEnabled() is True

    panel.duration_spin.setValue(14.0)
    assert sequence[1].duration_hours == 14.0
    assert changed
    _dispose(panel)


def test_an_uninterruptible_task_greys_its_stop_costs_but_keeps_them(qapp, sequence):
    panel = TaskDetailPanel()
    panel.set_sequence(sequence)
    panel.set_task(sequence[1].uid)
    assert panel.suspend_spin.value() == pytest.approx(2.0)

    panel.mode_combo.setCurrentIndex(
        panel.mode_combo.findData(ExecutionMode.UNINTERRUPTIBLE)
    )
    assert sequence[1].is_uninterruptible
    assert panel.suspend_spin.isEnabled() is False
    # The numbers are kept: switching back restores what the author typed.
    assert panel.suspend_spin.value() == pytest.approx(2.0)
    _dispose(panel)


def test_a_refused_name_is_put_back_and_explained(qapp, sequence):
    panel = TaskDetailPanel()
    panel.set_sequence(sequence)
    panel.set_task(sequence[0].uid)
    messages = []
    panel.message.connect(messages.append)

    panel.name_edit.setText("   ")
    panel._commit_name()  # what editingFinished calls when the field loses focus
    assert sequence[0].name == "Survey"
    assert panel.name_edit.text() == "Survey"
    assert messages == ["Activity name must not be empty."]
    _dispose(panel)


def test_the_panel_links_a_predecessor_and_unlinks_it_again(qapp, sequence):
    panel = TaskDetailPanel()
    panel.set_sequence(sequence)
    panel.set_task(sequence[2].uid)
    assert panel.link_list.count() == 1

    panel.predecessor_combo.setCurrentIndex(
        panel.predecessor_combo.findData(sequence[0].uid)
    )
    panel.link_button.click()
    assert panel.link_list.count() == 2
    assert {link.predecessor for link in sequence[2].links} == {
        sequence[0].uid,
        sequence[1].uid,
    }

    item = next(
        panel.link_list.item(row)
        for row in range(panel.link_list.count())
        if panel.link_list.item(row).data(Qt.ItemDataRole.UserRole) == sequence[0].uid
    )
    panel.link_list.setCurrentItem(item)
    assert panel.unlink_button.isEnabled() is True
    panel.unlink_button.click()
    assert [link.predecessor for link in sequence[2].links] == [sequence[1].uid]
    _dispose(panel)


def test_the_panel_refuses_a_relation_that_closes_a_cycle(qapp, sequence):
    panel = TaskDetailPanel()
    panel.set_sequence(sequence)
    panel.set_task(sequence[0].uid)
    messages = []
    panel.message.connect(messages.append)

    panel.predecessor_combo.setCurrentIndex(
        panel.predecessor_combo.findData(sequence[2].uid)
    )
    panel.link_button.click()
    assert sequence[0].links == []
    assert messages and "already follows" in messages[0]
    _dispose(panel)


# -- the Gantt -------------------------------------------------------------


def test_the_gantt_lays_the_bars_out_in_planned_order(qapp, sequence):
    widget = TimelineWidget()
    widget.set_sequence(sequence)
    widget.resize(900, widget.sizeHint().height())

    # 8 h survey, 12 h install, and the coupled commission starting where it ends:
    # the suspend and resume hours are not part of a weather-blind plan.
    assert widget.span == pytest.approx(26.0)
    rects = [widget.bar_rect(index) for index in range(len(sequence))]
    assert rects[0].left() < rects[1].left() < rects[2].left()
    assert widget.row_at(rects[2].center()) == 2
    assert widget.on_handle(2, widget.handle_pos(2)) is True

    widget.set_selected(sequence[1].uid)
    assert widget.selected_uid == sequence[1].uid
    _dispose(widget)


def test_the_gantt_paints_a_plan_and_an_empty_sequence(qapp, sequence):
    widget = TimelineWidget()
    assert not _render(widget).isNull()  # nothing to draw yet

    widget.set_sequence(sequence)
    pixmap = _render(widget)
    assert not pixmap.isNull()
    # The first bar is filled where the background next to it is not.
    image = pixmap.toImage()
    bar = widget.bar_rect(0)
    assert image.pixelColor(bar.center()) != image.pixelColor(
        bar.left() - 6, bar.center().y()
    )
    _dispose(widget)


def _redness(colour) -> int:
    """How far a colour leans to red - positive only for a red-dominant pixel."""
    return colour.red() - max(colour.green(), colour.blue())


def test_a_coupled_link_is_red_from_its_dot_to_its_lock(qapp, sequence):
    """The coupling is drawn as a finish-to-start link, in red and badged ``CO``."""
    widget = TimelineWidget()
    widget.set_sequence(sequence)
    image = _render(widget).toImage()

    # Install (row 1) is locked to Commission (row 2); the plain finish-to-start
    # link leaves Survey (row 0) in the neutral grey the other relations use.
    assert widget.coupled_sources() == {1}
    assert LinkKind.COUPLED.short == "CO"
    dot = widget.handle_pos(1)
    assert _redness(image.pixelColor(dot.x(), dot.y())) > 40
    plain = widget.handle_pos(0)
    assert _redness(image.pixelColor(plain.x(), plain.y())) < 0

    # The red link ends in the padlock at the start of the second bar ...
    commission, install = widget.bar_rect(2), widget.bar_rect(1)
    lock = image.pixelColor(commission.left() - 2, commission.center().y() + 2)
    assert _redness(lock) > 40

    # ... and carries its badge in the gap between the two rows, to the right of
    # the leg (the leg itself stays outside the window scanned here).
    left = install.right() + 4
    top = min(install.center().y(), commission.center().y()) + 4
    badge = [
        image.pixelColor(x, y)
        for x in range(left, left + 26)
        for y in range(top, top + 22)
    ]
    assert any(_redness(colour) > 40 for colour in badge)
    _dispose(widget)



# -- the zoomed axis -------------------------------------------------------


def _wheel(
    widget, notches: int, x: float, modifier=Qt.KeyboardModifier.NoModifier
) -> None:
    """Send what the window system sends for ``notches`` wheel detents over ``x``."""
    point = QPointF(x, widget.height() / 2)
    event = QWheelEvent(
        point,
        widget.mapToGlobal(point),
        QPoint(0, 0),
        QPoint(0, int(notches * 120)),
        Qt.MouseButton.NoButton,
        modifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


def _zoomed(sequence: TaskSequence, width: int = 900) -> TimelineWidget:
    """A Gantt of ``sequence`` at ``width``, zoomed as far in as the axis allows."""
    widget = TimelineWidget()
    widget.set_sequence(sequence)
    widget.resize(width, widget.sizeHint().height())
    for _ in range(40):  # far past the ceiling: the clamp is what stops it
        widget.zoom_in()
    return widget


def test_the_axis_stops_zooming_in_at_ten_hours(qapp, sequence):
    """The bound is ten hours across the chart, at every window width."""
    for width in (500, 900):
        widget = _zoomed(sequence, width)

        assert widget.visible_hours() == pytest.approx(MIN_VISIBLE_HOURS)
        assert widget.zoom == pytest.approx(widget.max_zoom())
        assert widget.can_zoom_in() is False  # ``+`` says so by being disabled
        assert widget.can_zoom_out() is True

        widget.fit_to_width()
        assert widget.visible_hours() == pytest.approx(widget.span)
        assert widget.can_zoom_out() is False  # fit is the floor
        _dispose(widget)


def test_a_plan_shorter_than_ten_hours_stops_at_its_own_length(qapp):
    """A five hour plan has no ten hour window in it: the zoom stops where it ends."""
    lift, bolt = _task("Lift", 2.0), _task("Bolt", 3.0)
    plan = TaskSequence([lift, bolt])
    plan.link(lift.uid, bolt.uid)
    widget = _zoomed(plan)

    assert widget.span == pytest.approx(5.0)
    assert widget.visible_hours() == pytest.approx(5.0)  # the plan, and no empty canvas
    assert widget.view_start == pytest.approx(0.0)
    assert widget.can_zoom_in() is False
    _dispose(widget)


def test_the_window_never_leaves_the_plan(qapp, sequence):
    """Panning is clamped to ``[0, span - visible]``; the marked hours agree."""
    widget = _zoomed(sequence)
    limit = widget.span - widget.visible_hours()

    assert widget.pan_to(0.0) is True
    assert widget.pan_to(-500.0) is False  # nothing lies before 0 h
    assert widget.view_start == pytest.approx(0.0)
    assert widget.pan_to(1e6) is True  # clamped at the end of the plan
    assert widget.view_start == pytest.approx(limit)
    assert widget.pan_to(1e6) is False  # and there it stays
    assert widget.pan_pixels(-1e6) is True
    assert widget.view_start == pytest.approx(0.0)

    # Bar geometry and the axis go through the same two functions, at any zoom.
    widget.pan_to(4.0)
    for hour in (4.0, 9.0, 13.5):
        assert widget.x_to_hour(widget.hour_to_x(hour)) == pytest.approx(hour)
    bar = widget.bar_rect(1)  # Install: 8 h to 20 h
    assert widget.x_to_hour(bar.center().x()) == pytest.approx(14.0, abs=0.1)
    assert widget.row_at(bar.center()) == 1
    assert widget.on_handle(1, widget.handle_pos(1)) is True
    _dispose(widget)


def test_the_wheel_zooms_on_the_cursor_and_the_plain_wheel_does_not(qapp, sequence):
    widget = TimelineWidget()
    widget.set_sequence(sequence)
    widget.resize(900, widget.sizeHint().height())
    widget.zoom_in()  # a notch of headroom to spend
    x = NAME_WIDTH + 300
    hour = widget.x_to_hour(x)

    _wheel(widget, 1, x, Qt.KeyboardModifier.ControlModifier)
    assert widget.zoom == pytest.approx(1.25 * 1.25)
    # The hour under the pointer stayed under the pointer - that is the anchor.
    assert widget.x_to_hour(x) == pytest.approx(hour)

    # A wheel nobody asked to zoom belongs to the tab's scrolling, not to the chart.
    before = (widget.zoom, widget.view_start)
    _wheel(widget, 1, x)
    assert (widget.zoom, widget.view_start) == before

    # Shift turns the same wheel into the pan the scroll bar does.
    _wheel(widget, 1, x, Qt.KeyboardModifier.ShiftModifier)
    assert widget.view_start < before[1]
    _dispose(widget)


def test_the_gantt_panel_pins_the_ruler_and_the_names(qapp, sequence):
    """Only the axis moves: the hours stay on top, the names stay on the left."""
    panel = GanttPanel()
    panel.timeline.set_sequence(sequence)
    panel.resize(900, 420)
    panel.show()
    qapp.processEvents()

    # The ruler is a widget *above* the scroll area, and the rows are inside it.
    assert panel.scroll.widget() is panel.timeline
    assert panel.ruler.timeline is panel.timeline
    assert panel.ruler.height() == HEADER_HEIGHT
    assert panel.ruler.geometry().bottom() < panel.scroll.geometry().top()

    # A fitted plan needs no bar, so a plan that fits keeps the plain look it had.
    assert panel.bar.isHidden() is True
    fitted = panel.timeline.grab().toImage()

    for _ in range(3):
        panel.timeline.zoom_in()
    qapp.processEvents()
    assert panel.bar.isHidden() is False
    assert panel.bar.maximum() > 0

    panel.bar.setValue(panel.bar.maximum())
    qapp.processEvents()
    panned = panel.timeline.grab().toImage()
    assert panel.timeline.view_start == pytest.approx(
        panel.timeline.span - panel.timeline.visible_hours()
    )
    # Every painted pixel left of the divider is where it was: the names do not scroll.
    columns = range(0, NAME_WIDTH, 13)
    rows = range(0, panel.timeline.height(), 7)
    assert [panned.pixelColor(x, y) for x in columns for y in rows] == [
        fitted.pixelColor(x, y) for x in columns for y in rows
    ]
    # The bars, meanwhile, did move: the first one has left the window altogether.
    assert panel.timeline.bar_rect(0).left() < NAME_WIDTH
    _dispose(panel)


def test_the_ruler_paints_the_hours_above_the_names(qapp, sequence):
    widget = TimelineWidget()
    widget.set_sequence(sequence)
    widget.resize(900, widget.sizeHint().height())
    ruler = TimelineRuler(widget)
    ruler.resize(900, HEADER_HEIGHT)
    canvas = QPixmap(ruler.size())
    canvas.fill()
    ruler.render(canvas)
    image = canvas.toImage()

    # Ticks and labels inside the axis' own room; its caption sits over the names.
    fill = ruler.palette().color(QPalette.ColorRole.AlternateBase)
    axis = [
        (x, y)
        for x in range(NAME_WIDTH + 1, ruler.width(), 5)
        for y in range(1, HEADER_HEIGHT - 2, 3)
        if image.pixelColor(x, y) != fill
    ]
    assert axis
    # The corner above the names is the axis' own caption.
    corner = [
        image.pixelColor(x, y)
        for x in range(NAME_WIDTH - 80, NAME_WIDTH - 2, 2)
        for y in range(9, HEADER_HEIGHT - 6, 2)
        if image.pixelColor(x, y) != fill
    ]
    assert corner
    # The hour marks begin exactly where the bars begin, and the axis ends in a rule.
    marks = widget._ticks()
    assert marks and widget.hour_to_x(marks[0]) == pytest.approx(NAME_WIDTH)
    assert image.pixelColor(4, HEADER_HEIGHT - 1) != fill
    _dispose(ruler, widget)


def test_the_tabs_zoom_group_disables_the_way_it_cannot_go(qapp, sequence):
    view = ActivityView()
    view.resize(1000, 760)
    view.gantt.timeline.resize(720, 300)  # the layout has not run: give the axis room
    view.set_sequence(sequence)
    qapp.processEvents()

    assert view.zoom_out_button.isEnabled() is False  # fit is the floor
    assert view.zoom_in_button.isEnabled() is True

    view.zoom_in_button.click()
    assert view.timeline.zoom > 1.0
    assert view.zoom_out_button.isEnabled() is True

    view.fit_button.click()
    assert view.timeline.zoom == pytest.approx(1.0)
    assert view.zoom_out_button.isEnabled() is False

    # Opening a plan is a fresh look: it comes back fitted, whatever the scale was.
    view.zoom_in_button.click()
    assert view.timeline.zoom > 1.0
    view.set_sequence(sequence)
    assert view.timeline.zoom == pytest.approx(1.0)
    # The three shortcuts are on the tab itself, so they work from the table too.
    assert [shortcut.key().toString() for shortcut in view._zoom_shortcuts] == [
        "Ctrl+=",
        "Ctrl++",
        "Ctrl+-",
        "Ctrl+0",
    ]
    assert all(shortcut.parent() is view for shortcut in view._zoom_shortcuts)
    _dispose(view)


def test_the_toolbar_spends_its_width_on_glyphs_not_on_words(qapp, sequence):
    """Six buttons carry a picture and no label; the words live in the tooltip.

    Spelled out, the five task buttons took the width of the Gantt below them, so each
    one shows a glyph and keeps its sentence one hover away. That leaves the accessible
    name - what a screen reader reads and what a test can ask for - as the only place
    the words are written down, which is why it is checked here as carefully as a label
    used to be.
    """
    view = ActivityView()
    view.set_sequence(sequence)
    tools = (
        view.add_button,
        view.duplicate_button,
        view.remove_button,
        view.up_button,
        view.down_button,
        view.fit_button,
    )
    for button in tools:
        assert button.text() == ""  # the glyph is the label
        assert button.icon().isNull() is False
        assert button.accessibleName()  # the word it stands for, for a screen reader
        assert button.toolTip()  # ... and the sentence, for a mouse
        # A fixed small square: six of them are a strip, not a row of boxes.
        assert button.minimumWidth() == button.maximumWidth() == TOOL_BUTTON_SIZE
        assert button.minimumHeight() == button.maximumHeight() == TOOL_BUTTON_SIZE

    # Two frames, in the order they read: the task buttons, then the zoom buttons.
    # (The detail panel has frames of its own; only the toolbar's two are asked for.)
    groups = {
        group.title(): group.findChildren(QPushButton)
        for group in view.findChildren(QGroupBox)
        if group.title() in ("Task edit", "Zoom")
    }
    assert list(groups) == ["Task edit", "Zoom"]
    assert groups["Task edit"] == [
        view.add_button,
        view.duplicate_button,
        view.remove_button,
        view.up_button,
        view.down_button,
    ]
    assert groups["Zoom"] == [view.zoom_out_button, view.zoom_in_button, view.fit_button]
    # The two steps keep their `-` / `+`, because one character still says it best.
    assert (view.zoom_out_button.text(), view.zoom_in_button.text()) == ("-", "+")
    _dispose(view)


def test_selecting_a_task_pans_its_bar_into_view(qapp, sequence):
    """A selection is never invisible - and a visible one moves nothing."""
    widget = _zoomed(sequence)  # a ten hour window
    widget.pan_to(0.0)  # 0 - 10 h: Survey; Commission (20 - 26 h) is off the window
    widget.set_selected(sequence[0].uid)  # on screen, so the picture holds still
    assert widget.view_start == pytest.approx(0.0)

    widget.set_selected(sequence[2].uid)
    bar = widget.bar_rect(2)
    assert bar.left() < widget.width() and bar.right() > NAME_WIDTH  # on screen now
    assert widget.view_start > 0.0  # and only the minimum pan brought it there
    _dispose(widget)


def test_an_edit_keeps_the_scale_and_only_re_clamps_the_window(qapp, sequence):
    """Editing a duration must not throw away the scale the user is reading at."""
    widget = _zoomed(sequence)
    scale = widget.pixels_per_hour()
    widget.pan_to(widget.span - widget.visible_hours())  # as far right as it goes
    origin = widget.view_start

    widget.set_sequence(sequence)  # the same plan: nothing moves at all
    assert widget.view_start == pytest.approx(origin)
    assert widget.pixels_per_hour() == pytest.approx(scale)

    sequence[0].duration_hours = 1.0  # a shorter plan leaves less to pan over
    widget.set_sequence(sequence)
    # An hour is still the same number of pixels across - only the window slid back,
    # because the plan now ends sooner. The zoom *multiple* falls, since it is measured
    # against a fit that just got wider; what the user reads off the axis did not move.
    assert widget.pixels_per_hour() == pytest.approx(scale)
    assert widget.visible_hours() == pytest.approx(MIN_VISIBLE_HOURS)
    assert widget.view_start == pytest.approx(widget.span - widget.visible_hours())
    _dispose(widget)


# -- the tab ---------------------------------------------------------------


def test_the_tab_shows_one_sequence_in_three_places(qapp, sequence):
    view = ActivityView()
    view.set_sequence(sequence)

    assert [task.name for task in view.activities] == ["Survey", "Install", "Commission"]
    assert view.table_model.rowCount() == 3
    assert view.timeline.span == pytest.approx(26.0)
    assert "3 task(s)" in view.state.text()

    # The table decides which task the panel and the Gantt show.
    view.table.selectRow(1)
    assert view.detail.task.uid == sequence[1].uid
    assert view.timeline.selected_uid == sequence[1].uid
    _dispose(view)


def test_a_cell_edit_reaches_the_panel_and_a_panel_edit_reaches_the_table(qapp, sequence):
    view = ActivityView()
    view.set_sequence(sequence)
    view.table.selectRow(0)

    model = view.table_model
    assert model.setData(model.index(0, NAME_COLUMN), "Survey (rev A)") is True
    assert view.detail.name_edit.text() == "Survey (rev A)"

    view.detail.duration_spin.setValue(9.0)
    assert view.sequence[0].duration_hours == 9.0
    assert model.data(model.index(0, DURATION_COLUMN)) == "9"
    assert model.data(model.index(1, START_COLUMN)) == "9.00"
    _dispose(view)


def test_dragging_a_bar_onto_another_row_reorders_the_sequence(qapp, sequence):
    view = ActivityView()
    view.set_sequence(sequence)
    survey = sequence[0]
    view._move_row(0, 2)

    assert [task.name for task in view.sequence] == ["Install", "Commission", "Survey"]
    assert view.table_model.row_of(survey.uid) == 2
    assert view._selected_uid() == survey.uid  # the moved task stays selected
    _dispose(view)


def test_move_up_and_down_keep_the_moved_task_selected(qapp, sequence):
    view = ActivityView()
    view.set_sequence(sequence)
    install = sequence[1]
    view.table.selectRow(1)

    view.up_button.click()
    assert [task.name for task in view.sequence] == ["Install", "Survey", "Commission"]
    assert view._selected_uid() == install.uid

    view.down_button.click()
    assert [task.name for task in view.sequence][:2] == ["Survey", "Install"]
    _dispose(view)


def test_removing_a_task_drops_the_relations_that_used_it(qapp, sequence):
    view = ActivityView()
    view.set_sequence(sequence)
    install = sequence[1]
    view.table.selectRow(0)
    view.remove_button.click()

    assert [task.name for task in view.sequence] == ["Install", "Commission"]
    assert view.sequence[0].links == []  # Survey is gone from Install's predecessors
    # The coupled relation Install -> Commission survives; it still names Install.
    assert [link.predecessor for link in view.sequence[1].links] == [install.uid]
    assert "Removed" in view.state.text()
    assert view.detail.task.uid == install.uid  # the panel followed the selection
    _dispose(view)


def test_duplicating_a_task_puts_the_copy_below_it_after_its_source(qapp, sequence):
    view = ActivityView()
    view.set_sequence(sequence)
    source = sequence[1]
    view.table.selectRow(1)
    view.duplicate_button.click()

    assert len(view.sequence) == 4
    copy = view.sequence[2]
    assert copy.name == "Install" + COPY_SUFFIX
    assert copy.suspend_hours == pytest.approx(2.0)  # the limits do come along
    # Relations are not copied, but the copy is authored after its source, so it
    # does not claim to run in parallel with the row above it.
    assert [link.predecessor for link in copy.links] == [source.uid]
    assert view._selected_uid() == copy.uid
    _dispose(view)


def test_a_plan_file_comes_back_as_the_same_sequence(qapp, sequence, tmp_path):
    view = ActivityView()
    view.set_sequence(sequence)
    path = tmp_path / "plan.json"
    view.sequence.save(path)

    reopened = ActivityView()
    reopened.set_sequence(TaskSequence.load(path))
    assert [task.name for task in reopened.sequence] == ["Survey", "Install", "Commission"]
    assert reopened.sequence[2].links[0].kind is LinkKind.COUPLED
    assert reopened.timeline.span == pytest.approx(26.0)
    _dispose(view, reopened)

# -- the Hs-Tp grid from its table cell (roadmap.md §7) --------------------


def _answer_grid(
    monkeypatch, decision=QDialog.DialogCode.Rejected, edit=None
) -> list[HsTpTable]:
    """Answer the grid dialog from the outside, and keep what it was opened with.

    A modal dialog cannot be clicked from a test, so ``HsTpDialog.exec`` is what the
    test drives: it records the grid the window came up with (the task's own, not the
    widget's defaults), applies ``edit`` - the clicks a user would make - and answers
    the way the *OK* / *Cancel* buttons would. The list of the grids it saw is what a
    test asserts on, so "the dialog opened with this task's grid" is checkable.
    """
    opened: list[HsTpTable] = []

    def fake_exec(self) -> int:
        opened.append(self.grid.to_table())
        if edit is not None:
            edit(self)
        return decision

    monkeypatch.setattr(HsTpDialog, "exec", fake_exec)
    return opened


def _untick_everything(dialog) -> None:
    """Close every sea state, the bluntest edit the grid allows."""
    grid = dialog.grid
    for row in range(grid.table.rowCount()):
        for column in range(grid.table.columnCount()):
            grid.table.item(row, column).setCheckState(Qt.CheckState.Unchecked)


def _close_the_second_hs_band(dialog) -> None:
    """Close the 0.5 - 1.5 m band and widen the axis to 0 - 6 m in one go."""
    grid = dialog.grid
    for column in range(grid.table.columnCount()):
        grid.table.item(1, column).setCheckState(Qt.CheckState.Unchecked)
    grid.hs_max.setValue(6.0)


def test_the_grid_cell_prints_the_panel_order(qapp, sequence):
    model = SequenceTableModel()
    model.set_sequence(sequence)

    # ``shape`` is (Tp, Hs); the grid, the panel and the cell all read Hs first.
    assert model.data(model.index(0, GRID_COLUMN)) == "2 Hs x 2 Tp"
    tooltip = model.data(model.index(0, GRID_COLUMN), Qt.ItemDataRole.ToolTipRole)
    assert "double click" in tooltip  # the cell is a way in, and says so




def test_activating_the_grid_cell_opens_the_tasks_own_grid(qapp, sequence, monkeypatch):
    view = ActivityView()
    view.set_sequence(sequence)
    install = sequence[1]
    opened = _answer_grid(monkeypatch, QDialog.DialogCode.Accepted, _untick_everything)
    view.table.selectRow(1)

    # Emitted through the widget, so the connection itself is under test too.
    view.table.activated.emit(view.table_model.index(1, GRID_COLUMN))

    assert opened == [install.hs_tp_table]  # the task's grid, not the widget's defaults
    edited = view.sequence[1]
    assert edited.uid == install.uid and edited.name == install.name
    assert not edited.hs_tp_table.workable.any()  # the edit reached the sequence
    # A tick changes answers, never bands.
    assert np.array_equal(
        edited.hs_tp_table.hs_thresholds, install.hs_tp_table.hs_thresholds
    )
    assert 'Updated the Hs-Tp grid of "Install"' in view.state.text()
    # Workability is not a planned duration, so the plan itself did not move.
    assert view.timeline.span == pytest.approx(26.0)


def test_a_widened_grid_repaints_the_cell_and_the_panel(qapp, sequence, monkeypatch):
    view = ActivityView()
    view.set_sequence(sequence)
    _answer_grid(monkeypatch, QDialog.DialogCode.Accepted, _close_the_second_hs_band)
    view.table.selectRow(1)

    view.table.activated.emit(view.table_model.index(1, GRID_COLUMN))

    assert view.table_model.data(view.table_model.index(1, GRID_COLUMN)) == "6 Hs x 2 Tp"
    assert view.detail.grid_label.text() == "6 Hs x 2 Tp bands"
    grid = view.sequence[1].hs_tp_table
    # The new bands took the answer of the band they grew out of, so the limit drawn
    # on the narrower grid survives the widening instead of resetting to "workable".
    assert grid.is_workable(0.5, 5.0) is True
    assert grid.is_workable(2.5, 5.0) is False
    _dispose(view)


def test_cancelling_the_grid_dialog_leaves_the_task_alone(qapp, sequence, monkeypatch):
    view = ActivityView()
    view.set_sequence(sequence)
    install = sequence[1]
    opened = _answer_grid(monkeypatch, QDialog.DialogCode.Rejected, _untick_everything)
    view.table.selectRow(1)

    view.table.activated.emit(view.table_model.index(1, GRID_COLUMN))

    assert len(opened) == 1  # the dialog did open
    assert view.sequence[1] is install  # and nothing was written back


def test_a_refused_grid_is_reported_and_the_task_kept(qapp, sequence, monkeypatch):
    view = ActivityView()
    view.set_sequence(sequence)
    install = sequence[1]
    _answer_grid(monkeypatch, QDialog.DialogCode.Accepted, _untick_everything)

    def refuse(self) -> HsTpTable:
        raise ValueError("The Hs-Tp grid is empty.")

    monkeypatch.setattr(HsTpDialog, "table", refuse)
    view.table.selectRow(1)

    view.table.activated.emit(view.table_model.index(1, GRID_COLUMN))

    assert view.sequence[1] is install  # a grid the model refuses changes nothing
    assert view.state.text() == "The Hs-Tp grid is empty."
    _dispose(view)


def test_only_the_grid_column_and_a_double_click_are_a_way_in(qapp, sequence, monkeypatch):
    view = ActivityView()
    view.set_sequence(sequence)
    install = sequence[1]
    opened = _answer_grid(monkeypatch, QDialog.DialogCode.Accepted, _untick_everything)
    view.table.selectRow(1)

    for column in (NAME_COLUMN, DURATION_COLUMN, PREDECESSORS_COLUMN):
        view.table.activated.emit(view.table_model.index(1, column))
    # A single click is not an activation: the cell prints its shape, it does not open.
    view.table.clicked.emit(view.table_model.index(1, GRID_COLUMN))

    assert opened == []
    assert view.sequence[1] is install
    _dispose(view)


def test_the_panels_edit_button_takes_the_same_path(qapp, sequence, monkeypatch):
    view = ActivityView()
    view.set_sequence(sequence)
    commission = sequence[2]
    installed = _answer_grid(monkeypatch, QDialog.DialogCode.Accepted, _untick_everything)
    view.table.selectRow(2)

    view.detail.grid_button.click()

    assert installed == [commission.hs_tp_table]
    edited = view.sequence[2]
    assert edited.uid == commission.uid
    assert not edited.hs_tp_table.workable.any()
    # The table cell follows the one commit path as well.
    assert view.table_model.data(view.table_model.index(2, GRID_COLUMN)) == "2 Hs x 2 Tp"
    _dispose(view)

    assert view.sequence[1].hs_tp_table.workable.all()
    _dispose(view)

    _dispose(view)
