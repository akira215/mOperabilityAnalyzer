"""Pieces shared by the two range tables of the analysis tabs.

The exceedance tab and the Hs-Tp tab both print a band as two bound columns, size
those columns to the text they hold, and close a *total* column with a strong rule.
Keeping that here means the two tables cannot drift apart in look or in the way a
bound is written (``0.25``, never ``0.250000``).
"""
from __future__ import annotations

from PySide6.QtCore import QRect
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QStyledItemDelegate

#: Width of the rule that closes a total column (in pixels).
DIVIDER_WIDTH = 2

#: Limits and arrow-key increment of the step entry fields of both tabs (a zero
#: step would mean nothing, and no table needs a band wider than 100 units).
MINIMUM_STEP = 0.01
MAXIMUM_STEP = 100.0
STEP_INCREMENT = 0.05

#: Breathing room around a bound in its column, and around half of the caption
#: that the header draws over the two bound columns.
BOUND_PADDING = 10

#: Narrowest width a bound column may take.
MIN_BOUND_WIDTH = 34


def format_bound(value: float) -> str:
    """Text of a bound without the zeros of ``0.50`` or ``5.00`` (edges are rounded)."""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text or "0"


class LeftRuleDelegate(QStyledItemDelegate):
    """Draws a strong rule along the left edge of every cell of its column."""

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        painter.fillRect(
            QRect(
                option.rect.left(),
                option.rect.top(),
                DIVIDER_WIDTH,
                option.rect.height(),
            ),
            option.palette.color(QPalette.ColorRole.WindowText),
        )
