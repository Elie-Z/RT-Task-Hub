"""Week calendar on the dashboard: events, time off and due dates, day by day."""

from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QLocale, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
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

from taskhub.core.coaching import CoachingSession, SessionStatus
from taskhub.core.escalations import Escalation
from taskhub.core.events import CalendarEvent, start_of_week
from taskhub.core.models import Status, Task
from taskhub.core.team import PtoRequest
from taskhub.ui.formatting import event_time_on, format_date
from taskhub.ui.icons import icon
from taskhub.ui.theme import INK, MUTED, YELLOW
from taskhub.ui.widgets import ClickableFrame, button, plain_label


class WeekView(QFrame):
    """Shows one week and reports what the user wants to do with it."""

    week_changed = Signal()
    add_requested = Signal(date)
    event_requested = Signal(object)  # CalendarEvent
    task_requested = Signal(int)  # task ID
    pto_requested = Signal(object)  # PtoRequest
    escalation_requested = Signal(object)  # Escalation
    coaching_requested = Signal(object)  # CoachingSession
    calendars_requested = Signal()
    sync_requested = Signal()

    def __init__(self, today: date) -> None:
        super().__init__(objectName="panel")
        # Qt counts weekdays from 1 and Python from 0, both starting on Monday.
        self._first_weekday = QLocale.system().firstDayOfWeek().value - 1
        self._today = today
        self._times: dict[int, str] = {}  # of tasks made from a calendar event
        self._starts: dict[int, time] = {}  # the same tasks
        self._now_line: _NowLine | None = None  # only while today has something with a time
        self._timed_today: list[tuple[time, _Item]] = []
        self.go_to(today)

        self.heading = QLabel(objectName="sectionTitle")
        previous_button = button("", "chevron-left", "arrow")
        previous_button.setToolTip("Previous week")
        previous_button.setAccessibleName("Previous week")
        previous_button.clicked.connect(lambda: self._move(-7))
        next_button = button("", "chevron-right", "arrow")
        next_button.setToolTip("Next week")
        next_button.setAccessibleName("Next week")
        next_button.clicked.connect(lambda: self._move(7))
        self.this_week_button = QPushButton("This week")
        self.this_week_button.clicked.connect(self.show_this_week)
        calendars_button = button("Calendars…", "calendar")
        calendars_button.clicked.connect(self.calendars_requested)
        self.refresh_button = button("Refresh", "sync")
        self.refresh_button.setToolTip("Get the latest events now instead of within 15 minutes")
        self.refresh_button.clicked.connect(self.sync_requested)
        self.add_button = button("Add event", "plus")
        self.add_button.clicked.connect(self._add_on_best_day)

        controls = QHBoxLayout()
        controls.addWidget(self.heading)
        controls.addSpacing(8)
        for control in (previous_button, self.this_week_button, next_button):
            controls.addWidget(control)
        controls.addStretch()
        controls.addWidget(self.refresh_button)
        controls.addWidget(calendars_button)
        controls.addWidget(self.add_button)

        self.sync_status = QLabel(objectName="secondary")
        self.sync_status.setTextFormat(Qt.TextFormat.PlainText)
        self.sync_status.setWordWrap(True)

        self._days = QWidget()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 16, 18, 16)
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
        sessions: list[CoachingSession],
        today: date,
    ) -> None:
        """Show these. Each thing is shown once, in its most detailed form.

        So a session stands for its task, and also for the event it was made from.
        """
        self._today = today
        detailed = {e.id for e in escalations} | {s.task_id for s in sessions if s.member}
        days_of_tasks = {task.id: task.due_date for task in tasks}
        self._times = {
            event.task_id: event_time_on(event, event.start.date())
            for event in events
            if event.task_id and days_of_tasks.get(event.task_id) == event.start.date()
        }
        self._starts = {
            event.task_id: event.start.time() for event in events if event.task_id in self._times
        }
        events = [event for event in events if event.task_id not in self._times]
        tasks = [task for task in tasks if task.id not in detailed]
        self.heading.setText(
            f"{format_date(self.first_day, today)} – {format_date(self.last_day, today)}"
        )
        self.this_week_button.setEnabled(not self.first_day <= today <= self.last_day)

        self._now_line, self._timed_today = None, []
        days = QWidget()
        layout = QHBoxLayout(days)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for offset in range(7):
            day = self.first_day + timedelta(days=offset)
            frame = self._create_day(day, events, time_off, tasks, escalations, sessions)
            layout.addWidget(frame, stretch=3 if day == today else 2)
        self._layout.replaceWidget(self._days, days)
        self._days.hide()
        self._days.deleteLater()
        self._days = days

    def update_now(self) -> None:
        """Move the line in today's column to the current time."""
        if self._now_line:
            now = datetime.now().time()
            layout = self._now_line.parentWidget().layout()
            layout.removeWidget(self._now_line)
            passed = [item for start, item in self._timed_today if start <= now]
            if passed:
                layout.insertWidget(layout.indexOf(passed[-1]) + 1, self._now_line)
            else:
                first = self._timed_today[0][1]
                layout.insertWidget(layout.indexOf(first), self._now_line)
            self._now_line.show_time(f"{now:%H:%M}")

    def show_sync_status(self, text: str, is_syncing: bool) -> None:
        """Describe the last sync of each calendar. Without calendars there is no text."""
        self.refresh_button.setVisible(bool(text))
        self.refresh_button.setEnabled(not is_syncing)
        self.refresh_button.setText(" Refreshing…" if is_syncing else " Refresh")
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
        sessions: list[CoachingSession],
    ) -> QFrame:
        frame = QFrame(objectName="day")
        frame.setProperty("today", day == self._today)
        frame.setProperty("past", day < self._today)
        # Equal widths, however long the titles inside are.
        frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        frame.setMinimumWidth(88)
        frame.setMinimumHeight(150)

        is_today = day == self._today
        name = QLabel(f"{day:%a}", objectName="dayName")
        number = QLabel(str(day.day), objectName="dayNumber")
        number.setProperty("today", is_today)
        number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if is_today:
            number.setToolTip("Today")
        add_button = QToolButton(objectName="addOnDay")
        add_button.setIcon(icon("plus", MUTED))
        add_button.setIconSize(QSize(13, 13))
        add_button.setToolTip(f"Add an event on {day:%A}")
        add_button.setAccessibleName(f"Add an event on {day:%A} {format_date(day, self._today)}")
        add_button.clicked.connect(lambda: self.add_requested.emit(day))
        header = QHBoxLayout()
        header.setSpacing(3)
        header.addWidget(name)
        header.addWidget(number)
        header.addStretch()
        header.addWidget(add_button)

        layout = QVBoxLayout(frame)
        layout.setContentsMargins(8, 7, 7, 8)
        layout.setSpacing(6)
        layout.addLayout(header)

        items: list[tuple[time | None, _Item]] = []  # with the time it starts, if it has one
        for event in events:
            if event.occurs_on(day):
                kind = "event" if event.is_editable else "external"
                detail = event_time_on(event, day) + (", done" if event.done else "")
                item = _Item(event.title, detail, kind)
                self._forward(item, lambda event=event: self.event_requested.emit(event))
                started_earlier = event.start.date() < day
                start = time.min if started_earlier else event.start.time()
                items.append((None if event.all_day else start, item))
        for request in time_off:
            if request.occurs_on(day):
                item = _Item(request.member.name, "On PTO", "pto")
                self._forward(item, lambda request=request: self.pto_requested.emit(request))
                items.append((None, item))
        for task in tasks:
            if task.due_date == day:
                overdue = task.is_overdue(self._today)
                if task.status == Status.COMPLETED:
                    detail = "Task completed"
                else:
                    detail = "Task overdue" if overdue else "Task due"
                if times := self._times.get(task.id):
                    detail = f"{times}, {detail.lower()}"
                item = _Item(task.title, detail, "overdue" if overdue else "task")
                self._forward(item, lambda task_id=task.id: self.task_requested.emit(task_id))
                items.append((self._starts.get(task.id), item))
        for escalation in escalations:
            if escalation.due_date == day and not escalation.is_resolved:
                overdue = escalation.is_overdue(self._today)
                title = escalation.next_step or escalation.issue
                item = _Item(
                    f"{escalation.client}: {title}" if escalation.client else title,
                    "Escalation overdue" if overdue else "Escalation due",
                    "overdue" if overdue else "task",
                )
                self._forward(
                    item,
                    lambda escalation=escalation: self.escalation_requested.emit(escalation),
                )
                items.append((None, item))
        for start, item, session in self._coaching_items(day, sessions):
            self._forward(item, lambda session=session: self.coaching_requested.emit(session))
            items.append((start, item))

        # What has a time comes first, in the order of the day.
        timed = sorted((each for each in items if each[0] is not None), key=lambda each: each[0])
        for _, item in timed + [each for each in items if each[0] is None]:
            layout.addWidget(item)
        if is_today and timed:
            self._timed_today = timed
            self._now_line = _NowLine()
            layout.addWidget(self._now_line)
            self.update_now()
        if items:
            layout.addStretch()
        else:
            nothing = QLabel("Nothing planned", objectName="nothing")
            nothing.setAlignment(Qt.AlignmentFlag.AlignCenter)
            nothing.setWordWrap(True)
            layout.addWidget(nothing, stretch=1)
        return frame

    def _coaching_items(
        self, day: date, sessions: list[CoachingSession]
    ) -> list[tuple[time | None, "_Item", CoachingSession]]:
        """Create the day's sessions and the open actions that are due, with their times."""
        items = []
        for session in sessions:
            name = session.member.name if session.member else session.title
            if session.member and session.day == day:
                logged = session.status(self._today) == SessionStatus.LOGGED
                detail = f"{session.type}, logged" if logged else session.type.value
                start = None
                if not session.is_past and (times := self._times.get(session.task_id)):
                    detail = f"{times}, {detail.lower()}"
                    start = self._starts[session.task_id]
                items.append((start, _Item(name, detail, "event"), session))
            for action in session.actions:
                if action.due_date == day and not action.done:
                    overdue = action.is_overdue(self._today)
                    item = _Item(
                        f"{name}: {action.text}",
                        "Action overdue" if overdue else "Action due",
                        "overdue" if overdue else "task",
                    )
                    items.append((None, item, session))
        return items

    @staticmethod
    def _forward(item: "_Item", action) -> None:
        # Queued, because handling the click can delete the item that was clicked.
        item.activated.connect(action, Qt.ConnectionType.QueuedConnection)


class _Item(ClickableFrame):
    """One event, absence, session or thing that is due. Click or press Enter to open it."""

    def __init__(self, title: str, detail: str, kind: str) -> None:
        super().__init__("item")
        self.title = title
        self.detail = detail
        self.setProperty("kind", kind)
        self.setAccessibleName(f"{title}, {detail}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 5, 5, 6)
        layout.setSpacing(1)
        for text, name in ((detail, "itemDetail"), (title, "itemTitle")):
            layout.addWidget(plain_label(text, name, wrap=True))


class _NowLine(QWidget):
    """A line with the current time, between what has started and what is still to come."""

    def __init__(self) -> None:
        super().__init__()
        self._time = ""
        self.setFixedHeight(16)

    def show_time(self, text: str) -> None:
        if text != self._time:
            self._time = text
            self.setAccessibleName(f"Now {text}")
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(0, 7, self.width(), 2, QColor(YELLOW))
        label = QRect(self.width() - 38, 0, 38, 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(YELLOW))
        painter.drawRoundedRect(label, 6, 6)
        painter.setPen(QColor(INK))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, self._time)
