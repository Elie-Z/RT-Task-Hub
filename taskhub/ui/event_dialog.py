"""Form for creating or editing a calendar event."""

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.events import CalendarEvent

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
    dialog was accepted.
    """

    def __init__(self, parent: QWidget, day: date, event: CalendarEvent | None = None) -> None:
        super().__init__(parent)
        self.delete_confirmed = False
        self.setWindowTitle("Edit event" if event else "New event")
        self.setMinimumWidth(460)

        self.title = QLineEdit()
        self.all_day = QCheckBox("All day")
        self.start = _date_time_edit()
        self.end = _date_time_edit()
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
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)

        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(16)
        form.addRow("&Title", self.title)
        form.addRow("", self.all_day)
        form.addRow("&Starts", self.start)
        form.addRow("&Ends", self.end)
        form.addRow("&Reminder", self.reminder)
        form.addRow("", self.help)
        form.addRow("&Notes", self.notes)

        buttons = QHBoxLayout()
        if event:
            delete_button = QPushButton("Delete event…", objectName="danger")
            delete_button.setAutoDefault(False)
            delete_button.clicked.connect(self._confirm_delete)
            buttons.addWidget(delete_button)
        buttons.addStretch()
        buttons.addWidget(cancel_button)
        buttons.addWidget(self.save_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(18)
        layout.addLayout(form)
        layout.addLayout(buttons)

        if event:
            self._load(event)
        else:
            start = datetime.combine(day, time(9))
            self.start.setDateTime(QDateTime(start))
            self.end.setDateTime(QDateTime(start + timedelta(minutes=30)))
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
        self.save_button.setEnabled(valid and bool(value.title))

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


def _date_time_edit() -> QDateTimeEdit:
    field = QDateTimeEdit()
    field.setCalendarPopup(True)
    return field
