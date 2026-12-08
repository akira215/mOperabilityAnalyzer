"""The two period controls of the exceedance tab: a day of the year, never a year.

The exceedance table covers a period of the year - *Begin* to *End* - and each end is
a **day of the year**: a month and a day, no year, because the analysis mixes the
same days of every year of the record. A calendar that offered a year would be a lie,
so this module builds one that cannot: ``QCalendarWidget`` writes its year only in the
navigation bar, which is hidden here, and a bold month name with two buttons steps
through the months instead - wrapping December to January, since there is no year to
run into. The grid is drawn for :data:`PERIOD_YEAR`, a leap year, so 29 February can
be picked like any other day.

:class:`MonthDayField` is what the tab shows: a tool button reading ``1 Jan`` that
opens :class:`MonthDayPopup` under itself. The popup is a ``Qt.Popup`` window, so Qt
closes it again on Escape and on a click outside; picking a day sets the button,
closes the popup and emits :attr:`MonthDayField.monthDayChanged`.
:class:`PeriodFields` is the pair both analysis tabs show - *Begin* and *End* side by
side, kept in order - so the two tabs cannot drift apart in look or in rule. Nothing
here knows about a series, a step or a table.
"""
from __future__ import annotations

from PySide6.QtCore import QDate, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCalendarWidget,
    QDialog,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..analysis.exceedance import (
    FULL_YEAR_BEGIN,
    FULL_YEAR_END,
    MONTH_NAMES,
    DayOfYear,
    checked_period,
    day_key,
    day_label,
)

#: Year the day grid is drawn for. A leap year, so February holds the 29th that the
#: record of a leap year carries too; the year itself is never shown or selectable.
PERIOD_YEAR = 2000

#: Month names on the button, three letters each so both fields fit beside the step.
SHORT_MONTH_NAMES: tuple[str, ...] = tuple(name[:3] for name in MONTH_NAMES)


def day_text(day: DayOfYear) -> str:
    """``"1 Jan"`` - a day of the year as the field's button prints it."""
    return f"{day[1]} {SHORT_MONTH_NAMES[day[0] - 1]}"


class MonthDayCalendar(QCalendarWidget):
    """A month grid with no year in it: only a month and a day can be picked.

    The navigation bar - the one place Qt prints a year - is hidden and the page is
    pinned to :data:`PERIOD_YEAR`; the months are turned by
    :meth:`~MonthDayCalendar.show_month`, and :meth:`shown_month` says which one is
    on screen. A page the keyboard pushed into another year (``PageDown`` in
    December) is turned straight back, so the grid always describes the same year's
    month lengths.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._month = FULL_YEAR_BEGIN[0]
        self.setNavigationBarVisible(False)
        self.setVerticalHeaderFormat(
            QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader
        )
        self.setHorizontalHeaderFormat(
            QCalendarWidget.HorizontalHeaderFormat.SingleLetterDayNames
        )
        self.setGridVisible(True)
        self.setSelectedDate(QDate(PERIOD_YEAR, *FULL_YEAR_BEGIN))
        self.currentPageChanged.connect(self._on_page_changed)

    def month_day(self) -> DayOfYear:
        """The day selected in the grid: ``(month, day)``, never a year."""
        chosen = self.selectedDate()
        return chosen.month(), chosen.day()

    def set_month_day(self, day: DayOfYear) -> None:
        """Select ``(month, day)`` and turn the grid to that month."""
        # One day is a period of one day, so the period check is the one to use.
        month, number = checked_period(day, day)[0]
        self.setSelectedDate(QDate(PERIOD_YEAR, month, number))
        self.show_month(month)

    def shown_month(self) -> int:
        """Month the grid is turned to (1 - 12), whether or not it holds the day."""
        return self._month

    def show_month(self, month: int) -> None:
        """Turn the grid to ``month`` of :data:`PERIOD_YEAR` (December -> January is
        what the caller wraps)."""
        self.setCurrentPage(PERIOD_YEAR, int(month))

    def _on_page_changed(self, year: int, month: int) -> None:
        """Follow the page, and refuse to leave the reference year while doing it."""
        self._month = month
        if year != PERIOD_YEAR:
            self.setCurrentPage(PERIOD_YEAR, month)


class MonthDayPopup(QDialog):
    """The yearless calendar under a field, with a month header of its own.

    A ``Qt.Popup`` window, so Qt closes it on Escape and on a click anywhere else -
    the field keeps no state about whether it is open. The two buttons step whole
    months and wrap around the year (there is no year to leave); clicking a day emits
    :attr:`monthDayChosen` and closes the popup.
    """

    #: Emitted with ``(month, day)`` when a day of the grid is clicked.
    monthDayChosen = Signal(int, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.previous_button = QToolButton(self)
        self.previous_button.setText("Prev")
        self.previous_button.setAutoRaise(True)
        self.previous_button.setToolTip("The month before this one")
        self.previous_button.clicked.connect(lambda: self.step_month(-1))
        self.next_button = QToolButton(self)
        self.next_button.setText("Next")
        self.next_button.setAutoRaise(True)
        self.next_button.setToolTip("The month after this one")
        self.next_button.clicked.connect(lambda: self.step_month(1))
        # The month name stands where Qt's navigation bar (month *and year*) would:
        # a label never prints the year, so the calendar cannot either.
        self.month_label = QLabel(self)
        self.month_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.month_label.font()
        font.setBold(True)
        self.month_label.setFont(font)

        header = QHBoxLayout()
        header.addWidget(self.previous_button)
        header.addWidget(self.month_label, 1)
        header.addWidget(self.next_button)

        self.calendar = MonthDayCalendar(self)
        self.calendar.clicked.connect(self._on_clicked)
        self.calendar.currentPageChanged.connect(self._on_page_changed)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addWidget(self.calendar)
        self._show_month(self.calendar.shown_month())

    def set_month_day(self, day: DayOfYear) -> None:
        """Point the popup at ``(month, day)``: grid, selection and month name."""
        self.calendar.set_month_day(day)
        # A page that did not move emits nothing, so the header is set here too.
        self._show_month(self.calendar.shown_month())

    def step_month(self, delta: int) -> None:
        """Turn ``delta`` months forward or back, wrapping December <-> January."""
        month = (self.calendar.shown_month() - 1 + int(delta)) % len(MONTH_NAMES) + 1
        self.calendar.show_month(month)
        self._show_month(month)

    def _show_month(self, month: int) -> None:
        """Write the month of the grid over it - the one place a month is named."""
        self.month_label.setText(MONTH_NAMES[month - 1])

    def _on_page_changed(self, _year: int, month: int) -> None:
        self._show_month(month)

    def _on_clicked(self, chosen) -> None:
        """A day of the grid was clicked: announce it and go away."""
        self.monthDayChosen.emit(chosen.month(), chosen.day())
        self.close()


class MonthDayField(QToolButton):
    """One end of the period: a button holding a day of the year.

    The button prints the day (``1 Jan``) behind a painted down arrow, and every
    press opens :class:`MonthDayPopup` under it - so a period is picked from a
    calendar that shows no year. :meth:`set_month_day` is the programmatic way in and
    stays silent, which is what lets the tab clamp the two ends without echoing a
    second change back into itself.
    """

    #: Emitted when the user picked another day (never by ``set_month_day``).
    monthDayChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._day: DayOfYear = FULL_YEAR_BEGIN
        self._popup: MonthDayPopup | None = None
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        # A down arrow painted by Qt: the button opens something, it does not act on
        # the table by itself (and nothing has to ship for it).
        self.setArrowType(Qt.ArrowType.DownArrow)
        self.clicked.connect(self.open_popup)
        self._show_day()

    def month_day(self) -> DayOfYear:
        """The day the field holds: ``(month, day)``."""
        return self._day

    def set_month_day(self, day: DayOfYear) -> None:
        """Hold ``(month, day)`` without announcing it (see the class docstring)."""
        # One day is a period of one day, so the period check is the one to use.
        month, number = checked_period(day, day)[0]
        self._day = (month, number)
        self._show_day()
        if self._popup is not None:
            self._popup.set_month_day(self._day)

    def open_popup(self) -> MonthDayPopup:
        """Show the calendar under the field, on the day the field holds."""
        popup = self._popup
        if popup is None:
            # Built once and parented to the field, so the tab owns the one window.
            popup = MonthDayPopup(self)
            popup.monthDayChosen.connect(self._on_day_chosen)
            self._popup = popup
        popup.set_month_day(self._day)
        popup.adjustSize()
        popup.move(self._popup_position(popup.size()))
        popup.show()
        return popup

    def _popup_position(self, popup_size) -> QPoint:
        """``popup_size`` placed under the field and kept on the screen it opens on.

        A field near the bottom of the screen opens its calendar *above* the button
        instead of off the edge, and the rectangle is pushed back into the available
        area on all four sides - the window itself is not moved.
        """
        below = self.mapToGlobal(QPoint(0, self.height()))
        above = self.mapToGlobal(QPoint(0, 0))
        screen = QGuiApplication.screenAt(below) or self.screen()
        x, y = below.x(), below.y()
        if screen is not None:
            area = screen.availableGeometry()
            if y + popup_size.height() > area.bottom() + 1:
                y = above.y() - popup_size.height()
            x = max(area.left(), min(x, area.right() + 1 - popup_size.width()))
            y = max(area.top(), min(y, area.bottom() + 1 - popup_size.height()))
        return QPoint(x, y)

    def _on_day_chosen(self, month: int, day: int) -> None:
        """The popup picked a day: print it and tell the tab."""
        self.set_month_day((month, day))
        self.monthDayChanged.emit()

    def _show_day(self) -> None:
        """Print the day on the button (the tooltip belongs to the tab)."""
        self.setText(day_text(self._day))
        self.setAccessibleName(f"Day of the year: {day_label(self._day)}")


class PeriodFields(QWidget):
    """*Begin* and *End* together: the one period pair both analysis tabs show.

    Two :class:`MonthDayField`s behind their labels, opening on the whole year and
    kept in order: a *Begin* the user pushes past *End* becomes that end, i.e. a
    period of exactly one day rather than one the analysis would refuse.
    :attr:`periodChanged` is emitted once, after that clamp, and is what a tab
    re-reads its table on; :meth:`set_month_day` stays silent for the same reason
    ``MonthDayField.set_month_day`` does - so a caller can restore or clamp a pair
    without a second refresh.
    """

    #: Emitted after the user moved an end (never by a setter).
    periodChanged = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.begin_label = QLabel("Begin:", self)
        self.begin_edit = MonthDayField(self)
        self.begin_edit.set_month_day(FULL_YEAR_BEGIN)
        self.begin_edit.setToolTip(
            "First day of the period: the analysis begins at 00:00:00 of this day, "
            "in every year of the record. Press to pick another day."
        )
        self.begin_edit.setAccessibleName("Begin of the period")
        self.end_label = QLabel("End:", self)
        self.end_edit = MonthDayField(self)
        self.end_edit.set_month_day(FULL_YEAR_END)
        self.end_edit.setToolTip(
            "Last day of the period: the analysis ends at 23:59:59 of this day, in "
            "every year of the record. Press to pick another day."
        )
        self.end_edit.setAccessibleName("End of the period")

        layout = QHBoxLayout(self)
        # No margin of its own: the pair sits inline in a tab's row of controls.
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.begin_label)
        layout.addWidget(self.begin_edit)
        layout.addSpacing(12)
        layout.addWidget(self.end_label)
        layout.addWidget(self.end_edit)

        self.begin_edit.monthDayChanged.connect(self._on_day_changed)
        self.end_edit.monthDayChanged.connect(self._on_day_changed)

    def month_day(self) -> tuple[DayOfYear, DayOfYear]:
        """``(begin, end)`` - the two days the pair holds."""
        return self.begin_edit.month_day(), self.end_edit.month_day()

    def set_month_day(self, begin: DayOfYear, end: DayOfYear) -> None:
        """Hold ``begin`` and ``end`` without announcing it."""
        self.begin_edit.set_month_day(begin)
        self.end_edit.set_month_day(end)

    def _on_day_changed(self) -> None:
        """Keep the two ends in order, then say the period moved - exactly once."""
        begin, end = self.month_day()
        if day_key(*begin) > day_key(*end):
            # A period cannot run backwards: begin becomes the day chosen as the end.
            self.begin_edit.set_month_day(end)  # silent: one signal, not two
        self.periodChanged.emit()

