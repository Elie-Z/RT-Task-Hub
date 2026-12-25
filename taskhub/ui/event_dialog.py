"""Form for creating or editing a calendar event."""

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QWidget,
)

from taskhub.core.events import CalendarEvent
from taskhub.ui.forms import FormLayout, button_row, delete_button, dialog_layout, with_calendar

REMINDER_CHOICES = (
    ("No reminder", None),
    ("At the start", 0),
    ("5 minutes before", 5),
    ("15 minutes before", 15),
    ("30 minutes before", 30),
    ("1 hour before", 60),
    ("1 day before", 24 * 60),
)


class EventDialog(QDialog):
    """Collects event details. The caller saves them.

    After exec(), check `delete_confirmed` first, then use `value()` if the
    dialog was accepted. `outlook_requested` tells whether to open Outlook after saving.
    """

    def __init__(
        self,
        parent: QWidget,
        day: date,
        event: CalendarEvent | None = None,
        in_calendar: bool = False,
        start: time = time(9),
    ) -> None:
        super().__init__(parent)
        self.delete_confirmed = False
        self.outlook_requested = False
        self._in_calendar = in_calendar  # already in one of the synced calendars
        self.setWindowTitle("Edit event" if event else "New event")
        self.setMinimumWidth(540)

        self.title = QLineEdit()
        self.all_day = QCheckBox("All day")
        self.start = with_calendar(QDateTimeEdit())
        self.end = with_calendar(QDateTimeEdit())
        self.reminder = create_reminder_choice()
        self.help = QLabel(objectName="secondary")
        self.help.setWordWrap(True)
        self.notes = QPlainTextEdit()
        self.notes.setTabChangesFocus(True)
        self.notes.setFixedHeight(80)

        self.save_button = QPushButton(
            "Save changes" if event else "Add event", objectName="primary"
        )
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        self.outlook_button = QPushButton("Save and open Outlook")
        self.outlook_button.setAutoDefault(False)
        self.outlook_button.setToolTip(
            "Already in your calendar"
            if in_calendar
            else "Opens Outlook in your browser with the title and time filled in.\n"
            "It is added to Outlook when you choose Save there. Notes are not sent."
        )
        self.outlook_button.clicked.connect(self._request_outlook)
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)

        form = FormLayout()
        form.add_row(("&Title", self.title))
        form.add_row(("&Starts", self.start), ("&Ends", self.end))
        form.add_row(("", self.all_day))
        form.add_row(("&Reminder", self.reminder))
        form.add_row(("", self.help))
        form.add_row(("&Notes", self.notes))

        left = ()
        if event:
            left = (delete_button("Delete event…"),)
            left[0].clicked.connect(self._confirm_delete)

        layout = dialog_layout(self, "calendar")
        layout.addLayout(form)
        layout.addLayout(button_row(left, (cancel_button, self.outlook_button, self.save_button)))

        if event:
            self._load(event)
        else:
            starts_at = datetime.combine(day, start)
            self.start.setDateTime(QDateTime(starts_at))
            self.end.setDateTime(QDateTime(starts_at + timedelta(minutes=30)))
            self.reminder.setCurrentIndex(self.reminder.findData(15))

        self._last_start = self.start.dateTime()
        self.title.textChanged.connect(self._update_controls)
        self.all_day.toggled.connect(self._update_controls)
        self.start.dateTimeChanged.connect(self._move_end_with_start)
        self.end.dateTimeChanged.connect(self._update_controls)
        self._update_controls()

    def value(self) -> CalendarEvent:
        start = self.start.dateTime().toPython().replace(second=0, microsecond=0)
        end = self.end.dateTime().toPython().replace(second=0, microsecond=0)
        if self.all_day.isChecked():
            # The form shows the last day; the stored end is the midnight after it.
            start = datetime.combine(start.date(), time())
            end = datetime.combine(end.date() + timedelta(days=1), time())
        return CalendarEvent(
            title=self.title.text().strip(),
            start=start,
            end=end,
            all_day=self.all_day.isChecked(),
            notes=self.notes.toPlainText().strip() or None,
            reminder_minutes=self.reminder.currentData(),
        )

    def _load(self, event: CalendarEvent) -> None:
        self.title.setText(event.title)
        self.all_day.setChecked(event.all_day)
        start, end = event.start, event.end
        if event.all_day:
            # Sensible times in case the user turns "All day" off.
            start = datetime.combine(start.date(), time(9))
            end = datetime.combine(event.last_day, time(9, 30))
        self.start.setDateTime(QDateTime(start))
        self.end.setDateTime(QDateTime(end))
        self.reminder.setCurrentIndex(self.reminder.findData(event.reminder_minutes))
        self.notes.setPlainText(event.notes or "")

    def _move_end_with_start(self, start: QDateTime) -> None:
        """Keep the event's length when its start changes."""
        self.end.setDateTime(self.end.dateTime().addSecs(self._last_start.secsTo(start)))
        self._last_start = start
        self._update_controls()

    def _update_controls(self) -> None:
        all_day = self.all_day.isChecked()
        for field in (self.start, self.end):
            field.setDisplayFormat("ddd d MMM yyyy" if all_day else "ddd d MMM yyyy  HH:mm")

        value = self.value()
        if value.end < value.start or (all_day and value.end == value.start):
            self.help.setText("The end must not be before the start.")
            valid = False
        else:
            self.help.setText("Reminders for all-day events count from 9:00." if all_day else "")
            valid = True
        self.help.setVisible(bool(self.help.text()))
        can_save = valid and bool(value.title)
        self.save_button.setEnabled(can_save)
        self.outlook_button.setEnabled(can_save and not self._in_calendar)

    def _request_outlook(self) -> None:
        self.outlook_requested = True
        self.accept()

    def _confirm_delete(self) -> None:
        answer = QMessageBox.question(
            self,
            "Delete event",
            "Delete this event? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_confirmed = True
            self.reject()


def create_reminder_choice() -> QComboBox:
    combo = QComboBox()
    for label, minutes in REMINDER_CHOICES:
        combo.addItem(label, minutes)
    return combo
