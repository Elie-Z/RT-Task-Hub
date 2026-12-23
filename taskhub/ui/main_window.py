"""The application's main window."""

from datetime import date

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from taskhub import APP_NAME
from taskhub.core.events import CalendarEvent
from taskhub.core.models import Status, TrackedWork
from taskhub.core.team import Decision
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.board import Board
from taskhub.ui.calendar_sync import CalendarSync
from taskhub.ui.calendars_dialog import CalendarsDialog
from taskhub.ui.category_dialog import CategoryDialog
from taskhub.ui.dashboard import Dashboard
from taskhub.ui.escalations_page import EscalationsPage
from taskhub.ui.event_dialog import EventDialog
from taskhub.ui.formatting import describe_sync, event_time_on, format_date
from taskhub.ui.reminders import ReminderBar
from taskhub.ui.task_dialog import TaskDialog
from taskhub.ui.team_page import TeamPage

_DAY_CHECK_INTERVAL_MS = 60_000


class MainWindow(QMainWindow):
    """Hosts the pages and carries out what the user asks for on them."""

    def __init__(
        self,
        tasks: TaskRepository,
        categories: CategoryRepository,
        calendars: CalendarRepository,
        team: TeamRepository,
        escalations: EscalationRepository,
    ) -> None:
        super().__init__()
        self._tasks = tasks
        self._categories = categories
        self._calendars = calendars
        self._team = team
        self._escalations = escalations
        self._today = date.today()
        self.setWindowTitle(APP_NAME)
        self.resize(1120, 720)

        self.calendar_sync = CalendarSync(calendars, self)
        self.calendar_sync.updated.connect(self.refresh_week)
        self.reminders = ReminderBar(calendars, self)

        self.dashboard = Dashboard(self._today)
        week = self.dashboard.week
        week.week_changed.connect(self.refresh_week)
        week.add_requested.connect(self.create_event)
        week.event_requested.connect(self.open_event)
        week.task_requested.connect(self.edit_task)
        week.calendars_requested.connect(self.manage_calendars)
        self.board = Board()
        self.board.open_requested.connect(self.edit_task)
        self.board.move_requested.connect(self.move_task)
        self.team_page = TeamPage(team, self._today)
        self.team_page.changed.connect(self.refresh)
        week.pto_requested.connect(self.team_page.open_pto)
        self.escalations_page = EscalationsPage(escalations, self._today)
        self.escalations_page.changed.connect(self.refresh)
        week.escalation_requested.connect(self.escalations_page.open)
        self.pages = QStackedWidget()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._create_header())
        layout.addWidget(self.reminders)
        layout.addWidget(self.pages)
        self.setCentralWidget(container)

        QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self, self.search_tasks)

        self._start_day()

        # Keeps overdue and repeating tasks right if the app is left open overnight.
        self._day_timer = QTimer(self)
        self._day_timer.timeout.connect(self._check_for_new_day)
        self._day_timer.start(_DAY_CHECK_INTERVAL_MS)

    def start_background_work(self) -> None:
        """Begin showing reminders and syncing outside calendars."""
        self.reminders.start()
        self.calendar_sync.start()

    def closeEvent(self, event) -> None:
        self.reminders.stop()
        super().closeEvent(event)

    def _create_header(self) -> QWidget:
        header = QWidget(objectName="header")
        header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(24, 0, 24, 0)
        layout.addWidget(QLabel(APP_NAME, objectName="appName"))
        layout.addSpacing(20)

        self.page_buttons = QButtonGroup(self)
        for index, (name, page) in enumerate(
            (
                ("Dashboard", self.dashboard),
                ("Board", self.board),
                ("Team", self.team_page),
                ("Escalations", self.escalations_page),
            )
        ):
            self.pages.addWidget(page)
            button = QPushButton(name, objectName="pageButton")
            button.setCheckable(True)
            self.page_buttons.addButton(button, index)
            layout.addWidget(button)
        self.page_buttons.button(0).setChecked(True)
        self.page_buttons.idClicked.connect(self.pages.setCurrentIndex)
        layout.addStretch()

        categories_button = QPushButton("Categories…")
        categories_button.clicked.connect(self.manage_categories)
        layout.addWidget(categories_button)
        new_task_button = QPushButton("New task", objectName="primary")
        new_task_button.setShortcut(QKeySequence(QKeySequence.StandardKey.New))
        new_task_button.setToolTip("Create a task (Ctrl+N)")
        new_task_button.clicked.connect(self.create_task)
        layout.addWidget(new_task_button)
        return header

    def refresh(self) -> None:
        """Show what is currently stored."""
        tasks = self._tasks.list_tasks()
        categories = self._categories.list_names()
        self.dashboard.show_tasks(tasks, categories, self._today)
        open_work = self._team.count_open_work()
        open_work[TrackedWork.ESCALATIONS] = sum(
            not escalation.is_resolved for escalation in self._escalations.list_all()
        )
        self.board.show_tasks(tasks, categories, open_work, self._today)
        self.team_page.refresh(self._today)
        self.escalations_page.refresh(self._today)
        self.refresh_week()

    def refresh_week(self) -> None:
        week = self.dashboard.week
        events = self._calendars.list_events(week.first_day, week.last_day)
        time_off = [r for r in self._team.list_pto() if r.decision == Decision.APPROVED]
        week.show_week(
            events,
            time_off,
            self._tasks.list_tasks(),
            self._escalations.list_all(),
            self._today,
        )
        week.show_sync_status(
            "\n".join(
                f"{calendar.name}: {describe_sync(calendar, self._today)}"
                for calendar in self._calendars.list_calendars()
            )
        )

    def search_tasks(self) -> None:
        """Go to the board's search box."""
        self.page_buttons.button(self.pages.indexOf(self.board)).click()
        self.board.filters.search.setFocus()
        self.board.filters.search.selectAll()

    def create_task(self) -> None:
        dialog = TaskDialog(self, self._categories.list_names())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._tasks.add(**dialog.values())
            self.refresh()
        dialog.deleteLater()

    def edit_task(self, task_id: int) -> None:
        dialog = TaskDialog(
            self,
            self._categories.list_names(),
            self._tasks.get(task_id),
            self._tasks.list_completions(task_id),
        )
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._tasks.delete(task_id)
            self.refresh()
        elif accepted:
            self._tasks.update(task_id, **dialog.values())
            self.refresh()
        dialog.deleteLater()

    def move_task(self, task_id: int, status: Status) -> None:
        self._tasks.set_status(task_id, status)
        self.refresh()

    def manage_categories(self) -> None:
        dialog = CategoryDialog(self, self._categories)
        dialog.exec()
        self.refresh()
        dialog.deleteLater()

    def create_event(self, day: date) -> None:
        dialog = EventDialog(self, day)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._calendars.add_event(dialog.value())
            self._after_event_change()
        dialog.deleteLater()

    def open_event(self, event: CalendarEvent) -> None:
        if not event.is_editable:
            self._show_external_event(event)
            return
        dialog = EventDialog(self, event.start.date(), event)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._calendars.delete_event(event.id)
            self._after_event_change()
        elif accepted:
            self._calendars.update_event(event.id, dialog.value())
            self._after_event_change()
        dialog.deleteLater()

    def _after_event_change(self) -> None:
        self.refresh_week()
        self.reminders.check()

    def _show_external_event(self, event: CalendarEvent) -> None:
        first_day = event.start.date()
        when = f"{format_date(first_day, self._today)}, {event_time_on(event, first_day)}"
        if event.last_day != first_day:
            when += f" (until {format_date(event.last_day, self._today)})"
        lines = [event.title, "", when]
        if event.location:
            lines.append(event.location)
        lines += ["", f"From “{event.calendar}”. To change it, use that calendar."]
        message = QMessageBox(QMessageBox.Icon.NoIcon, "Event", "\n".join(lines), parent=self)
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.exec()
        message.deleteLater()

    def manage_calendars(self) -> None:
        dialog = CalendarsDialog(self, self._calendars, self.calendar_sync)
        dialog.exec()
        self.refresh_week()
        dialog.deleteLater()

    def _check_for_new_day(self) -> None:
        # Wait while a dialog or menu is open or a card may be being dragged,
        # because refreshing would replace what the user is working with.
        busy = (
            QApplication.activeModalWidget()
            or QApplication.activePopupWidget()
            or QApplication.mouseButtons() != Qt.MouseButton.NoButton
        )
        if date.today() != self._today and not busy:
            self._start_day()

    def _start_day(self) -> None:
        week = self.dashboard.week
        was_current_week = week.first_day <= self._today <= week.last_day
        self._today = date.today()
        if was_current_week:
            week.go_to(self._today)
        self._tasks.reopen_repeating_tasks(self._today)
        self.refresh()
