import os

# Must be set before QApplication is created (headless CI / no display).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from app.views import icons
from app.views.icons import (
    DISABLED_CONTRAST,
    ICON_SIZES,
    MENU_ICONS,
    contrast_ratio,
    default_disabled_color,
    menu_color,
    menu_disabled_color,
    menu_icon,
    readable,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _image(name: str, size: int = 16, mode: QIcon.Mode = QIcon.Mode.Normal):
    """The glyph ``name`` as drawn at ``size``, in ``mode``."""
    return menu_icon(name).pixmap(QSize(size, size), mode).toImage()


def _painted(image) -> int:
    """How many pixels of ``image`` carry paint at all."""
    return sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    )


def test_the_menu_bar_has_sixteen_glyphs_and_no_twins(qapp):
    """One drawing per leaf action, sixteen of them, each registered under its own name."""
    assert len(MENU_ICONS) == 16
    assert all(callable(draw) for draw in MENU_ICONS.values())
    # The names are the menu bar's own words, so a reader of the window can find them.
    assert list(MENU_ICONS)[:4] == [
        "new-project",
        "open-project",
        "save-project",
        "save-project-as",
    ]


def test_every_menu_glyph_paints_at_sixteen_pixels(qapp):
    """No glyph is blank, and none is a full square: a menu shows a picture, not a chip."""
    for name in MENU_ICONS:
        painted = _painted(_image(name))
        assert 30 <= painted <= 200, f"{name} paints {painted} of 256 pixels"


def test_every_menu_glyph_is_painted_again_for_the_disabled_state(qapp):
    """A greyed-out entry keeps its shape: its own pixmap, not Qt's fading of the other."""
    for name in MENU_ICONS:
        normal = _image(name)
        disabled = _image(name, mode=QIcon.Mode.Disabled)
        assert _painted(disabled) > 0, name
        assert normal != disabled, f"{name} has no disabled drawing of its own"
        # The shape is the same - only the colour differs - so the picture does not move
        # under a disabled entry either.
        assert _shape(normal) == _shape(disabled), name


def _shape(image) -> list[tuple[int, int]]:
    """Every pixel of ``image`` that carries paint, so two drawings can be compared."""
    return [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    ]


def test_no_two_menu_glyphs_look_alike(qapp):
    """Sixteen drawings that differ by silhouette, not by name."""
    drawings = {name: _image(name) for name in MENU_ICONS}
    names = list(drawings)
    for position, name in enumerate(names):
        for other in names[position + 1 :]:
            assert drawings[name] != drawings[other], f"{name} and {other} are the same"


def test_every_glyph_stays_inside_its_square(qapp):
    """Nothing is clipped, at any size a menu or a high-DPI screen may ask for."""
    for name in MENU_ICONS:
        icon = menu_icon(name)
        for size in ICON_SIZES:
            image = icon.pixmap(QSize(size, size)).toImage()
            last = image.width() - 1
            border = (
                [image.pixelColor(x, 0).alpha() for x in range(image.width())]
                + [image.pixelColor(x, last).alpha() for x in range(image.width())]
                + [image.pixelColor(0, y).alpha() for y in range(image.height())]
                + [image.pixelColor(last, y).alpha() for y in range(image.height())]
            )
            assert max(border) == 0, f"{name} touches the edge at {size} px"


def test_the_drawings_are_strokes_only(qapp):
    """A glyph is drawn on the design grid, in the colour it was given, and no other."""
    tint = QColor("#123456")
    image = menu_icon("run", tint).pixmap(QSize(48, 48)).toImage()
    colours = {
        image.pixelColor(x, y).name()
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() == 255
    }
    assert colours == {tint.name()}


def test_a_glyph_is_asked_for_by_name(qapp):
    """A name that is not registered is an error, not an empty square."""
    with pytest.raises(KeyError, match="not-a-glyph"):
        menu_icon("not-a-glyph")


def test_the_menu_glyph_colour_is_the_menu_text_colour(qapp):
    """An entry's picture is drawn in the colour its label is drawn in."""
    palette = QApplication.instance().palette()
    assert menu_color() == palette.color(QPalette.ColorRole.Text)
    assert icons.menu_background() == palette.color(QPalette.ColorRole.Window)


def test_the_disabled_colour_keeps_three_to_one_contrast_in_either_palette(qapp):
    """A 1.5 px stroke needs 3:1, which is more than Qt's greying leaves it."""
    cases = (
        (QColor("#efefef"), QColor("#bebebe")),  # a light menu, Qt's grey
        (QColor("#2b2b2b"), QColor("#6f6f6f")),  # a dark one, the same way
    )
    for background, qt_grey in cases:
        # Qt's own disabled grey is exactly the fade that is being avoided here.
        assert contrast_ratio(qt_grey, background) < DISABLED_CONTRAST
        lifted = readable(qt_grey, background)
        assert contrast_ratio(lifted, background) >= DISABLED_CONTRAST


def test_the_lift_is_the_smallest_that_fits(qapp):
    """The grey is darkened, not blackened: a disabled entry still looks disabled."""
    grey = QColor("#bebebe")
    lifted = readable(grey, QColor("#efefef"))
    assert lifted != grey
    assert 100 < lifted.lightness() < grey.lightness()


def test_a_colour_that_already_reads_is_left_alone(qapp):
    """A palette that keeps its own disabled colour is not second-guessed."""
    kept = QColor("#7a7a7a")
    assert readable(kept, QColor("#efefef")) == kept
    # ... and one that reads on a dark menu is left where it is, not pushed to white.
    assert readable(QColor("#a0a0a0"), QColor("#1e1e1e")) == QColor("#a0a0a0")


def test_the_application_palette_supplies_both_colours(qapp):
    """The window never names a colour: they come from the palette it is drawn in."""
    palette = QApplication.instance().palette()
    assert menu_disabled_color() == readable(
        palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text),
        palette.color(QPalette.ColorRole.Window),
    )
    background = icons.menu_background()
    assert contrast_ratio(menu_disabled_color(), background) >= DISABLED_CONTRAST
    # The toolbar's glyphs are treated the same way, against the button they sit on.
    button = palette.color(QPalette.ColorRole.Button)
    assert contrast_ratio(default_disabled_color(), button) >= DISABLED_CONTRAST


def test_contrast_ratio_is_the_wcag_number(qapp):
    """The measure the floor is stated in, so the floor means what WCAG means by it."""
    assert contrast_ratio(QColor("#000000"), QColor("#ffffff")) == pytest.approx(
        21.0, abs=0.01
    )
    assert contrast_ratio(QColor("#ffffff"), QColor("#000000")) == pytest.approx(
        21.0, abs=0.01
    )
    assert contrast_ratio(QColor("#808080"), QColor("#808080")) == pytest.approx(1.0)
    # #767676 on white is the classic 4.5:1 of the accessibility guidelines.
    assert contrast_ratio(QColor("#767676"), QColor("#ffffff")) == pytest.approx(
        4.54, abs=0.02
    )


def test_the_toolbar_glyphs_carry_a_disabled_drawing_too(qapp):
    """The six tool buttons share the treatment: the same shape, a colour that reads."""
    for make in (
        icons.add_icon,
        icons.duplicate_icon,
        icons.remove_icon,
        icons.move_up_icon,
        icons.move_down_icon,
        icons.fit_icon,
    ):
        icon = make()
        normal = icon.pixmap(QSize(16, 16), QIcon.Mode.Normal).toImage()
        disabled = icon.pixmap(QSize(16, 16), QIcon.Mode.Disabled).toImage()
        assert _painted(normal) > 0
        assert _painted(disabled) > 0
        assert normal != disabled


def test_every_glyph_is_rendered_for_high_dpi_screens(qapp):
    """Each size is in the icon twice, once for a 1x screen and once for a 2x one."""
    icon = menu_icon("about")
    sizes = {(size.width(), size.height()) for size in icon.availableSizes()}
    # A pixmap declares the pixels it holds, so the doubled ones show up at twice the
    # size: both of each pair have to be there for Qt to pick the sharper drawing.
    expected = {size for size in ICON_SIZES} | {2 * size for size in ICON_SIZES}
    assert sizes == {(size, size) for size in expected}
    doubled = icon.pixmap(QSize(32, 32), 2.0).toImage()
    assert doubled.width() == 2 * 32
    # The doubled request is the sharper drawing, not the smaller one blown up.
    assert doubled.width() > icon.pixmap(QSize(16, 16), 2.0).toImage().width()

