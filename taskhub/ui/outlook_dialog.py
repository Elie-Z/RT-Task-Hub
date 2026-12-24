"""Putting coaching sessions and events in the Outlook calendar."""

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QTime, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTimeEdit,
    QWidget,
)

from taskhub.core.outlook import new_event_link
from taskhub.ui.formatting import format_date
from taskhub.ui.forms import FormLayout, button_row, dialog_layout

_DURATIONS = (15, 30, 45, 60, 90)
_HELP = (
    "Outlook opens in your browser with the title and time filled in. Nothing is added "
    "until you choose Save there.\n\n"
    "If you keep coaching in a calendar of its own, choose that calendar before saving. "
    "When the event comes back with the next sync, it is linked to this card."
)


def open_outlook(parent: QWidget, link: str) -> None:
    if not QDesktopServices.openUrl(QUrl(link, QUrl.ParsingMode.StrictMode)):
        QMessageBox.warning(
            parent, "Add to Outlook", "Windows could not open Outlook in your browser."
        )


class OutlookDialog(QDialog):
    """Asks for the time, which a card does not have. The caller opens the link."""

    def __init__(self, parent: QWidget, title: str, day: date, today: date) -> None:
        super().__init__(parent)
        self._title = title
        self._day = day
        self.setWindowTitle("Add to Outlook")
        self.setMinimumWidth(520)

        self.start = QTimeEdit(QTime(9, 0))
        self.start.setDisplayFormat("HH:mm")
        self.duration = QComboBox()
        for minutes in _DURATIONS:
            self.duration.addItem(f"{minutes} minutes", minutes)
        self.duration.setCurrentIndex(_DURATIONS.index(30))
        help_text = QLabel(_HELP, objectName="secondary")
        help_text.setWordWrap(True)
        form = FormLayout()
        form.add_row(("&Start", self.start), ("&Duration", self.duration))

        self.open_button = QPushButton("Open Outlook", objectName="primary")
        self.open_button.setDefault(True)
        self.open_button.clicked.connect(self.accept)
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)
        layout = dialog_layout(self, "calendar", f"{title}, {format_date(day, today)}")
        layout.addLayout(form)
        layout.addWidget(help_text)
        layout.addLayout(button_row((), (cancel_button, self.open_button)))

    def link(self) -> str:
        start_time = self.start.time()
        start = datetime.combine(self._day, time(start_time.hour(), start_time.minute()))
        return new_event_link(
            self._title, start, start + timedelta(minutes=self.duration.currentData())
        )
