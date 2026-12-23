"""Week calendar on the dashboard: events, time off and due dates, day by day."""

from datetime import date, timedelta

from PySide6.QtCore import QLocale, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.escalations import Escalation
from taskhub.core.events import CalendarEvent, start_of_week
from taskhub.core.models import Status, Task
from taskhub.core.team import PtoRequest
from taskhub.ui.formatting import event_time_on, format_date


class WeekView(QFrame):
    """Shows one week and reports what the user wants to do with it."""

    week_changed = Signal()
    add_requested = Signal(date)
    event_requested = Signal(object)  # CalendarEvent
    task_requested = Signal(int)  # task ID
    pto_requested = Signal(object)  # PtoRequest
    escalation_requested = Signal(object)  # Escalation
    calendars_requested = Signal()

    def __init__(self, today: date) -> None:
        super().__init__(objectName="panel")
        # Qt counts weekdays from 1 and Python from 0, both starting on Monday.
        self._first_weekday = QLocale.system().firstDayOfWeek().value - 1
        self._today = today
        self.go_to(today)

        self.heading = QLabel(objectName="sectionTitle")
        previous_button = QPushButton("‹", objectName="arrow")
        previous_button.setToolTip("Previous week")
        previous_button.setAccessibleName("Previous week")
        previous_button.clicked.connect(lambda: self._move(-7))
        next_button = QPushButton("›", objectName="arrow")
        next_button.setToolTip("Next week")
        next_button.setAccessibleName("Next week")
        next_button.clicked.connect(lambda: self._move(7))
        self.this_week_button = QPushButton("This week")
        self.this_week_button.clicked.connect(self.show_this_week)
        calendars_button = QPushButton("Sync calendars…")
        calendars_button.clicked.connect(self.calendars_requested)
        self.add_button = QPushButton("Add event")
        self.add_button.clicked.connect(self._add_on_best_day)

        controls = QHBoxLayout()
        controls.addWidget(self.heading)
        controls.addSpacing(8)
        for button in (previous_button, self.this_week_button, next_button):
            controls.addWidget(button)
        controls.addStretch()
        controls.addWidget(calendars_button)
        controls.addWidget(self.add_button)

        self.sync_status = QLabel(objectName="secondary")
        self.sync_status.setTextFormat(Qt.TextFormat.PlainText)
        self.sync_status.setWordWrap(True)

        self._days = QWidget()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 14, 18, 16)
        self._layout.setSpacing(12)
        self._layout.addLayout(controls)
        self._layout.addWidget(self._days)
        self._layout.addWidget(self.sync_status)

    @property
    def last_day(self) -> date:
        return self.first_day + timedelta(days=6)

    def show_week(
        self,
        events: list[CalendarEvent],
        time_off: list[PtoRequest],
        tasks: list[Task],
        escalations: list[Escalation],
        today: date,
    ) -> None:
        self._today = today
        self.heading.setText(
            f"{format_date(self.first_day, today)} – {format_date(self.last_day, today)}"
        )
        self.this_week_button.setEnabled(not self.first_day <= today <= self.last_day)

        days = QWidget()
        layout = QHBoxLayout(days)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for offset in range(7):
            day = self.first_day + timedelta(days=offset)
            layout.addWidget(self._create_day(day, events, time_off, tasks, escalations), stretch=1)
        self._layout.replaceWidget(self._days, days)
        self._days.hide()
        self._days.deleteLater()
        self._days = days

    def show_sync_status(self, text: str) -> None:
        self.sync_status.setText(text)
        self.sync_status.setVisible(bool(text))

    def go_to(self, day: date) -> None:
        """Choose the week containing `day`. Call `show_week` to display it."""
        self.first_day = start_of_week(day, self._first_weekday)

    def show_this_week(self) -> None:
        self.go_to(self._today)
        self.week_changed.emit()

    def _move(self, days: int) -> None:
        self.first_day += timedelta(days=days)
        self.week_changed.emit()

    def _add_on_best_day(self) -> None:
        is_this_week = self.first_day <= self._today <= self.last_day
        self.add_requested.emit(self._today if is_this_week else self.first_day)

    def _create_day(
        self,
        day: date,
        events: list[CalendarEvent],
        time_off: list[PtoRequest],
        tasks: list[Task],
        escalations: list[Escalation],
    ) -> QFrame:
        frame = QFrame(objectName="day")
        frame.setProperty("today", day == self._today)
        # Equal widths, however long the titles inside are.
        frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        frame.setMinimumWidth(88)
        frame.setMinimumHeight(170)

        name = QLabel(f"{day:%a} {day.day}", objectName="dayName")
        if day == self._today:
            name.setToolTip("Today")
        add_button = QToolButton(objectName="addOnDay")
        add_button.setText("+")
        add_button.setToolTip(f"Add an event on {day:%A}")
        add_button.setAccessibleName(f"Add an event on {day:%A} {format_date(day, self._today)}")
        add_button.clicked.connect(lambda: self.add_requested.emit(day))
        header = QHBoxLayout()
        header.addWidget(name)
        header.addStretch()
        header.addWidget(add_button)

        layout = QVBoxLayout(frame)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        layout.addLayout(header)
        for event in events:
            if event.occurs_on(day):
                kind = "event" if event.is_editable else "external"
                item = _Item(event.title, event_time_on(event, day), kind)
                self._forward(item, lambda event=event: self.event_requested.emit(event))
                layout.addWidget(item)
        for request in time_off:
            if request.occurs_on(day):
                item = _Item(request.member.name, "On PTO", "pto")
                self._forward(item, lambda request=request: self.pto_requested.emit(request))
                layout.addWidget(item)
        for task in tasks:
            if task.due_date == day:
                overdue = task.is_overdue(self._today)
                if task.status == Status.COMPLETED:
                    detail = "Task completed"
                else:
                    detail = "Task overdue" if overdue else "Task due"
                item = _Item(task.title, detail, "overdue" if overdue else "task")
                self._forward(item, lambda task_id=task.id: self.task_requested.emit(task_id))
                layout.addWidget(item)
        for escalation in escalations:
            if escalation.due_date == day and not escalation.is_resolved:
                overdue = escalation.is_overdue(self._today)
                item = _Item(
                    f"{escalation.client}: {escalation.next_step or escalation.issue}",
                    "Escalation overdue" if overdue else "Escalation due",
                    "overdue" if overdue else "task",
                )
                self._forward(
                    item,
                    lambda escalation=escalation: self.escalation_requested.emit(escalation),
                )
                layout.addWidget(item)
        layout.addStretch()
        return frame

    @staticmethod
    def _forward(item: "_Item", action) -> None:
        # Queued, because handling the click can delete the item that was clicked.
        item.activated.connect(action, Qt.ConnectionType.QueuedConnection)


class _Item(QFrame):
    """One event or task. Click or press Enter to open it."""

    activated = Signal()

    def __init__(self, title: str, detail: str, kind: str) -> None:
        super().__init__(objectName="item")
        self.title = title
        self.detail = detail
        self.setProperty("kind", kind)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{title}, {detail}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 4, 5, 5)
        layout.setSpacing(0)
        for text, name in ((detail, "itemDetail"), (title, "itemTitle")):
            label = QLabel(text, objectName=name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)

    def mousePressEvent(self, event) -> None:
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        released_inside = self.rect().contains(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and released_inside:
            self.activated.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.activated.emit()
        else:
            super().keyPressEvent(event)
