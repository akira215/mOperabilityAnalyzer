"""The Activities toolbar's glyphs, painted in code rather than shipped as files.

A toolbar reading *Add task* / *Duplicate* / *Remove* / *Move up* / *Move down* takes
a third of the width of the panel it sits above, so those buttons carry a picture and
keep their words in the tooltip and the accessible name. Qt cannot supply the pictures
portably: ``QStyle``'s standard pixmaps are one platform's idea of a button (and none
of them means "move a row up"), a Linux desktop has an icon theme while a Windows
install has none, and ``res/`` holds the application's identity rather than a set of
tool symbols.

So every glyph is one description on a :data:`DESIGN_SIZE` grid, rendered at each size
a button may ask for - and again at doubled resolution for a high-DPI screen - in the
palette's own button-text colour, so a dark theme does not turn a tool into an empty
square. Eight lines of ``QPainter`` each buy nothing to add a dependency for.

The drawings, all on the ``32 x 32`` grid:

* :func:`add_icon` - a plus.
* :func:`duplicate_icon` - two overlapping sheets, the back one only outlined where the
  front one does not cover it, which is what makes the pair read as *copy*.
* :func:`remove_icon` - a waste bin with its lid.
* :func:`move_up_icon` / :func:`move_down_icon` - an arrow, one the mirror of the other.
* :func:`fit_icon` - a lens with an arrow in each corner: the whole plan across the
  chart, which is what the Gantt's *fit* does.
"""
from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import QApplication

#: Sizes every glyph is rendered at: the 16 px a tool button asks for, plus the ones a
#: menu, a high-DPI screen or a larger button may need.
ICON_SIZES = (16, 20, 24, 32, 48)

#: Side of the square every drawing is laid out on; it is scaled to the size asked for.
DESIGN_SIZE = 32.0

#: Pen width of a stroke, in design units (1.5 px on a 16 px icon).
STROKE = 3.0

#: Colour used when the caller has no widget palette to read a colour from.
FALLBACK_COLOR = "#1d2530"

#: Radius of the lens of the *fit* glyph, in design units.
LENS_RADIUS = 5.8

#: Where the corner arrows of the *fit* glyph start and end (distance from the centre),
#: far enough from the lens that the two never read as one spiky ring.
ARROW_TAIL = 9.0
ARROW_SHOULDER = 12.2
ARROW_TIP = 15.6

#: Half-width of an arrowhead of the *fit* glyph, in design units: narrow, so the four
#: of them read as arrows leaving the lens rather than as blades around a hub.
ARROW_HALF_WIDTH = 1.5

#: A drawing: it paints one glyph on the design grid in the colour it is given.
Drawing = Callable[[QPainter, QColor], None]


def default_color() -> QColor:
    """The palette colour a glyph is drawn in when the caller does not name one.

    A button's own text colour, so an icon sits on its button exactly as a label
    would; the application palette is used, since a glyph is built before its button
    is shown and every button on a tab shares the theme.
    """
    app = QApplication.instance()
    if app is not None:
        return app.palette().color(QPalette.ColorRole.ButtonText)
    return QColor(FALLBACK_COLOR)


# -- the glyphs ------------------------------------------------------------


def add_icon(color: QColor | None = None) -> QIcon:
    """A plus: *add a task*."""
    return _icon(_draw_plus, color)


def duplicate_icon(color: QColor | None = None) -> QIcon:
    """Two overlapping sheets: *copy the selected task*."""
    return _icon(_draw_duplicate, color)


def remove_icon(color: QColor | None = None) -> QIcon:
    """A waste bin: *remove the selected task*."""
    return _icon(_draw_bin, color)


def move_up_icon(color: QColor | None = None) -> QIcon:
    """An arrow pointing up: *move the task one row up*."""
    return _icon(lambda painter, tint: _draw_arrow(painter, tint, up=True), color)


def move_down_icon(color: QColor | None = None) -> QIcon:
    """An arrow pointing down: *move the task one row down*."""
    return _icon(lambda painter, tint: _draw_arrow(painter, tint, up=False), color)


def fit_icon(color: QColor | None = None) -> QIcon:
    """A lens with an arrow in each corner: *fit the whole plan across the chart*."""
    return _icon(_draw_fit, color)


# -- painting --------------------------------------------------------------


def _icon(draw: Drawing, color: QColor | None = None) -> QIcon:
    """Render one drawing at every size of :data:`ICON_SIZES`, for 1x and 2x screens.

    A ``QIcon`` holding a pixmap per size is what lets Qt pick the right bitmap for a
    tool button on a standard screen and on a Retina / 4K one, instead of scaling a
    single small image up and blurring the strokes.
    """
    tint = QColor(color) if color is not None else default_color()
    icon = QIcon()
    for size in ICON_SIZES:
        for ratio in (1, 2):
            icon.addPixmap(_render(draw, tint, size, ratio))
    return icon


def _render(draw: Drawing, color: QColor, size: int, ratio: int) -> QPixmap:
    """One glyph at ``size`` logical pixels, ``ratio`` device pixels each."""
    pixels = max(1, int(round(size * ratio)))
    pixmap = QPixmap(pixels, pixels)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(pixels / DESIGN_SIZE, pixels / DESIGN_SIZE)
        painter.setPen(_pen(color))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        draw(painter, color)
    finally:
        painter.end()
    # Device pixels were painted; the ratio is metadata, so it is set afterwards.
    pixmap.setDevicePixelRatio(float(ratio))
    return pixmap


def _pen(color: QColor) -> QPen:
    pen = QPen(color)
    pen.setWidthF(STROKE)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_plus(painter: QPainter, _color: QColor) -> None:
    painter.drawLine(QPointF(16.0, 5.5), QPointF(16.0, 26.5))
    painter.drawLine(QPointF(5.5, 16.0), QPointF(26.5, 16.0))


def _draw_duplicate(painter: QPainter, _color: QColor) -> None:
    # The sheet behind: only the two edges the front sheet leaves visible, so the
    # pair reads as a copy without either sheet having to be filled in.
    back = QPainterPath()
    back.moveTo(20.5, 5.5)
    back.lineTo(10.5, 5.5)
    back.quadTo(5.5, 5.5, 5.5, 10.5)
    back.lineTo(5.5, 20.5)
    painter.drawPath(back)
    painter.drawRoundedRect(QRectF(11.5, 11.5, 15.0, 15.0), 3.2, 3.2)


def _draw_bin(painter: QPainter, _color: QColor) -> None:
    # Lid, the handle on top of it, and a can that narrows towards its foot.
    painter.drawLine(QPointF(6.5, 9.5), QPointF(25.5, 9.5))
    painter.drawPolyline(
        QPolygonF(
            [
                QPointF(12.5, 9.5),
                QPointF(12.5, 5.5),
                QPointF(19.5, 5.5),
                QPointF(19.5, 9.5),
            ]
        )
    )
    painter.drawPolyline(
        QPolygonF(
            [
                QPointF(9.5, 9.5),
                QPointF(11.0, 26.5),
                QPointF(21.0, 26.5),
                QPointF(22.5, 9.5),
            ]
        )
    )


def _draw_arrow(painter: QPainter, _color: QColor, up: bool) -> None:
    def y(value: float) -> float:
        """``value`` counted from the top, or from the bottom for a down arrow."""
        return value if up else DESIGN_SIZE - value

    painter.drawLine(QPointF(16.0, y(26.5)), QPointF(16.0, y(7.5)))
    painter.drawPolyline(
        QPolygonF(
            [
                QPointF(7.5, y(15.5)),
                QPointF(16.0, y(6.5)),
                QPointF(24.5, y(15.5)),
            ]
        )
    )


def _draw_fit(painter: QPainter, _color: QColor) -> None:
    """A lens, with an arrow leaving it towards each corner of the square.

    The arrowheads are two strokes each rather than a filled triangle: a filled head
    this close to the lens merges with the ring at button size and the glyph turns
    into a spiked hub, while a thin ``V`` keeps its own shape all the way down to
    16 px.
    """
    centre = QPointF(16.0, 16.0)
    painter.drawEllipse(centre, LENS_RADIUS, LENS_RADIUS)
    for unit in _diagonals():
        across = QPointF(-unit.y(), unit.x())
        painter.drawLine(_along(centre, unit, ARROW_TAIL), _along(centre, unit, ARROW_TIP))
        painter.drawPolyline(
            QPolygonF(
                [
                    _along(centre, unit, ARROW_SHOULDER) + across * ARROW_HALF_WIDTH,
                    _along(centre, unit, ARROW_TIP),
                    _along(centre, unit, ARROW_SHOULDER) - across * ARROW_HALF_WIDTH,
                ]
            )
        )


def _diagonals() -> list[QPointF]:
    """Unit vectors pointing to the four corners of the design grid."""
    return [
        QPointF(sx / math.sqrt(2.0), sy / math.sqrt(2.0))
        for sx, sy in ((-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0))
    ]


def _along(origin: QPointF, unit: QPointF, distance: float) -> QPointF:
    """The point ``distance`` design units from ``origin`` along the direction ``unit``."""
    return QPointF(origin.x() + unit.x() * distance, origin.y() + unit.y() * distance)
