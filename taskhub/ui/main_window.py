"""The application's main window."""

from datetime import date, time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from taskhub import APP_NAME
from taskhub.config import database_path
from taskhub.core.coaching import count_open_coaching
from taskhub.core.events import CalendarEvent
from taskhub.core.models import Section, Status, TrackedWork
from taskhub.core.outlook import new_event_link
from taskhub.core.team import Decision
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.coaching_repository import CoachingRepository
from taskhub.database.engagement_repository import EngagementRepository
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.database.link_repository import LinkRepository
from taskhub.database.session_import import SessionImport
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.board import Board
from taskhub.ui.calendar_sync import CalendarSync
from taskhub.ui.coaching_page import CoachingPage
from taskhub.ui.dashboard import Dashboard
from taskhub.ui.engagement_page import EngagementPage
from taskhub.ui.escalations_page import EscalationsPage
from taskhub.ui.event_dialog import EventDialog
from taskhub.ui.formatting import describe_sync, event_time_on, format_date
from taskhub.ui.icons import icon
from taskhub.ui.links_page import LinksPage
from taskhub.ui.meetings_page import MeetingsPage
from taskhub.ui.motion import change_page
from taskhub.ui.outlook_dialog import open_outlook
from taskhub.ui.reminders import ReminderBar
from taskhub.ui.settings_page import SettingsPage
from taskhub.ui.sidebar import Sidebar
from taskhub.ui.task_dialog import TaskDialog
from taskhub.ui.team_page import TeamPage
from taskhub.ui.theme import CREAM, GROUND, INK
from taskhub.ui.widgets import button

_DAY_CHECK_INTERVAL_MS = 60_000
_RETRY_INTERVAL_MS = 1000
_COMPACT_BELOW = 1040  # the window width at which the sidebar shrinks to icons


class MainWindow(QMainWindow):
    """Hosts the pages and carries out what the user asks for on them."""

    def __init__(
        self,
        tasks: TaskRepository,
        categories: CategoryRepository,
        calendars: CalendarRepository,
        team: TeamRepository,
        coaching: CoachingRepository,
        escalations: EscalationRepository,
        engagement: EngagementRepository,
        links: LinkRepository,
        session_import: SessionImport,
    ) -> None:
        super().__init__()
        self._tasks = tasks
        self._categories = categories
        self._calendars = calendars
        self._team = team
        self._coaching = coaching
        self._escalations = escalations
        self._session_import = session_import
        self._today = date.today()
        self.setWindowTitle(APP_NAME)
        self.resize(1220, 800)

        self.calendar_sync = CalendarSync(calendars, self)
        self.calendar_sync.updated.connect(self.refresh_week)
        self.calendar_sync.synced.connect(self._remember_synced)
        self._synced: set[int] = set()  # calendars whose events are yet to be imported
        self._import_timer = QTimer(self)
        self._import_timer.setSingleShot(True)
        self._import_timer.timeout.connect(self._import_sessions)
        self.reminders = ReminderBar(calendars, self)

        self.dashboard = Dashboard(self._today)
        self.dashboard.task_requested.connect(self.edit_task)
        self.dashboard.complete_requested.connect(
            lambda task_id: self.move_task(task_id, Status.COMPLETED)
        )
        week = self.dashboard.week
        week.week_changed.connect(self.refresh_week)
        week.add_requested.connect(self.create_event)
        week.event_requested.connect(self.open_event)
        week.task_requested.connect(self.edit_task)
        week.calendars_requested.connect(self.open_settings)
        week.sync_requested.connect(self.calendar_sync.sync_all)
        self.board = Board()
        self.board.open_requested.connect(self.edit_task)
        self.board.move_requested.connect(self.move_task)
        self.meetings_page = MeetingsPage(calendars, tasks, self._today)
        self.meetings_page.changed.connect(self.refresh_week)
        self.meetings_page.add_requested.connect(self.create_event)
        self.meetings_page.edit_requested.connect(self.open_event)
        self.meetings_page.task_requested.connect(self.edit_task)
        self.meetings_page.move_requested.connect(self.move_task)
        self.team_page = TeamPage(team, self._today)
        self.team_page.changed.connect(self.refresh)
        week.pto_requested.connect(self.team_page.open_pto)
        self.coaching_page = CoachingPage(coaching, team, session_import, self._today)
        self.coaching_page.changed.connect(self.refresh)
        week.coaching_requested.connect(self.coaching_page.open)
        self.escalations_page = EscalationsPage(escalations, self._today)
        self.escalations_page.changed.connect(self.refresh)
        week.escalation_requested.connect(self.escalations_page.open)
        self.engagement_page = EngagementPage(engagement, team, self._today)
        self.engagement_page.changed.connect(self.refresh)
        self.links_page = LinksPage(links, self._today)
        self.settings_page = SettingsPage(
            database_path(), categories, calendars, self.calendar_sync
        )
        self.settings_page.categories.changed.connect(self.refresh)
        self.settings_page.calendars.changed.connect(self.refresh_week)

        self.pages = QStackedWidget()
        for page in (
            self.dashboard,
            self.board,
            self.meetings_page,
            self.team_page,
            self.coaching_page,
            self.escalations_page,
            self.engagement_page,
            self.links_page,
            self.settings_page,
        ):
            self.pages.addWidget(page)
        self.sidebar = Sidebar()
        self.sidebar.page_selected.connect(self._show_page)
        self.page_buttons = self.sidebar.page_buttons

        content = QVBoxLayout()
        content.setSpacing(0)
        content.addWidget(self.reminders)
        content.addLayout(self._create_header())
        content.addWidget(self.pages, stretch=1)
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addLayout(content, stretch=1)
        self.setCentralWidget(container)
        container.setFocus()  # otherwise the first page's button starts with a focus frame

        QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self, self.search)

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

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sidebar.set_compact(self.width() < _COMPACT_BELOW)

    def _create_header(self) -> QHBoxLayout:
        self.page_title = QLabel(objectName="pageTitle")
        self.page_subtitle = QLabel(objectName="secondary")
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_subtitle)

        self.new_task_button = button("New task", "plus", "primary")
        self.new_task_button.setShortcut(QKeySequence(QKeySequence.StandardKey.New))
        self.new_task_button.setToolTip("Create a task (Ctrl+N)")
        self.new_task_button.clicked.connect(self.create_task)

        header = QHBoxLayout()
        header.setContentsMargins(24, 20, 24, 16)
        header.addLayout(titles, stretch=1)
        header.addWidget(self.new_task_button)
        return header

    def _show_page(self, index: int) -> None:
        if index != self.pages.currentIndex():
            change_page(self.pages, lambda: self.pages.setCurrentIndex(index), GROUND)
        today = f"{self._today:%A} {self._today.day} {self._today:%B %Y}"
        title, subtitle = (
            ("Dashboard", f"{APP_NAME}  ·  {today}"),
            ("Task board", "Drag a card to change its status, or click it to open it"),
            ("Meetings", "The day's meetings, with notes and what is done"),
            ("Team", "PTO requests and time corrections"),
            ("Coaching", "Check-ins, coaching logs and action plans"),
            ("Escalations", "Client issues and their next steps"),
            ("Engagement", "Activities for the RTs, and who still has to answer"),
            ("Important Links", "Process documents and resources, one click away"),
            ("Settings", "Where your data is, categories and connected calendars"),
        )[index]
        self.page_title.setText(title)
        self.page_subtitle.setText(subtitle)
        # These pages have a main action of their own, and only one should stand out.
        is_main_action = self.pages.widget(index) not in (self.links_page, self.settings_page)
        self.new_task_button.setObjectName("primary" if is_main_action else "")
        self.new_task_button.setIcon(icon("plus", INK if is_main_action else CREAM))
        self.new_task_button.style().polish(self.new_task_button)

    def refresh(self) -> None:
        """Show what is currently stored."""
        tasks = self._tasks.list_tasks()
        categories = self._categories.list_names()
        self.dashboard.show_tasks(tasks, categories, self._today)
        team_work = self._team.count_open_work()
        coaching_work = count_open_coaching(self._coaching.list_all(), self._today)
        escalations = sum(not e.is_resolved for e in self._escalations.list_all())
        self.engagement_page.refresh(self._today)
        follow_ups = self.engagement_page.count_follow_ups()
        open_work = (
            team_work
            | coaching_work
            | {TrackedWork.ESCALATIONS: escalations, TrackedWork.ENGAGEMENT: follow_ups}
        )
        self.board.show_tasks(tasks, categories, open_work, self._today)
        self.sidebar.show_open_work(
            team=sum(team_work.values()),
            coaching=coaching_work[TrackedWork.COACHING_LOGS],
            escalations=escalations,
            engagement=follow_ups,
        )
        self.team_page.refresh(self._today)
        self.coaching_page.refresh(self._today)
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
            self._coaching.list_all(),
            self._today,
        )
        week.show_sync_status(
            "\n".join(
                f"{calendar.name}: {describe_sync(calendar, self._today)}"
                for calendar in self._calendars.list_calendars()
            ),
            self.calendar_sync.is_syncing,
        )
        self.meetings_page.refresh(self._today)
        self.sidebar.show_open_meetings(self.meetings_page.count_open(self._today))

    def _remember_synced(self, calendar_id: int) -> None:
        self._synced.add(calendar_id)
        self._import_timer.start(0)

    def _import_sessions(self) -> None:
        if self._is_busy():
            self._import_timer.start(_RETRY_INTERVAL_MS)
            return
        for calendar_id in self._synced:
            self._session_import.run(calendar_id, self._today)
        self._synced.clear()
        self.refresh()

    def search(self) -> None:
        """Go to the search box of the links page if it is open, or else the board's."""
        if self.pages.currentWidget() is self.links_page:
            self.links_page.search.setFocus()
            self.links_page.search.selectAll()
            return
        self.page_buttons.button(self.pages.indexOf(self.board)).click()
        self.board.filters.search.setFocus()
        self.board.filters.search.selectAll()

    def create_task(self) -> None:
        sections = self._categories.sections()
        dialog = TaskDialog(self, self._categories.list_names(), sections=sections)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            task = self._tasks.add(**dialog.values())
            self.refresh()
            if dialog.details_requested:
                self._open_details(task.id)
        dialog.deleteLater()

    def edit_task(self, task_id: int) -> None:
        dialog = TaskDialog(
            self,
            self._categories.list_names(),
            self._tasks.get(task_id),
            self._tasks.list_completions(task_id),
            self._categories.sections(),
            self._describe_details(task_id),
        )
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._tasks.delete(task_id)
            self.refresh()
        elif accepted:
            self._tasks.update(task_id, **dialog.values())
            self.refresh()
            if dialog.details_requested:
                self._open_details(task_id)
        dialog.deleteLater()

    def _open_details(self, task_id: int) -> None:
        """Open the task in the form of the page its category belongs to."""
        pages = {
            Section.COACHING: self.coaching_page,
            Section.ESCALATIONS: self.escalations_page,
        }
        pages[self._categories.sections()[self._tasks.get(task_id).category]].open_task(task_id)

    def _describe_details(self, task_id: int) -> str:
        """Name what is deleted together with a task, for the question before deleting."""
        text = ""
        if self._coaching.has_details(task_id):
            text += ", with its coaching log and action plan"
        if self._escalations.has_details(task_id):
            text += ", with its escalation details"
        return text

    def move_task(self, task_id: int, status: Status) -> None:
        self._tasks.set_status(task_id, status)
        self.refresh()

    def open_settings(self) -> None:
        self.page_buttons.button(self.pages.indexOf(self.settings_page)).click()

    def create_event(self, day: date, start: time = time(9)) -> None:
        dialog = EventDialog(self, day, start=start)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._calendars.add_event(dialog.value())
            self._after_event_change()
            self._offer_to_outlook(dialog)
        dialog.deleteLater()

    def open_event(self, event: CalendarEvent) -> None:
        if not event.is_editable:
            self._show_external_event(event)
            return
        dialog = EventDialog(
            self, event.start.date(), event, self._calendars.is_in_calendar(event.id)
        )
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._calendars.delete_event(event.id)
            self._after_event_change()
        elif accepted:
            self._calendars.update_event(event.id, dialog.value())
            self._after_event_change()
            self._offer_to_outlook(dialog)
        dialog.deleteLater()

    def _offer_to_outlook(self, dialog: EventDialog) -> None:
        if dialog.outlook_requested:
            event = dialog.value()
            open_outlook(
                self, new_event_link(event.title, event.start, event.end, event.all_day)
            )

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

    @staticmethod
    def _is_busy() -> bool:
        """Whether a dialog or menu is open or a card may be being dragged.

        Refreshing or changing tasks then would replace what the user is working with.
        """
        return bool(
            QApplication.activeModalWidget()
            or QApplication.activePopupWidget()
            or QApplication.mouseButtons() != Qt.MouseButton.NoButton
        )

    def _check_for_new_day(self) -> None:
        if date.today() != self._today and not self._is_busy():
            self._start_day()
        else:
            self.dashboard.week.update_now()

    def _start_day(self) -> None:
        week = self.dashboard.week
        was_current_week = week.first_day <= self._today <= week.last_day
        was_current_day = self.meetings_page.day == self._today
        self._today = date.today()
        if was_current_day:
            self.meetings_page.day = self._today
        if was_current_week:
            week.go_to(self._today)
        self._show_page(self.pages.currentIndex())  # its heading can include the date
        self._tasks.reopen_repeating_tasks(self._today)
        self.links_page.refresh(self._today)
        self.settings_page.calendars.reload()  # its texts can include the date
        self.refresh()
