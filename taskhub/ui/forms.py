"""The shared layout of forms and other dialogs."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QCheckBox,
    QDateTimeEdit,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.ui.icons import icon
from taskhub.ui.theme import CORAL, MUTED, YELLOW
from taskhub.ui.widgets import icon_chip


class FormLayout(QGridLayout):
    """Rows of one or two fields, each below its label."""

    def __init__(self) -> None:
        super().__init__()
        self.setHorizontalSpacing(14)
        self.setVerticalSpacing(5)
        self.setColumnStretch(0, 1)
        self.setColumnStretch(1, 1)
        self._next_row = 0

    def add_row(self, *fields: tuple[str, QWidget | QLayout]) -> None:
        """Add fields as (label, field). A lone field takes the whole width.

        "&" in a label marks the letter that moves to the field together with Alt.
        """
        span = 2 if len(fields) == 1 else 1
        if self._next_row:
            self.setRowMinimumHeight(self._next_row, 4)
            self._next_row += 1
        for column, (text, field) in enumerate(fields):
            if text:
                label = QLabel(text, objectName="fieldLabel")
                if isinstance(field, QWidget):
                    label.setBuddy(field)
                self.addWidget(label, self._next_row, column, 1, span)
            if isinstance(field, QWidget):
                self.addWidget(field, self._next_row + 1, column, 1, span)
            else:
                self.addLayout(field, self._next_row + 1, column, 1, span)
        self._next_row += 2


def dialog_layout(dialog: QDialog, icon_name: str, subtitle: str = "") -> QVBoxLayout:
    """Give a dialog its heading, which repeats its title, and return its layout."""
    titles = QVBoxLayout()
    titles.setSpacing(1)
    titles.addWidget(QLabel(dialog.windowTitle(), objectName="dialogTitle"))
    if subtitle:
        text = QLabel(subtitle, objectName="secondary")
        text.setWordWrap(True)
        titles.addWidget(text)
    heading = QHBoxLayout()
    heading.setSpacing(13)
    heading.addWidget(icon_chip(icon_name, YELLOW, 42), alignment=Qt.AlignmentFlag.AlignTop)
    heading.addLayout(titles, stretch=1)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 22, 24, 20)
    layout.setSpacing(18)
    layout.addLayout(heading)
    return layout


def button_row(left: tuple[QPushButton, ...], right: tuple[QPushButton, ...]) -> QHBoxLayout:
    row = QHBoxLayout()
    for each in left:
        row.addWidget(each)
    row.addStretch()
    for each in right:
        row.addWidget(each)
    return row


def delete_button(text: str) -> QPushButton:
    result = QPushButton(f" {text}", objectName="danger")
    result.setIcon(icon("trash", CORAL))
    result.setAutoDefault(False)
    return result


def with_calendar[DateField: QDateTimeEdit](field: DateField) -> DateField:
    """Let the user pick the date from a calendar that matches the theme."""
    field.setCalendarPopup(True)
    calendar = field.calendarWidget()
    calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
    calendar.setMinimumWidth(290)
    weekend = QTextCharFormat()  # red by default, which looks like an error
    weekend.setForeground(QColor(MUTED))
    for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
        calendar.setWeekdayTextFormat(day, weekend)
    return field


def optional(box: QCheckBox, field: QWidget) -> QHBoxLayout:
    """Put the check box that turns a field on in front of it."""
    row = QHBoxLayout()
    row.setSpacing(10)
    row.addWidget(box)
    row.addWidget(field, stretch=1)
    return row
