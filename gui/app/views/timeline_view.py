"""The Gantt of the planned sequence: the tab's hand-shaped view of the chain.

The widget paints one row per task - the name column on the left, the bars on the
right - from the plan of :mod:`app.analysis.schedule`, so the drawing is always the
model: no position is remembered here, and a bar can only move because its duration,
its limits or its relation changed.

What it offers, and why each gesture is a gesture:

* **Click a bar** selects the task; the panel below then edits it.
* **Drag a bar up or down** moves the row. The reading order is the author's, and a
  drag is the shortest way to say "this one belongs above".
* **Drag from the small dot at the end of a bar onto another bar** links the two. The
  four relations are offered on release (:class:`~app.models.activity.LinkKind`), which
  keeps the gesture the same for all of them; the widget itself only reports the pair.
* **Double-click** is left alone: a Gantt is a picture, and the panel is the form.

The axis is **planned elapsed hours**, drawn from 0 to the end of the chain, and the
caption says so. No weather is in it: the bars are the work, laid end to end by the
relations, and a task that waits three weeks for a weather window is drawn as the same
bar as one that never waits. Tab 5 is where the waiting becomes a number, and mixing
the two in one axis would make both unreadable.

The axis is also the one thing the tab **zooms**. ``Ctrl`` + wheel, the ``-`` / ``+``
group on the toolbar or its shortcuts change the scale in notches of :data:`ZOOM_STEP`,
anchored on the hour under the cursor; ``Shift`` + wheel pans. *Fit* - the whole plan
across the chart - is where zooming out stops, because past it there is only empty
canvas and a bar too thin to click, and :data:`MIN_VISIBLE_HOURS` (ten hours across the
chart) is where zooming in stops, because a scale at which a day does not fit on the
screen cannot be read. When the window shows less than the whole plan,
:class:`GanttPanel` puts a horizontal scroll bar under the rows. The names are painted
at their own x whatever the first visible hour is, so the column that says *what* a bar
is never scrolls away, and the ruler is a widget of its own *above* the scrolling rows,
so the hours stay on screen when the rows are scrolled down.

Colour is a role, not a decoration. The bars take the same blue the heat maps use
(:data:`~app.views.heat.HEAT_COLOR`); an uninterruptible task is solid, a continuous
one is hatched, so the two modes differ by *pattern* as well as by shade - a printout
and a colour-blind reader both keep the distinction. Everything else (text, grid,
selection) comes from the palette, so a dark theme keeps the drawing legible.

A **coupled pair** is the one relation that is not drawn in the neutral grey of the
others: it forbids the wait between its two bars, so the dot the link leaves from, the
connector, the ``CO`` badge on it and the padlock that ends it are all red
(:data:`COUPLED_COLOR`). The colour names the relation, not a problem - the pair is
legal, it simply may not wait.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QFrame,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..analysis.schedule import PlannedTask, planned_schedule
from ..models.activity import Activity, LinkKind
from ..models.sequence import TaskSequence
from .heat import HEAT_COLOR

#: Height of the hour ruler above the rows (a widget of its own, so it stays put when
#: the rows are scrolled down).
HEADER_HEIGHT = 30

#: Height of one task row.
ROW_HEIGHT = 30

#: Height of the bar inside its row.
BAR_HEIGHT = 16

#: Width of the name column on the left.
NAME_WIDTH = 260

#: Room left to the right of the longest bar, so its end is never on the border.
PADDING = 24

#: Radius of the dot that starts a link, in pixels.
HANDLE_RADIUS = 3

#: Length of the horizontal stub a connector leaves a bar with.
LINK_STEP = 10

#: Narrowest a bar is drawn (a one-hour task on a week-long plan stays visible).
MIN_BAR_WIDTH = 3

#: The bar of the whole plan is never narrower than this many hours' worth of pixels:
#: a four-hour sequence would otherwise be stretched across the whole width.
MIN_VISIBLE_SPAN = 6.0

MIN_PIXELS_PER_HOUR = 0.02
MAX_PIXELS_PER_HOUR = 40.0

#: Fewest hours the chart may show at the closest zoom. Ten hours across the window is
#: the last scale at which a task and its neighbours are still readable, so this - and
#: not a multiple of the fitted scale - is where zooming in stops. A plan that is
#: shorter than ten hours stops at its own length instead: the window may never be wider
#: than the plan (there would be empty canvas to pan over), nor narrower.
MIN_VISIBLE_HOURS = 10.0

#: One notch of the wheel, or one press of ``-`` / ``+``.
ZOOM_STEP = 1.25

#: Units of one wheel notch - ``angleDelta`` counts 120 per detent.
WHEEL_NOTCH = 120.0

#: Accuracy below which two hour marks (or two zooms) count as the same instant.
EPSILON = 1e-9

#: Hour steps the ruler may label, coarsening until the labels stop colliding.
TICK_STEPS = (1, 2, 3, 4, 6, 8, 12, 24, 48, 72, 168, 336, 720, 1440, 2160, 4320, 8760)

#: Smallest distance between two ruler labels, in pixels.
MIN_TICK_GAP = 58

#: Fill of a task bar - the blue of the percentage tables, so the app speaks one colour.
BAR_COLOR = QColor(HEAT_COLOR)

#: Hue of a coupled pair: the red that pairs with :data:`~app.views.heat.HEAT_COLOR`
#: in the same tableau palette. A pair that may not wait has to be told apart from a
#: plain finish-to-start link before the badge is read, so the whole relation is red -
#: the dot it leaves from, its connector, its ``CO`` badge and the padlock that ends it.
COUPLED_COLOR = QColor("#d62728")

#: Kinds drawn as a plain grey connector; a coupled pair draws its own red link
#: (see ``_draw_coupled``).
CONNECTED_KINDS = (LinkKind.FINISH_TO_START, LinkKind.START_TO_START, LinkKind.FINISH_TO_FINISH)



class TimelineWidget(QWidget):
    """Painted Gantt of the planned sequence, with the three gestures of the tab."""

    #: A task was clicked (its uid; empty string when the click hit no bar).
    taskSelected = Signal(str)

    #: A bar was dragged from one row to another (source row, target row).
    rowMoved = Signal(int, int)

    #: A link gesture ended on another bar (source uid, target uid, global position).
    linkDropped = Signal(str, str, QPoint)

    #: The scale or the first visible hour changed (the ruler and the bar follow).
    viewChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._sequence = TaskSequence()
        self._plan: list[PlannedTask] = []
        self._problem = ""
        self._selected: str | None = None
        self._link_from: int | None = None
        self._drag_point: QPoint | None = None
        self._press_index: int | None = None
        self._press_point: QPoint | None = None
        # View state, and only view state: the scale in multiples of the fitted one and
        # the hour drawn at the left edge of the axis. Nothing here is ever saved with
        # the plan - the same plan looks the same tomorrow.
        self._zoom = 1.0
        self._view_start = 0.0
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(self._content_height())
        self.setToolTip(
            "Click a bar to edit the task, drag it up or down to reorder, and drag the "
            "dot at its end onto another bar to link the two. Ctrl + wheel zooms the "
            "axis, Shift + wheel pans it."
        )

    # -- content -----------------------------------------------------------

    @property
    def sequence(self) -> TaskSequence:
        """The sequence currently drawn."""
        return self._sequence

    @property
    def plan(self) -> list[PlannedTask]:
        """The planned rows currently drawn (empty when the plan cannot be made)."""
        return self._plan

    @property
    def selected_uid(self) -> str | None:
        """uid of the highlighted task, if any."""
        return self._selected

    @property
    def span(self) -> float:
        """Planned length of the chain in hours."""
        return max((item.end_hours for item in self._plan), default=0.0)

    def set_sequence(self, sequence: TaskSequence | None) -> None:
        """Draw ``sequence`` (a shared object: the tab edits it in place).

        The zoom and the window survive - an edit in the table or the panel must not
        throw away a scale the user is inspecting - and are only re-clamped to the new
        span, since a shorter plan has less to pan over. Opening a plan is the caller's
        decision to :meth:`fit_to_width`.
        """
        self._sequence = sequence if sequence is not None else TaskSequence()
        self._problem = ""
        try:
            self._plan = planned_schedule(self._sequence) if len(self._sequence) else []
        except ValueError as exc:
            self._plan = []
            self._problem = str(exc)
        if self._selected and self._selected not in self._sequence.uids:
            self._selected = None
        self.setMinimumHeight(self._content_height())
        self._clamp_view()
        self.updateGeometry()
        self._view_changed()

    def set_selected(self, uid: str | None) -> None:
        """Highlight ``uid`` (``None`` clears it) and keep its bar on screen."""
        uid = uid or None
        if uid != self._selected:
            self._selected = uid
            self.update()
            self.reveal(uid)

    def _content_height(self) -> int:
        rows = max(1, len(self._plan))
        return rows * ROW_HEIGHT + 8

    def sizeHint(self) -> QSize:
        return QSize(720, self._content_height())

    # -- scale and window --------------------------------------------------

    @property
    def zoom(self) -> float:
        """Scale of the axis in multiples of the fitted one (``1.0``: the whole plan)."""
        return self._zoom

    @property
    def view_start(self) -> float:
        """Hour drawn at the left edge of the axis - the first visible hour."""
        return self._view_start

    def bar_area_width(self) -> int:
        """Pixels between the name column and the right edge: the axis' own room."""
        return max(1, self.width() - NAME_WIDTH - PADDING)

    def bar_area(self) -> QRect:
        """The rectangle the axis may paint in - the name column excluded."""
        return QRect(NAME_WIDTH, 0, max(0, self.width() - NAME_WIDTH), self.height())

    def fit_pixels_per_hour(self) -> float:
        """Scale at which the whole plan is drawn across the bar area.

        Capped at :data:`MAX_PIXELS_PER_HOUR` so that a two-hour plan is not stretched
        into a wall of pixels. The cap is on *fit only*: zooming in may go past it,
        because what bounds the zoom is a window of :data:`MIN_VISIBLE_HOURS` hours.
        """
        span = max(self.span, MIN_VISIBLE_SPAN)
        room = self.bar_area_width()
        return max(MIN_PIXELS_PER_HOUR, min(MAX_PIXELS_PER_HOUR, room / span))

    def min_window_hours(self) -> float:
        """Narrowest window the axis allows: ten hours, or the whole plan if shorter."""
        if self.span <= 0:
            return MIN_VISIBLE_HOURS
        return min(MIN_VISIBLE_HOURS, self.span)

    def max_pixels_per_hour(self) -> float:
        """Closest scale the axis allows - the one that shows :meth:`min_window_hours`.

        ``max`` against the fitted scale, so a plan that already fills the window at fit
        (everything shorter than ten hours) has no zoom in it: ``max_zoom()`` is ``1.0``
        and ``+`` is disabled, which says "this is all there is" without a tooltip.
        """
        if not self._plan:
            return self.fit_pixels_per_hour()
        closest = self.bar_area_width() / self.min_window_hours()
        return max(self.fit_pixels_per_hour(), closest)

    def max_zoom(self) -> float:
        """Closest zoom the axis allows, in fitted multiples (never below ``1.0``)."""
        return max(1.0, self.max_pixels_per_hour() / self.fit_pixels_per_hour())

    def pixels_per_hour(self) -> float:
        """Scale of the axis: the fitted one times the zoom, within the hard limits."""
        zoomed = self.fit_pixels_per_hour() * self._zoom
        return max(MIN_PIXELS_PER_HOUR, min(self.max_pixels_per_hour(), zoomed))

    def visible_hours(self) -> float:
        """Hours the bar area shows at the current scale."""
        return self.bar_area_width() / self.pixels_per_hour()

    def hour_to_x(self, hours: float) -> float:
        """Canvas x of an hour mark (``view_start`` is the left edge of the bars)."""
        return NAME_WIDTH + (float(hours) - self._view_start) * self.pixels_per_hour()

    def x_to_hour(self, x: float) -> float:
        """Hour mark under a canvas x."""
        return self._view_start + (float(x) - NAME_WIDTH) / self.pixels_per_hour()

    # -- zooming and panning -----------------------------------------------

    def zoom_in(self) -> bool:
        """One notch closer, anchored on the selected bar or the middle of the axis."""
        return self.zoom_by(ZOOM_STEP)

    def zoom_out(self) -> bool:
        """One notch further out; at fit this does nothing, since fit is the floor."""
        return self.zoom_by(1.0 / ZOOM_STEP)

    def can_zoom_in(self) -> bool:
        """Whether a notch closer would still change the scale."""
        return self.max_zoom() - self._zoom > EPSILON

    def can_zoom_out(self) -> bool:
        """Whether a notch further out would still change the scale."""
        return self._zoom > 1.0 + EPSILON

    def zoom_by(self, factor: float, anchor_x: float | None = None) -> bool:
        """Scale by ``factor``, keeping the hour under ``anchor_x`` where it is.

        The anchor is what makes a wheel zoom feel like a magnifier: the hour under the
        cursor stays under the cursor, so the task being looked at does not slide away.
        """
        anchor = self.anchor_x() if anchor_x is None else float(anchor_x)
        anchor = max(float(NAME_WIDTH), anchor)
        hour = self.x_to_hour(anchor)
        target = min(max(self._zoom * float(factor), 1.0), self.max_zoom())
        if abs(target - self._zoom) <= EPSILON:
            return False
        self._zoom = target
        self._view_start = hour - (anchor - NAME_WIDTH) / self.pixels_per_hour()
        self._clamp_view()
        self._view_changed()
        return True

    def fit_to_width(self) -> None:
        """Show the whole plan: the smallest window there is, 0 h at the left edge."""
        self._zoom = 1.0
        self._view_start = 0.0
        self._view_changed()

    def pan_to(self, start_hours: float) -> bool:
        """Put ``start_hours`` at the left edge of the axis, inside the plan."""
        origin = self._view_start
        self._view_start = float(start_hours)
        self._clamp_view()
        if abs(self._view_start - origin) <= EPSILON:
            return False
        self._view_changed()
        return True

    def pan_pixels(self, dx: float) -> bool:
        """Move the window ``dx`` pixels to the right (negative = towards 0 h)."""
        return self.pan_to(self._view_start + dx / self.pixels_per_hour())

    def anchor_x(self) -> float:
        """Canvas x the toolbar and the keyboard hold still while zooming.

        The selected bar while it is on screen - the task being inspected - and the
        middle of the axis otherwise, so ``+`` grows the picture around what the user is
        looking at instead of around a corner.
        """
        row = self.index_of(self._selected) if self._selected else None
        if row is not None:
            bar = self.bar_rect(row)
            if bar.right() > NAME_WIDTH and bar.left() < self.width():
                return float(min(max(NAME_WIDTH, bar.center().x()), self.width() - 1))
        return NAME_WIDTH + self.bar_area_width() / 2.0

    def reveal(self, uid: str | None) -> bool:
        """Pan the minimum needed to bring the bar of ``uid`` into view.

        A selection is never invisible: the table can select a task whose bar the window
        has left behind, and the answer is the shortest pan that shows it. Nothing else
        moves the window on its own - a chart that jumps while the user is reading it is
        worse than one they have to pan.
        """
        row = self.index_of(uid) if uid else None
        if row is None:
            return False
        bar = self.bar_rect(row)
        left_edge = float(NAME_WIDTH)
        right_edge = float(self.width() - PADDING)
        if bar.left() < left_edge:
            return self.pan_pixels(bar.left() - left_edge)
        if bar.right() > right_edge:
            return self.pan_pixels(bar.right() - right_edge)
        return False

    def _clamp_view(self) -> None:
        """Keep the window inside the plan - no canvas before 0 h or past the end."""
        self._zoom = min(max(self._zoom, 1.0), self.max_zoom())
        limit = max(0.0, self.span - self.visible_hours())
        self._view_start = min(max(0.0, self._view_start), limit)

    def _view_changed(self) -> None:
        """Repaint what the new scale moves; the ruler and the bar are told as well."""
        self.update()
        self.viewChanged.emit()

    # -- rows --------------------------------------------------------------

    def row_rect(self, index: int) -> QRect:
        """The whole band of one row (name column included)."""
        return QRect(0, index * ROW_HEIGHT, self.width(), ROW_HEIGHT)

    def bar_rect(self, index: int) -> QRect:
        """The bar of one row, in widget coordinates (``QRect()`` off the plan)."""
        if not 0 <= index < len(self._plan):
            return QRect()
        item = self._plan[index]
        left = self.hour_to_x(item.start_hours)
        width = max(MIN_BAR_WIDTH, item.duration_hours * self.pixels_per_hour())
        top = index * ROW_HEIGHT + (ROW_HEIGHT - BAR_HEIGHT) // 2
        return QRect(int(round(left)), top, int(round(width)), BAR_HEIGHT)

    def handle_pos(self, index: int) -> QPoint:
        """Centre of the link dot at the end of a bar."""
        bar = self.bar_rect(index)
        if bar.isNull():
            return QPoint()
        return QPoint(bar.right() + 2, bar.center().y())

    def row_at(self, point) -> int | None:
        """Row under a point (``None`` above the first row or below the last)."""
        if point is None or point.y() < 0:
            return None
        index = int(point.y() // ROW_HEIGHT)
        return index if 0 <= index < len(self._plan) else None

    def index_of(self, uid: str) -> int | None:
        """Row of a task in the plan, if the plan holds it."""
        for index, item in enumerate(self._plan):
            if item.uid == uid:
                return index
        return None

    def coupled_sources(self) -> set[int]:
        """Rows whose task is the *first* half of a coupled pair.

        The coupling is stored on the second operation's link, but it is the first
        operation's end dot that carries it on the drawing, so the rows are asked for
        by predecessor. Nothing is cached: the sequence is edited in place, and a
        colour that survived an edit would point at the wrong bar.
        """
        rows: set[int] = set()
        for predecessor_uid, _successor_uid in self._sequence.coupled_pairs():
            row = self.index_of(predecessor_uid)
            if row is not None:
                rows.add(row)
        return rows

    # -- painting ----------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        muted = palette.color(QPalette.ColorRole.PlaceholderText)
        shade = palette.color(QPalette.ColorRole.AlternateBase)
        grid = palette.color(QPalette.ColorRole.Mid)
        accent = palette.color(QPalette.ColorRole.Highlight)

        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Base))
        font = QFont(painter.font())
        font.setPointSizeF(8.5)
        painter.setFont(font)

        # The rows start at the top of the widget: the hour axis lives in a widget of
        # its own *above* this one (see ``GanttPanel``), so scrolling the rows can never
        # carry the hours off the screen.
        self._draw_rows(painter, palette, text, muted, shade, grid, accent)
        if not self._plan:
            self._draw_empty(painter, muted)
            return
        self._draw_links(painter, palette)
        self._draw_drag(painter, accent)

    def _ticks(self) -> list[float]:
        """Hour marks to label and to rule, inside the window (``0``: before the first)."""
        step = self.tick_hours()
        last = self._view_start + self.visible_hours()
        tick = math.floor(self._view_start / step) * step
        marks: list[float] = []
        while tick <= last + step:
            marks.append(tick)
            tick += step
        return marks

    def paint_ruler(self, painter) -> None:
        """Paint the hour axis into ``painter`` - the pinned header above the rows.

        The ruler is a widget of its own (:class:`TimelineRuler`) but the axis is drawn
        from here, on purpose: the ruler and the bars then read the same ``hour_to_x``
        and the same scale, so they cannot drift apart, whatever width the ruler is
        given. Its caption says *planned* hours - the axis holds no weather.
        """
        palette = self.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        muted = palette.color(QPalette.ColorRole.PlaceholderText)
        grid = palette.color(QPalette.ColorRole.Mid)
        corner = QRect(8, 0, NAME_WIDTH - 16, HEADER_HEIGHT)
        painter.setPen(text)
        painter.drawText(
            corner,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            "Task",
        )
        painter.setPen(muted)
        painter.drawText(
            corner,
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            "planned hours",
        )

        right = self.width()
        metrics = QFontMetrics(painter.font())
        painter.save()
        painter.setClipRect(
            QRect(NAME_WIDTH, 0, max(0, right - NAME_WIDTH), HEADER_HEIGHT)
        )
        for tick in self._ticks():
            x = self.hour_to_x(tick)
            if x < NAME_WIDTH:
                continue
            label = f"{tick:g} h"
            if x + 3 + metrics.horizontalAdvance(label) > right - 2:
                # A label cut in half is worse than no label: the next tick says it.
                continue
            painter.setPen(QPen(grid, 1))
            painter.drawLine(QPointF(x, HEADER_HEIGHT - 5), QPointF(x, HEADER_HEIGHT - 1))
            painter.setPen(text)
            painter.drawText(
                QRectF(x + 3, 1, 70, HEADER_HEIGHT - 9),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                label,
            )
        painter.restore()

    def _draw_empty(self, painter, muted) -> None:
        message = self._problem or (
            "Add a task to start the sequence. Each row is a task; the bars show the "
            "planned hours, without any waiting for weather."
        )
        painter.setPen(muted)
        painter.drawText(
            QRect(NAME_WIDTH, 0, max(1, self.width() - NAME_WIDTH - PADDING), ROW_HEIGHT * 2),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            message,
        )

    def _draw_rows(self, painter, palette, text, muted, shade, grid, accent) -> None:
        for index in range(len(self._plan)):
            if index % 2:
                painter.fillRect(self.row_rect(index), shade)
        row = self.index_of(self._selected) if self._selected else None
        if row is not None:
            tint = QColor(accent)
            tint.setAlpha(38)
            painter.fillRect(self.row_rect(row), tint)

        # The axis is clipped to the bar area: a bar the window has left behind would
        # otherwise be painted across the name column, and the names are the legend of
        # the picture - the answer to *what is that bar* - not part of it.
        coupled_sources = self.coupled_sources()
        selected = self._selected
        painter.save()
        painter.setClipRect(self.bar_area())
        line = QColor(grid)
        line.setAlpha(70)
        painter.setPen(QPen(line, 1))
        for tick in self._ticks():
            x = self.hour_to_x(tick)
            if x >= NAME_WIDTH:
                painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        for index, item in enumerate(self._plan):
            task = self._sequence.get(item.uid)
            self._draw_bar(
                painter,
                palette,
                task,
                index,
                task.uid == selected,
                accent,
                index in coupled_sources,
            )
        painter.restore()

        painter.setPen(QPen(grid, 1))
        painter.drawLine(NAME_WIDTH - 1, 0, NAME_WIDTH - 1, self.height())
        for index, item in enumerate(self._plan):
            self._draw_name_cell(painter, self._sequence.get(item.uid), index, text, muted)

    def _draw_name_cell(self, painter, task: Activity, index: int, text, muted) -> None:
        band = self.row_rect(index)
        painter.setPen(muted)
        painter.drawText(
            QRect(4, band.top(), 22, ROW_HEIGHT),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            str(index + 1),
        )

        badge = QRect(32, band.top() + (ROW_HEIGHT - 14) // 2, 16, 14)
        fill = QColor(BAR_COLOR)
        fill.setAlpha(45)
        painter.setPen(QPen(BAR_COLOR, 1))
        painter.setBrush(QBrush(fill))
        painter.drawRoundedRect(badge, 3, 3)
        painter.setPen(text)
        painter.drawText(
            badge,
            int(Qt.AlignmentFlag.AlignCenter),
            "C" if task.is_continuous else "U",
        )

        duration = f"{task.duration_hours:g} h"
        metrics = QFontMetrics(painter.font())
        duration_width = metrics.horizontalAdvance(duration) + 10
        name_left = 54
        room = max(24, NAME_WIDTH - name_left - duration_width - 8)
        painter.setPen(text)
        painter.drawText(
            QRect(name_left, band.top(), room, ROW_HEIGHT),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            metrics.elidedText(task.name, Qt.TextElideMode.ElideRight, room),
        )
        painter.setPen(muted)
        painter.drawText(
            QRect(NAME_WIDTH - duration_width - 8, band.top(), duration_width, ROW_HEIGHT),
            int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            duration,
        )

    def on_handle(self, index: int, point) -> bool:
        """Whether ``point`` is on the link dot of row ``index``."""
        handle = self.handle_pos(index)
        if handle.isNull() or point is None:
            return False
        return (
            abs(point.x() - handle.x()) <= HANDLE_RADIUS + 4
            and abs(point.y() - handle.y()) <= BAR_HEIGHT // 2
        )

    def tick_hours(self) -> float:
        """Hour step between two ruler labels, chosen so the labels never collide."""
        scale = self.pixels_per_hour()
        for step in TICK_STEPS:
            if step * scale >= MIN_TICK_GAP:
                return float(step)
        return float(TICK_STEPS[-1])


    def _draw_bar(
        self, painter, palette, task: Activity, index: int, selected: bool, accent,
        coupled: bool = False,
    ) -> None:
        bar = self.bar_rect(index)
        if bar.isNull():
            return
        edge = QColor(BAR_COLOR).darker(115)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(QBrush(BAR_COLOR))
        painter.drawRoundedRect(bar, 4, 4)
        if task.is_continuous:
            # Hatching, not a second hue: the mode stays readable in a printout and to
            # a reader who cannot tell two blues apart.
            hatch = QColor(palette.color(QPalette.ColorRole.Base))
            hatch.setAlpha(120)
            painter.setBrush(QBrush(hatch, Qt.BrushStyle.BDiagPattern))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(bar, 4, 4)
        if selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent, 2))
            painter.drawRoundedRect(bar.adjusted(-1, -1, 1, 1), 5, 5)
        # The dot is where a relation leaves the bar, so it wears the relation's colour:
        # red when the bar is locked to the next one, the highlight when it is selected.
        if coupled:
            dot = QColor(COUPLED_COLOR)
        else:
            dot = QColor(accent) if selected else edge
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(dot))
        painter.drawEllipse(QPointF(self.handle_pos(index)), HANDLE_RADIUS, HANDLE_RADIUS)

    def _draw_links(self, painter, palette) -> None:
        colour = QColor(palette.color(QPalette.ColorRole.PlaceholderText))
        colour.setAlpha(200)
        font = QFont(painter.font())
        font.setPointSizeF(6.5)
        painter.setFont(font)
        painter.save()
        painter.setClipRect(self.bar_area())
        for index, item in enumerate(self._plan):
            task = self._sequence.get(item.uid)
            for link in task.links:
                predecessor = self.index_of(link.predecessor)
                if predecessor is None:
                    continue
                if link.kind is LinkKind.COUPLED:
                    self._draw_coupled(painter, predecessor, index)
                elif link.kind in CONNECTED_KINDS:
                    self._draw_connector(painter, predecessor, index, link.kind, colour)
        painter.restore()

    def _draw_connector(self, painter, from_index, to_index, kind: LinkKind, colour) -> None:
        """Orthogonal connector with an arrowhead, styled per relation."""
        source, target = self.bar_rect(from_index), self.bar_rect(to_index)
        if source.isNull() or target.isNull():
            return
        if kind is LinkKind.START_TO_START:
            x1, x2 = float(source.left()), float(target.left())
        elif kind is LinkKind.FINISH_TO_FINISH:
            x1, x2 = float(source.right()), float(target.right())
        else:  # finish to start: from the end of one bar to the start of the next
            x1, x2 = float(source.right()), float(target.left())
        y1, y2 = float(source.center().y()), float(target.center().y())

        direction = 1.0 if x2 >= x1 else -1.0
        elbow = x1 + direction * LINK_STEP
        path = QPainterPath(QPointF(x1, y1))
        path.lineTo(elbow, y1)
        path.lineTo(elbow, y2)
        path.lineTo(x2, y2)

        pen = QPen(colour, 1.2)
        pen.setStyle(
            {
                LinkKind.START_TO_START: Qt.PenStyle.DashLine,
                LinkKind.FINISH_TO_FINISH: Qt.PenStyle.DotLine,
            }.get(kind, Qt.PenStyle.SolidLine)
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        head = QPolygonF(
            [
                QPointF(x2, y2),
                QPointF(x2 - direction * 6, y2 - 4),
                QPointF(x2 - direction * 6, y2 + 4),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(colour))
        painter.drawPolygon(head)

        if abs(y2 - y1) >= 14:
            self._draw_badge(painter, elbow, y1, y2, kind.short, colour)

    def _draw_badge(
        self, painter, elbow: float, y1: float, y2: float, text: str, colour
    ) -> None:
        """The relation's initials beside the vertical leg of its connector."""
        painter.setPen(colour)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawText(
            QRectF(elbow + 2, min(y1, y2), 26, abs(y2 - y1)),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            text,
        )

    def _draw_coupled(self, painter, from_index: int, to_index: int) -> None:
        """A coupled pair: the finish-to-start elbow in red, ending in its padlock.

        The relation promises something a finish-to-start link does not - the second
        bar starts the moment the first one ends - so it is drawn *where* a
        finish-to-start link is and cannot be read as one: red instead of grey, ``CO``
        on the leg, and the arrowhead replaced by the padlock that says the pair may
        not be pulled apart. The leg sits inside the gap the pair actually leaves, so
        two bars that touch keep the line on their junction instead of over the second
        bar.
        """
        source, target = self.bar_rect(from_index), self.bar_rect(to_index)
        if source.isNull() or target.isNull():
            return
        x1, x2 = float(source.right()), float(target.left())
        y1, y2 = float(source.center().y()), float(target.center().y())
        elbow = x1 + max(1.0, min(float(LINK_STEP), (x2 - x1) / 2.0))

        path = QPainterPath(QPointF(x1, y1))
        path.lineTo(elbow, y1)
        path.lineTo(elbow, y2)
        path.lineTo(x2, y2)
        painter.setPen(QPen(COUPLED_COLOR, 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        self._draw_badge(painter, elbow, y1, y2, LinkKind.COUPLED.short, COUPLED_COLOR)
        self._draw_lock(painter, x2, y2)

    def _draw_lock(self, painter, x: float, y: float) -> None:
        """The padlock that closes a coupled pair, at the head of its red link."""
        painter.setPen(QPen(COUPLED_COLOR, 1.2))
        painter.setBrush(QBrush(COUPLED_COLOR))
        painter.drawRoundedRect(QRectF(x - 4, y - 1, 8, 6), 1.5, 1.5)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(x - 3, y - 6, 6, 8), 0, 180 * 16)

    def _draw_drag(self, painter, accent) -> None:
        """The rubber band while a link is being dragged."""
        if self._link_from is None or self._drag_point is None:
            return
        painter.setPen(QPen(accent, 1.4, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPointF(self.handle_pos(self._link_from)), QPointF(self._drag_point))
        painter.setBrush(QBrush(accent))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(self._drag_point), HANDLE_RADIUS + 1, HANDLE_RADIUS + 1)

    # -- interaction -------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = event.position().toPoint()
        index = self.row_at(point)
        if index is None:
            self.set_selected(None)
            self.taskSelected.emit("")
            return
        if self.on_handle(index, point):
            self._link_from = index
            self._drag_point = point
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
            return
        self.taskSelected.emit(self._plan[index].uid)
        self._press_index = index
        self._press_point = point

    def mouseMoveEvent(self, event) -> None:
        point = event.position().toPoint()
        if self._link_from is not None:
            self._drag_point = point
            self.update()
            return
        index = self.row_at(point)
        if index is not None and self.on_handle(index, point):
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif index is not None:
            self.setCursor(
                Qt.CursorShape.ClosedHandCursor
                if self._press_index is not None
                else Qt.CursorShape.OpenHandCursor
            )
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        point = event.position().toPoint()
        if self._link_from is not None:
            source = self._plan[self._link_from].uid
            target_index = self.row_at(point)
            self._link_from = None
            self._drag_point = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
            if target_index is not None and self._plan[target_index].uid != source:
                self.linkDropped.emit(
                    source, self._plan[target_index].uid, self.mapToGlobal(point)
                )
            return
        if self._press_index is not None:
            origin = self._press_index
            self._press_index = None
            self._press_point = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            target = self.row_at(point)
            if target is not None and target != origin:
                self.rowMoved.emit(origin, target)
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._link_from is None:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        """``Ctrl`` + wheel zooms on the cursor, ``Shift`` + wheel pans.

        Every other wheel is left to the enclosing scroll area on purpose: a chart that
        swallowed the tab's scrolling would surprise the user who never asked for a
        zoom. The zoom itself is anchored on the cursor so the hour being read stays
        under the pointer while the scale changes.
        """
        modifiers = event.modifiers()
        notches = event.angleDelta().y() / WHEEL_NOTCH
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            if notches:
                self.zoom_by(ZOOM_STEP**notches, event.position().x())
            event.accept()
            return
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            if notches:
                self.pan_pixels(-notches * self.bar_area_width() / 10.0)
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:
        """A new width is a new fit: the window is re-clamped and the axis repainted."""
        super().resizeEvent(event)
        self._clamp_view()
        self.update()
        self.viewChanged.emit()


class TimelineRuler(QWidget):
    """The hour axis, pinned above the rows.

    The ruler is deliberately *not* inside the scroll area: a plan is read against its
    time axis, so the axis has to stay on screen when the rows below are scrolled - a
    Gantt whose ruler scrolls away is a chart without units. It owns no scale of its
    own: every number comes from the :class:`TimelineWidget` it is given, so the ruler
    and the bars cannot disagree, and the wheel gestures - zoom and pan - work on the
    ruler exactly as they do on the bars.
    """

    def __init__(self, timeline: TimelineWidget, parent=None) -> None:
        super().__init__(parent)
        self._timeline = timeline
        self.setFixedHeight(HEADER_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(
            "Planned hours of the sequence, without any waiting for weather. "
            "Ctrl + wheel zooms the axis, Shift + wheel pans it."
        )

    @property
    def timeline(self) -> TimelineWidget:
        """The Gantt whose scale and window this ruler draws."""
        return self._timeline

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.AlternateBase))
        font = QFont(painter.font())
        font.setPointSizeF(8.5)
        painter.setFont(font)
        self._timeline.paint_ruler(painter)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.Mid), 1))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

    def wheelEvent(self, event) -> None:
        """The ruler is part of the axis, so the axis' gestures are handled here too."""
        self._timeline.wheelEvent(event)


class GanttPanel(QWidget):
    """The Gantt area of the tab: the pinned ruler, the scrolling rows, one bar.

    Three pieces, each with one job:

    * :class:`TimelineRuler` above - the hours, out of the scroll area so that scrolling
      the rows down never hides the axis;
    * :class:`TimelineWidget` inside the scroll area - the rows (up and down only);
    * a horizontal ``QScrollBar`` below - the way through the plan when the zoom shows
      less than all of it. It is shown only then, so a fitted plan keeps the plain look
      it had and the rows keep their height.

    No horizontal scrolling happens in the scroll area itself: the move is the axis' own
    first visible hour, which is why the name column - the legend that says *what* a bar
    is - stays painted at its own x while the bars slide under it.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.timeline = TimelineWidget(self)
        self.ruler = TimelineRuler(self.timeline, self)
        self.scroll = QScrollArea(self)
        self.scroll.setWidget(self.timeline)
        self.scroll.setWidgetResizable(True)
        # No frame: one pixel of frame would put the bars out of step with the ruler.
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setMinimumHeight(160)
        self.bar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.bar.setVisible(False)
        self.bar.setToolTip("The part of the plan the zoom left outside the window.")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.ruler)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.bar)
        self._syncing = False
        self.timeline.viewChanged.connect(self._sync)
        self.bar.valueChanged.connect(self._on_bar_moved)

    def _sync(self) -> None:
        """Follow the scale: the bar's range, its handle and whether it is shown."""
        timeline = self.timeline
        pixels = timeline.pixels_per_hour()
        hidden = max(0.0, timeline.span - timeline.visible_hours())
        self._syncing = True
        try:
            if hidden <= EPSILON:
                self.bar.setRange(0, 0)
                self.bar.setVisible(False)
            else:
                self.bar.setRange(0, int(math.ceil(hidden * pixels)))
                self.bar.setPageStep(int(round(timeline.bar_area_width())))
                self.bar.setSingleStep(max(1, timeline.bar_area_width() // 10))
                self.bar.setValue(int(round(timeline.view_start * pixels)))
                self.bar.setVisible(True)
        finally:
            self._syncing = False
        self.ruler.update()

    def _on_bar_moved(self, value: int) -> None:
        """The bar was dragged: the window follows, in hours."""
        if self._syncing:
            return
        self.timeline.pan_to(value / self.timeline.pixels_per_hour())

