"""Meetings page: the meeting slots of a day, with notes and completion."""

from datetime import date, time, timedelta

from PySide6.QtCore import QDate, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDateEdit,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.events import MEETING_SLOTS, CalendarEvent
from taskhub.core.models import Status
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.task_repository import TaskRepository
from taskhub.ui.formatting import event_time_on, format_date
from taskhub.ui.forms import FormLayout, button_row, dialog_layout, with_calendar
from taskhub.ui.widgets import ElidedLabel, button, plain_label

_FIRST_START = time(9)
_LAST_START = time(18)  # later than this is no sensible suggestion for a new meeting


class MeetingsPage(QWidget):
    """Shows the timed events of the week calendar for one day, so nothing is entered twice.

    An event that has a card, such as a coaching session, uses the notes and the status of
    the card.
    """

    changed = Signal()
    add_requested = Signal(object, object)  # date and suggested start time
    edit_requested = Signal(object)  # CalendarEvent
    task_requested = Signal(int)  # task ID
    move_requested = Signal(int, object)  # task ID and its new Status

    def __init__(self, calendars: CalendarRepository, tasks: TaskRepository, today: date) -> None:
        super().__init__()
        self._calendars = calendars
        self._tasks = tasks
        self._today = today
        self.day = today

        previous_button = button("", "chevron-left", "arrow")
        previous_button.setToolTip("Previous day")
        previous_button.setAccessibleName("Previous day")
        previous_button.clicked.connect(lambda: self.go_to(self.day - timedelta(days=1)))
        next_button = button("", "chevron-right", "arrow")
        next_button.setToolTip("Next day")
        next_button.setAccessibleName("Next day")
        next_button.clicked.connect(lambda: self.go_to(self.day + timedelta(days=1)))
        self.date = with_calendar(QDateEdit())
        self.date.setDisplayFormat("dddd d MMMM yyyy")
        self.date.setAccessibleName("Day")
        self.date.setMinimumWidth(250)
        self.date.dateChanged.connect(lambda day: self.go_to(day.toPython()))
        self.today_button = QPushButton("Today")
        self.today_button.clicked.connect(lambda: self.go_to(self._today))
        self.summary = QLabel(objectName="secondary")
        self.add_button = button("Add meeting", "plus")
        self.add_button.clicked.connect(self._add)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        for control in (previous_button, self.date, next_button, self.today_button):
            controls.addWidget(control)
        controls.addSpacing(8)
        controls.addWidget(self.summary)
        controls.addStretch()
        controls.addWidget(self.add_button)

        self.slots: list[MeetingSlot] = []
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(controls)
        layout.addWidget(self._scroll, stretch=1)

    def go_to(self, day: date) -> None:
        self.day = day
        self.refresh(self._today)

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        with QSignalBlocker(self.date):
            self.date.setDate(QDate(self.day))
        self.today_button.setEnabled(self.day != today)

        content = QWidget(objectName="scrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.slots = [self._create_slot(event) for event in self._meetings_on(self.day)]
        for slot in self.slots:
            layout.addWidget(slot)
        for _ in range(len(self.slots), MEETING_SLOTS):
            layout.addWidget(self._create_free_slot())
        layout.addStretch()
        position = self._scroll.verticalScrollBar().value()
        self._scroll.setWidget(content)  # deletes the previous content
        self._scroll.verticalScrollBar().setValue(position)

        done = sum(slot.done.isChecked() for slot in self.slots)
        self.summary.setText(f"{done} of {len(self.slots)} done" if self.slots else "No meetings")

    def count_open(self, day: date) -> int:
        """Return how many meetings of a day are not done yet."""
        return sum(not self._is_done(event) for event in self._meetings_on(day))

    def _meetings_on(self, day: date) -> list[CalendarEvent]:
        return [e for e in self._calendars.list_events(day, day) if e.is_meeting_on(day)]

    def _is_done(self, event: CalendarEvent) -> bool:
        if event.task_id:
            return self._tasks.get(event.task_id).status == Status.COMPLETED
        return event.done

    def _create_slot(self, event: CalendarEvent) -> "MeetingSlot":
        notes = self._tasks.get(event.task_id).notes if event.task_id else event.notes
        # An event that is also in a synced calendar is changed there.
        can_edit = event.is_editable and not self._calendars.is_in_calendar(event.id)
        slot = MeetingSlot(event, notes, self._is_done(event), can_edit)
        # Queued, because handling these replaces the slot they come from.
        queued = Qt.ConnectionType.QueuedConnection
        slot.done.toggled.connect(lambda done: self._set_done(event, done), queued)
        slot.edit_button.clicked.connect(lambda: self.edit_requested.emit(event), queued)
        if event.task_id:
            slot.open_button.clicked.connect(
                lambda: self.task_requested.emit(event.task_id), queued
            )
        else:
            slot.open_button.clicked.connect(lambda: self.open_notes(event), queued)
        return slot

    def _create_free_slot(self) -> QFrame:
        frame = QFrame(objectName="freeSlot")
        add_button = button("Add meeting", "plus")
        add_button.clicked.connect(self._add, Qt.ConnectionType.QueuedConnection)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(18, 12, 14, 12)
        layout.addWidget(QLabel("Free slot", objectName="secondary"), stretch=1)
        layout.addWidget(add_button)
        return frame

    def _add(self) -> None:
        """Ask for a new meeting, by default right after the last one."""
        ends = [slot.meeting.end for slot in self.slots if slot.meeting.last_day == self.day]
        start = max(ends).time() if ends else _FIRST_START
        self.add_requested.emit(self.day, start if start <= _LAST_START else _FIRST_START)

    def _set_done(self, event: CalendarEvent, done: bool) -> None:
        if event.task_id:
            self.move_requested.emit(event.task_id, Status.COMPLETED if done else Status.TO_DO)
            return
        self._calendars.save_meeting(event, event.notes, done)
        self.changed.emit()

    def open_notes(self, event: CalendarEvent) -> None:
        dialog = MeetingDialog(self, event, self._today)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            notes = dialog.notes.toPlainText().strip() or None
            if (notes, dialog.completed.isChecked()) != (event.notes, event.done):
                self._calendars.save_meeting(event, notes, dialog.completed.isChecked())
                self.changed.emit()
        dialog.deleteLater()


class MeetingSlot(QFrame):
    """One meeting: when and what, the start of its notes, and whether it is done."""

    def __init__(
        self, event: CalendarEvent, notes: str | None, is_done: bool, can_edit: bool
    ) -> None:
        super().__init__(objectName="panel")
        self.meeting = event  # `event` is a method of every widget
        when = QLabel(event_time_on(event, event.start.date()), objectName="columnTitle")
        when.setFixedWidth(108)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(ElidedLabel(event.title, "rowTitle"))
        source = f"From “{event.calendar}”" if event.calendar else None
        if details := "  ·  ".join(filter(None, (event.location, source))):
            texts.addWidget(ElidedLabel(details, "cardDetail"))
        self.notes = ElidedLabel(" ".join((notes or "No notes yet").split()), "secondary")
        texts.addWidget(self.notes)

        self.open_button = button("Open card" if event.task_id else "Notes…", "edit")
        self.open_button.setAccessibleName(f"{self.open_button.text().strip()} {event.title}")
        self.edit_button = button("Change…", "calendar")
        self.edit_button.setAccessibleName(f"Change {event.title}")
        self.edit_button.setVisible(can_edit)
        self.done = QCheckBox("Done")
        self.done.setAccessibleName(f"{event.title} done")
        self.done.setChecked(is_done)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(10)
        layout.addWidget(when)
        layout.addLayout(texts, stretch=1)
        layout.addWidget(self.edit_button)
        layout.addWidget(self.open_button)
        layout.addSpacing(6)
        layout.addWidget(self.done)


class MeetingDialog(QDialog):
    """Notes of one meeting. The caller saves them."""

    def __init__(self, parent: QWidget, event: CalendarEvent, today: date) -> None:
        super().__init__(parent)
        self.setWindowTitle("Meeting notes")
        self.setMinimumWidth(560)
        day = event.start.date()

        self.notes = QPlainTextEdit(event.notes or "")
        self.notes.setTabChangesFocus(True)
        self.notes.setMinimumHeight(220)
        self.notes.setPlaceholderText("What was discussed, decided and promised")
        self.completed = QCheckBox("Meeting done")
        self.completed.setChecked(event.done)
        save_button = QPushButton("Save", objectName="primary")
        save_button.setDefault(True)
        save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)

        form = FormLayout()
        form.add_row(("&Notes", self.notes))
        layout = dialog_layout(self, "clock")
        layout.addWidget(plain_label(event.title, "rowTitle", wrap=True))
        when = f"{format_date(day, today)}, {event_time_on(event, day)}"
        layout.addWidget(QLabel(when, objectName="secondary"))
        layout.addLayout(form)
        layout.addWidget(self.completed)
        layout.addLayout(button_row((), (cancel_button, save_button)))
        self.notes.setFocus()
