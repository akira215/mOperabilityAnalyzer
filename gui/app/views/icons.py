"""The application's glyphs, painted in code rather than shipped as files.

A toolbar reading *Add task* / *Duplicate* / *Remove* / *Move up* / *Move down* takes
a third of the width of the panel it sits above, so those buttons carry a picture and
keep their words in the tooltip and the accessible name. The menu bar's sixteen items
carry one too, one glyph each and none on the six titles, so the bar can be read by
shape alone. Qt cannot supply the pictures portably: ``QStyle``'s standard pixmaps are
one platform's idea of a button (and none of them means "move a row up"), a Linux
desktop has an icon theme while a Windows install has none, ``QIcon.fromTheme`` finds
nothing there at all, and ``res/`` holds the application's identity rather than a set
of tool symbols.

So every glyph is one description on a :data:`DESIGN_SIZE` grid, rendered at each size
a button or a menu may ask for - and again at doubled resolution for a high-DPI screen
- in the palette's own text colour, so a dark theme does not turn a tool into an empty
square. Eight lines of ``QPainter`` each buy nothing to add a dependency for, and no
third-party icon set has to be credited, bundled or kept in step.

The drawings, all on the ``32 x 32`` grid:

* :func:`add_icon` - a plus.
* :func:`duplicate_icon` - two overlapping sheets, the back one only outlined where the
  front one does not cover it, which is what makes the pair read as *copy*.
* :func:`remove_icon` - a waste bin with its lid.
* :func:`move_up_icon` / :func:`move_down_icon` - an arrow, one the mirror of the other.
* :func:`fit_icon` - a lens with an arrow in each corner: the whole plan across the
  chart, which is what the Gantt's *fit* does.

The menu bar's glyphs, asked for by name through :func:`menu_icon` and listed in
:data:`MENU_ICONS`:

* ``new-project`` - a sheet with a plus in it: a document that does not exist yet.
* ``open-project`` - a folder: opening is choosing a file, in every menu that has one.
* ``save-project`` - a tray with an arrow entering it: written where it already lives.
* ``save-project-as`` - a sheet with an arrow entering it: this document, another file.
* ``import`` - an arrow landing on two rows: a file arriving in the record.
* ``layout`` - four rows, the first one drawn heavy: the column-name line over the data.
* ``save-metocean`` - two rows above an arrow dropping into a tray: the record written.
* ``open-sequence`` - two offset bars (a plan) under an arrow: a plan read in.
* ``save-sequence`` - those bars above an arrow dropping into a tray: the plan written.
* ``settings`` - two sliders, each with its knob: the run's own numbers.
* ``run`` - a play triangle: the sweep.
* ``heatmap`` - a baseline with three rising bars: the ramp both heat maps are drawn in.
* ``about`` - a ring around an ``i``.
* ``licence`` - an open book.
* ``repository`` - a page with an arrow leaving it: this project, over there.
* ``updates`` - an almost closed circle with an arrowhead: fetch the newest.

Drawings differ by silhouette rather than by detail, because a menu draws them at
16 px where a stroke is 1.5 px wide and anything closer than 2 px apart merges: no
glyph is filled, none carries more than ~7 strokes, and every stroke stays inside the
4.0 - 28.0 band of the grid. A disabled one is drawn again in the disabled text colour,
lifted to :data:`DISABLED_CONTRAST` against the menu it sits in, because Qt's own
greying of an icon runs to about 1.8:1 on this palette and a 1.5 px stroke at that
contrast is not a picture any more.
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

#: Contrast ratio, against the surface it sits on, that a *disabled* glyph is lifted to.
#: Qt's own greying of an icon lands near 1.8:1 on the standard palette, where a 1.5 px
#: stroke is no longer a picture; 3:1 is WCAG's floor for a graphical object.
DISABLED_CONTRAST = 3.0

#: How far, per step, a colour is moved towards black or white to reach that floor.
LIFT_STEP = 0.03

#: Relative luminance below which a surface counts as dark, so a glyph is lifted towards
#: white rather than towards black. WCAG's own midpoint between black and white.
DARK_SURFACE = 0.18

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

#: Pen width, in design units, of a stroke that carries a glyph's meaning by weight: the
#: column-name line of *Headers & data rows*, drawn heavier than the rows under it.
HEAVY = 5.0

#: Pen width of a bar, in design units: a task of a plan, a column of a heat map. Fat
#: enough to read as a shape at 16 px, thin enough to leave a gap to its neighbour.
BAR = 4.5

#: Radius of a slider's knob (*Simulation Settings*) and of the ring around the ``i`` of
#: *About*, in design units.
KNOB_RADIUS = 4.5
INFO_RADIUS = 10.5

#: Where the *updates* glyph's circle starts and stops, in degrees counter-clockwise from
#: three o'clock: a ring open at the top, with the head at the opening's left side.
UPDATE_START = 55.0
UPDATE_SPAN = -290.0
UPDATE_RADIUS = 10.0
UPDATE_HEAD = 4.2
UPDATE_HEAD_ANGLE = 132.0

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


# -- colour ----------------------------------------------------------------


def menu_color() -> QColor:
    """The colour a menu item's glyph is drawn in: that item's own text colour.

    ``QPalette.Text`` is the role a style paints a menu entry's label with (and a
    ``QMenu`` resolves ``ButtonText`` to the same colour, so the two coincide on the
    platforms this ships to - see :func:`menu_disabled_color` for the other end).
    The application palette is read, because a menu is built before it is shown and
    the whole bar shares the theme.
    """
    return _palette_color(QPalette.ColorRole.Text, FALLBACK_COLOR)


def menu_background() -> QColor:
    """The colour a menu is drawn on, which is what a glyph's contrast is measured against."""
    return _palette_color(QPalette.ColorRole.Window, "#efefef")


def menu_disabled_color() -> QColor:
    """The colour a *disabled* menu glyph is drawn in: the text colour, lifted enough.

    A disabled item's label is painted in ``QPalette.Disabled/Text`` and the glyph
    follows it, so a greyed entry looks greyed as a whole rather than in two shades.
    Qt's greying of a *pixmap* is a separate business and much weaker - it fades the
    stroke to about 1.8:1 against a light menu - so the colour is lifted to
    :data:`DISABLED_CONTRAST` here and the disabled pixmaps are painted with it
    instead of being left to the style.
    """
    return _disabled_color(QPalette.ColorRole.Text, menu_background())


def default_disabled_color() -> QColor:
    """The same for a toolbar glyph: the button's disabled text, lifted the same way."""
    surface = _palette_color(QPalette.ColorRole.Button, "#efefef")
    return _disabled_color(QPalette.ColorRole.ButtonText, surface)


def _disabled_color(text_role: QPalette.ColorRole, surface: QColor) -> QColor:
    """``text_role`` of the disabled group, lifted to be legible on ``surface``."""
    disabled = _palette_color(
        text_role, FALLBACK_COLOR, group=QPalette.ColorGroup.Disabled
    )
    return readable(disabled, surface, DISABLED_CONTRAST)


def _palette_color(
    role: QPalette.ColorRole,
    fallback: str,
    group: QPalette.ColorGroup = QPalette.ColorGroup.Active,
) -> QColor:
    """``role`` of the application palette, or ``fallback`` when there is no application."""
    app = QApplication.instance()
    if app is not None:
        return app.palette().color(group, role)
    return QColor(fallback)


def readable(
    color: QColor, background: QColor, minimum: float = DISABLED_CONTRAST
) -> QColor:
    """``color``, darkened or lightened just enough to keep ``minimum`` against ``background``.

    Colour is what makes a disabled glyph readable at all - a stroke 1.5 px wide has no
    room for a lighter shade of itself - so a palette that greys an entry out further
    than :data:`DISABLED_CONTRAST` allows is overruled by the smallest step that fits,
    towards black on a light surface and towards white on a dark one. A colour that
    already carries enough contrast is returned unchanged, so a deliberate palette is
    never second-guessed.
    """
    lifted = QColor(color)
    if contrast_ratio(lifted, background) >= minimum:
        return lifted
    towards = (
        QColor(0, 0, 0)
        if _luminance(background) > DARK_SURFACE
        else QColor(255, 255, 255)
    )
    while contrast_ratio(lifted, background) < minimum:
        red, green, blue, _alpha = lifted.getRgbF()
        red = _step_towards(red, towards.redF())
        green = _step_towards(green, towards.greenF())
        blue = _step_towards(blue, towards.blueF())
        lifted.setRgbF(red, green, blue)
        if (red, green, blue) == (towards.redF(), towards.greenF(), towards.blueF()):
            break
    return lifted


def _step_towards(value: float, target: float) -> float:
    """``value`` moved one :data:`LIFT_STEP` towards ``target``, without passing it."""
    if value < target:
        return min(target, value + LIFT_STEP)
    return max(target, value - LIFT_STEP)


def contrast_ratio(first: QColor, second: QColor) -> float:
    """WCAG 2.1 contrast ratio of two opaque colours: 1.0 (none) to 21.0 (black on white)."""
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _luminance(color: QColor) -> float:
    """Relative luminance of ``color``, as WCAG 2.1 defines it."""

    def channel(value: float) -> float:
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue, _alpha = color.getRgbF()
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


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


def menu_icon(name: str, color: QColor | None = None) -> QIcon:
    """The glyph a menu item carries, by the name it is registered under.

    The bar asks for a glyph by name, so the sixteen of them live here beside the
    drawings rather than in a chain of ``setIcon`` calls in the window: the window
    holds one table of (action, name) and this module owns what the name looks like.

    Both modes are painted from the palette - the item's text colour for the entry as
    it stands, the lifted disabled colour for it greyed out - so a caller never has to
    know which roles a menu is drawn with. ``color`` overrides the first of the two,
    which is what a test paints with to compare two drawings under one colour.
    """
    try:
        draw = MENU_ICONS[name]
    except KeyError:
        raise KeyError(f"no menu glyph is named {name!r}") from None
    tint = QColor(color) if color is not None else menu_color()
    return _icon(draw, tint, menu_disabled_color())


# -- painting --------------------------------------------------------------


def _icon(
    draw: Drawing, color: QColor | None = None, disabled: QColor | None = None
) -> QIcon:
    """Render one drawing at every size of :data:`ICON_SIZES`, for 1x and 2x screens.

    A ``QIcon`` holding a pixmap per size is what lets Qt pick the right bitmap for a
    tool button on a standard screen and on a Retina / 4K one, instead of scaling a
    single small image up and blurring the strokes.

    The disabled pixmaps are painted rather than left to Qt, which would take the
    normal ones and fade them by half: at 1.5 px a faded stroke is a smudge, so the
    shape is drawn again in a colour that was chosen to stay readable - see
    :func:`default_disabled_color` and :func:`menu_disabled_color`.
    """
    tint = QColor(color) if color is not None else default_color()
    faded = QColor(disabled) if disabled is not None else default_disabled_color()
    icon = QIcon()
    for size in ICON_SIZES:
        for ratio in (1, 2):
            icon.addPixmap(_render(draw, tint, size, ratio), QIcon.Mode.Normal)
            icon.addPixmap(_render(draw, faded, size, ratio), QIcon.Mode.Disabled)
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


def _pen(color: QColor, width: float = STROKE) -> QPen:
    pen = QPen(color)
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _draw_plus(painter: QPainter, _color: QColor) -> None:
    _plus(painter, QPointF(16.0, 16.0), 10.5)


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


# -- the menu bar's glyphs -------------------------------------------------
#
# One per leaf item, none on the six titles. They differ by silhouette rather than by
# detail, because a menu asks for 16 px where a stroke is 1.5 px: two strokes closer
# than 2 px merge, so nothing here is filled, nothing leans on fine internal lines, and
# every stroke stays inside the 4.0 - 28.0 band of the grid.


def _draw_new_project(painter: QPainter, _color: QColor) -> None:
    """A sheet with a plus in it: a document that does not exist yet."""
    _sheet(painter, left=5.5, top=5.5, right=22.5, bottom=26.5, fold=6.0)
    _plus(painter, QPointF(14.0, 18.0), 4.0)


def _draw_open_project(painter: QPainter, _color: QColor) -> None:
    """A folder: opening is choosing a file, in every menu that has one."""
    _polyline(
        painter,
        (5.5, 26.5),
        (5.5, 8.5),
        (11.5, 8.5),
        (14.5, 12.0),
        (26.5, 12.0),
        (26.5, 26.5),
        (5.5, 26.5),
    )


def _draw_save_project(painter: QPainter, _color: QColor) -> None:
    """An arrow entering a tray: the session, written where it already lives."""
    _tray(painter, left=5.5, top=16.5, right=26.5, bottom=26.5)
    _down_arrow(painter, QPointF(16.0, 4.5), tip_y=20.5, half_width=6.0)


def _draw_save_project_as(painter: QPainter, _color: QColor) -> None:
    """A sheet with an arrow entering it: this document, under another name."""
    _sheet(painter, left=5.5, top=5.5, right=26.5, bottom=26.5, fold=7.0)
    _down_arrow(painter, QPointF(16.0, 9.5), tip_y=21.0, half_width=5.5)


def _draw_import(painter: QPainter, _color: QColor) -> None:
    """An arrow landing on two rows: a file arriving in the record."""
    _down_arrow(painter, QPointF(16.0, 4.0), tip_y=13.5, half_width=6.5)
    painter.drawLine(QPointF(5.5, 20.0), QPointF(26.5, 20.0))
    painter.drawLine(QPointF(5.5, 26.5), QPointF(26.5, 26.5))


def _draw_layout(painter: QPainter, color: QColor) -> None:
    """Four rows, the first drawn heavy: the column-name line over the data.

    The weight is what the glyph says: which of these lines is not like the others. It is
    the one thing a stroke can still carry at 16 px - a heavier line is a wider line,
    where shading or lettering is not.
    """
    for position, y in enumerate((5.5, 12.0, 18.5, 25.0)):
        painter.setPen(_pen(color, HEAVY if position == 0 else STROKE))
        painter.drawLine(QPointF(5.5, y), QPointF(26.5, y))


def _draw_save_metocean(painter: QPainter, _color: QColor) -> None:
    """A sheet with a horizontal arrow in it: the table written to a new CSV.

    Sideways travel is what tells this glyph from *Save project* and *Save project as*,
    the two other arrows pointing at a sheet: those write the session into the document
    it already lives in, this one carries the record out into a file of its own.
    """
    _sheet(painter, left=5.5, top=5.5, right=26.5, bottom=26.5, fold=7.0)
    painter.drawLine(QPointF(9.5, 16.0), QPointF(20.5, 16.0))
    _polyline(painter, (16.0, 11.5), (20.5, 16.0), (16.0, 20.5))


def _draw_open_sequence(painter: QPainter, color: QColor) -> None:
    """Two offset bars under an arrow: a plan read in."""
    _down_arrow(painter, QPointF(16.0, 4.0), tip_y=13.0, half_width=6.0)
    _bars(painter, color, top=19.5)


def _draw_save_sequence(painter: QPainter, color: QColor) -> None:
    """Those bars above an arrow dropping into a tray: the plan written."""
    _bars(painter, color, top=6.0)
    _down_arrow(painter, QPointF(16.0, 13.5), tip_y=23.5, half_width=3.5)
    _tray(painter, left=7.5, top=20.5, right=24.5, bottom=26.5)


def _draw_settings(painter: QPainter, _color: QColor) -> None:
    """Two sliders, each with its knob: the numbers the next run is made with."""
    for y, knob in ((11.5, 12.0), (20.5, 20.0)):
        painter.drawLine(QPointF(5.5, y), QPointF(26.5, y))
        painter.drawEllipse(QPointF(knob, y), KNOB_RADIUS, KNOB_RADIUS)


def _draw_run(painter: QPainter, _color: QColor) -> None:
    """A play triangle, outlined: the sweep itself."""
    painter.drawPolygon(
        QPolygonF([QPointF(10.5, 5.5), QPointF(25.5, 16.0), QPointF(10.5, 26.5)])
    )


def _draw_heatmap(painter: QPainter, color: QColor) -> None:
    """A baseline with three rising bars: the ramp both heat maps are drawn in.

    The bars stop a little above the baseline so that their round feet end inside it:
    a cap poking out below reads as a nick in the line rather than as a bar standing
    on it.
    """
    painter.setPen(_pen(color, BAR))
    for x, top in ((9.5, 19.5), (16.0, 13.0), (22.5, 6.5)):
        painter.drawLine(QPointF(x, top), QPointF(x, 25.5))
    painter.setPen(_pen(color))
    painter.drawLine(QPointF(5.5, 26.5), QPointF(26.5, 26.5))


def _draw_about(painter: QPainter, _color: QColor) -> None:
    """A ring around an ``i``: what this application is.

    The dot is a stroke of almost no length: with round caps that paints a disc without
    filling anything, which is the one way to have a dot in a set of outlines. It sits
    clear of the stem, because a dot that touches it is a bar at 16 px.
    """
    painter.drawEllipse(QPointF(16.0, 16.0), INFO_RADIUS, INFO_RADIUS)
    painter.drawLine(QPointF(16.0, 9.5), QPointF(16.0, 9.6))
    painter.drawLine(QPointF(16.0, 15.0), QPointF(16.0, 22.5))


def _draw_licence(painter: QPainter, _color: QColor) -> None:
    """An open book: the licence the application ships and may be used under."""
    pages = QPainterPath()
    pages.moveTo(5.5, 9.5)
    pages.quadTo(11.0, 9.0, 16.0, 12.5)
    pages.quadTo(21.0, 9.0, 26.5, 9.5)
    pages.lineTo(26.5, 23.0)
    pages.quadTo(21.0, 22.5, 16.0, 26.0)
    pages.quadTo(11.0, 22.5, 5.5, 23.0)
    pages.lineTo(5.5, 9.5)
    painter.drawPath(pages)
    painter.drawLine(QPointF(16.0, 12.5), QPointF(16.0, 26.0))


def _draw_repository(painter: QPainter, _color: QColor) -> None:
    """A box with an arrow leaving it: this project, over there in a browser."""
    _polyline(painter, (5.5, 12.0), (5.5, 26.5), (20.0, 26.5), (20.0, 20.0))
    painter.drawLine(QPointF(14.5, 17.5), QPointF(24.0, 8.0))
    _polyline(painter, (17.5, 6.0), (26.0, 6.0), (26.0, 14.5))


def _draw_updates(painter: QPainter, _color: QColor) -> None:
    """An almost closed circle with an arrowhead: fetch the newest release.

    The head is placed from the circle's own end and the tangent there, so the two stay
    together whatever the ring is made of: a head set by hand drifts off the curve as
    soon as the arc is redrawn.
    """
    centre = QPointF(16.0, 16.0)
    painter.drawArc(
        QRectF(
            centre.x() - UPDATE_RADIUS,
            centre.y() - UPDATE_RADIUS,
            2.0 * UPDATE_RADIUS,
            2.0 * UPDATE_RADIUS,
        ),
        int(UPDATE_START * 16),
        int(UPDATE_SPAN * 16),
    )
    end = UPDATE_START + UPDATE_SPAN
    tip = _at(centre, end, UPDATE_RADIUS)
    # The ring is drawn clockwise, so the tangent at its tip is a quarter turn behind it.
    for offset in (-UPDATE_HEAD_ANGLE, UPDATE_HEAD_ANGLE):
        painter.drawLine(tip, _at(tip, end - 90.0 + offset, UPDATE_HEAD))


# -- the pieces the menu glyphs are built from -----------------------------


def _polyline(painter: QPainter, *points: tuple[float, float]) -> None:
    """Stroke one line through ``points``, given as design-grid pairs."""
    painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


def _plus(painter: QPainter, centre: QPointF, arm: float) -> None:
    """A plus centred on ``centre``, ``arm`` design units long on each side."""
    painter.drawLine(
        QPointF(centre.x() - arm, centre.y()), QPointF(centre.x() + arm, centre.y())
    )
    painter.drawLine(
        QPointF(centre.x(), centre.y() - arm), QPointF(centre.x(), centre.y() + arm)
    )


def _down_arrow(
    painter: QPainter, origin: QPointF, tip_y: float, half_width: float
) -> None:
    """An arrow hanging from ``origin`` down to ``tip_y``, its head ``half_width`` wide.

    The head is as long as it is wide, so every one of them is the same 45 degrees and a
    smaller marker is a smaller arrow rather than a differently shaped one.
    """
    tip = QPointF(origin.x(), tip_y)
    painter.drawLine(origin, tip)
    _polyline(
        painter,
        (tip.x() - half_width, tip_y - half_width),
        (tip.x(), tip_y),
        (tip.x() + half_width, tip_y - half_width),
    )


def _sheet(
    painter: QPainter, left: float, top: float, right: float, bottom: float, fold: float
) -> None:
    """A sheet of paper, its top-right corner folded down by ``fold`` design units."""
    sheet = QPainterPath()
    sheet.moveTo(left, bottom)
    sheet.lineTo(left, top)
    sheet.lineTo(right - fold, top)
    sheet.lineTo(right, top + fold)
    sheet.lineTo(right, bottom)
    sheet.lineTo(left, bottom)
    painter.drawPath(sheet)


def _tray(
    painter: QPainter, left: float, top: float, right: float, bottom: float
) -> None:
    """A tray open at the top: three sides of the thing something is put into."""
    _polyline(painter, (left, top), (left, bottom), (right, bottom), (right, top))


def _bars(painter: QPainter, color: QColor, top: float) -> None:
    """Two offset bars: a task on each of two rows, one starting where the other ends."""
    painter.setPen(_pen(color, BAR))
    painter.drawLine(QPointF(5.5, top), QPointF(18.0, top))
    painter.drawLine(QPointF(14.0, top + 6.5), QPointF(26.5, top + 6.5))
    painter.setPen(_pen(color))


def _at(centre: QPointF, angle: float, distance: float) -> QPointF:
    """The point ``distance`` from ``centre`` at ``angle`` degrees, counter-clockwise.

    Qt measures from three o'clock with ``y`` growing downwards, so the sine is taken off
    rather than added: the angle then reads the way it does on paper.
    """
    radians = math.radians(angle)
    return QPointF(
        centre.x() + distance * math.cos(radians),
        centre.y() - distance * math.sin(radians),
    )


#: The menu bar's glyphs, by the name the window asks for them, in the bar's own order.
#: Sixteen entries and sixteen drawings: no two items share a picture, so the shape of an
#: entry says which entry it is.
MENU_ICONS: dict[str, Drawing] = {
    "new-project": _draw_new_project,
    "open-project": _draw_open_project,
    "save-project": _draw_save_project,
    "save-project-as": _draw_save_project_as,
    "import": _draw_import,
    "layout": _draw_layout,
    "save-metocean": _draw_save_metocean,
    "open-sequence": _draw_open_sequence,
    "save-sequence": _draw_save_sequence,
    "settings": _draw_settings,
    "run": _draw_run,
    "heatmap": _draw_heatmap,
    "about": _draw_about,
    "licence": _draw_licence,
    "repository": _draw_repository,
    "updates": _draw_updates,
}
