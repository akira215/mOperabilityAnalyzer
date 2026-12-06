"""The Settings menu's *Heatmap...* dialog: the palette every heat map is drawn with.

The tables that print shares - the two analysis tabs and the two of the Downtime tab -
print a few hundred numbers and tint them with a ramp. Which ramp is a matter of taste
and of the screen the tables are read on, so the choice is offered once, in one place:
this dialog picks the *type* of scale - a **sequential** one whose strength grows along
one hue family, or a **diverging** one that runs from one contrast colour through a
neutral middle to another - and then the palette itself, each entry shown as the
gradient it draws.

The preview is the real thing: a swatch is painted exactly as a cell and the legend
are, on the ``Base`` background with the square-root alpha ramp of
:mod:`app.views.heat`, so what the list shows is what the tables will look like.
Nothing is applied until *OK*: a cancelled dialog leaves every tab as it was.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from .heat import (
    DEFAULT_PALETTE,
    DIVERGING,
    HEAT_MAXIMUM_ALPHA,
    SEQUENTIAL,
    HeatPalette,
    find_palette,
    palette_colour,
    palettes_for,
)

#: Size of the gradient drawn in front of a palette's name, in pixels.
SWATCH_WIDTH = 132
SWATCH_HEIGHT = 16

_HELP_TYPE = (
    "Sequential scales grow along one hue family, from light to strong. "
    "Diverging scales run from one contrast colour through a neutral middle to "
    "another, which reads best when low and high values matter equally."
)
_HELP_PALETTE = (
    "The colours the heat maps are tinted with. The preview is drawn on the "
    "table's own background with the same square-root ramp, so it shows exactly "
    "how strongly a share will look."
)
_HELP_NOTE = (
    "The palette applies to every heat map of the application - the exceedance "
    "table, the Hs / Tp table and both tables of the Downtime tab, whose monthly "
    "analysis carries one ramp per column."
)


def palette_swatch(
    palette: HeatPalette,
    width: int = SWATCH_WIDTH,
    height: int = SWATCH_HEIGHT,
    base: QColor | None = None,
) -> QPixmap:
    """Gradient of ``palette`` painted as a cell is: over ``Base``, alpha ramp and all.

    One column per pixel keeps the swatch exact at any width, and the untinted left
    end is the background of an empty cell rather than white - the list then shows
    what the table will show instead of an idealised gradient.
    """
    pixmap = QPixmap(max(1, int(width)), max(1, int(height)))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    background = QColor(base) if base is not None else QColor("#ffffff")
    painter.fillRect(QRect(0, 0, pixmap.width(), pixmap.height()), background)
    span = max(pixmap.width() - 1, 1)
    for offset in range(pixmap.width()):
        fraction = offset / span
        alpha = round(fraction * HEAT_MAXIMUM_ALPHA)
        if alpha <= 0:
            continue
        colour = palette_colour(palette, fraction)
        colour.setAlpha(alpha)
        painter.fillRect(QRect(offset, 0, 1, pixmap.height()), colour)
    painter.setPen(QColor("#808080"))
    painter.drawRect(QRect(0, 0, pixmap.width() - 1, pixmap.height() - 1))
    painter.end()
    return pixmap


class HeatmapColorsDialog(QDialog):
    """Choose the type of heat map scale and the palette it is drawn with."""

    def __init__(self, parent=None, palette: HeatPalette | None = None) -> None:
        """``palette`` is what the tables use now; the default is the blue ramp."""
        super().__init__(parent)
        self._source = palette or DEFAULT_PALETTE
        self.setWindowTitle("Heatmap Colors")
        self.setModal(True)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.form = form  # the rows, and their labels, for the tooltips below
        self.type_combo = QComboBox()
        self.type_combo.addItem("Sequential", SEQUENTIAL)
        self.type_combo.addItem("Diverging", DIVERGING)
        self.type_combo.setToolTip(_HELP_TYPE)
        form.addRow("Heatmap type:", self.type_combo)
        type_label = form.labelForField(self.type_combo)
        if type_label is not None:  # the label explains the field too
            type_label.setToolTip(_HELP_TYPE)
        layout.addLayout(form)

        self.palette_list = QListWidget()
        self.palette_list.setIconSize(QSize(SWATCH_WIDTH, SWATCH_HEIGHT))
        self.palette_list.setToolTip(_HELP_PALETTE)
        layout.addWidget(self.palette_list)

        self.note_label = QLabel(
            "The palette applies to every heat map of the application."
        )
        self.note_label.setWordWrap(True)
        self.note_label.setToolTip(_HELP_NOTE)
        layout.addWidget(self.note_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # The type decides which palettes are proposed: the list is refilled on
        # every switch, and the entry chosen per type is remembered, so going back
        # and forth between the two types loses nothing.
        self._remembered: dict[str, str] = {}
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        self._select_kind(self._source.kind, self._source.key)

    @property
    def source_palette(self) -> HeatPalette:
        """The palette the dialog was opened on."""
        return self._source

    def _on_type_changed(self, *_args) -> None:
        """Refill the list for the type now chosen, back on its last entry."""
        kind = self.type_combo.currentData()
        current = self.selected_palette()
        self._remembered[current.kind] = current.key
        self._fill(kind, self._remembered.get(kind))

    def _select_kind(self, kind: str, key: str | None) -> None:
        """Show ``kind`` in the combo and mark ``key`` in its list."""
        index = self.type_combo.findData(kind)
        self.type_combo.blockSignals(True)
        self.type_combo.setCurrentIndex(max(index, 0))
        self.type_combo.blockSignals(False)
        self._fill(self.type_combo.currentData(), key)

    def _fill(self, kind: str, key: str | None = None) -> None:
        """Replace the list with the palettes of ``kind``, selecting ``key``."""
        self.palette_list.blockSignals(True)
        self.palette_list.clear()
        chosen_row = 0
        for row, palette in enumerate(palettes_for(kind)):
            item = QListWidgetItem(QIcon(self._swatch(palette)), palette.name)
            item.setData(Qt.ItemDataRole.UserRole, palette.key)
            item.setToolTip(
                f"{palette.name} - {len(palette.stops)} colour stop(s), {palette.kind}."
            )
            self.palette_list.addItem(item)
            if key is not None and palette.key == key:
                chosen_row = row
        self.palette_list.setCurrentRow(chosen_row)
        self.palette_list.blockSignals(False)

    def _swatch(self, palette: HeatPalette) -> QPixmap:
        """``palette`` drawn on the background of this dialog's table cells."""
        return palette_swatch(
            palette, base=self.palette().color(QPalette.ColorRole.Base)
        )

    def selected_palette(self) -> HeatPalette:
        """The palette the list shows selected (the first of its type by default)."""
        item = self.palette_list.currentItem()
        palette = find_palette(item.data(Qt.ItemDataRole.UserRole)) if item else None
        if palette is not None:
            return palette
        return palettes_for(self.type_combo.currentData())[0]
