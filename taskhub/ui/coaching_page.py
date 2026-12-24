"""Coaching page: sessions with RTs and the actions agreed in them."""

from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.coaching import Action, CoachingSession, SessionStatus
from taskhub.core.models import Status
from taskhub.database.coaching_repository import CoachingRepository
from taskhub.database.session_import import SessionImport
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.coaching_dialog import CoachingDialog
from taskhub.ui.formatting import format_date
from taskhub.ui.members_dialog import MembersDialog
from taskhub.ui.outlook_dialog import OutlookDialog, open_outlook
from taskhub.ui.record_table import RecordTable, record_panel
from taskhub.ui.review_dialog import ReviewDialog
from taskhub.ui.theme import APRICOT, CORAL, MINT, PRIORITY_COLORS, SKY
from taskhub.ui.widgets import button, panel

_STATUS_COLORS = {
    SessionStatus.TO_LOG: APRICOT,
    SessionStatus.PLANNED: SKY,
    SessionStatus.LOGGED: MINT,
    SessionStatus.COMPLETED: MINT,
}


_FINISHED = (SessionStatus.LOGGED, SessionStatus.COMPLETED)


@dataclass(frozen=True)
class _ActionRow:
    session: CoachingSession
    action: Action

    @property
    def id(self) -> int:
        return self.action.id


class CoachingPage(QWidget):
    """Shows the board's coaching tasks with their notes, log and action plan.

    Saves changes itself and reports them, so other pages can update.
    """

    changed = Signal()

    def __init__(
        self,
        coaching: CoachingRepository,
        team: TeamRepository,
        session_import: SessionImport,
        today: date,
    ) -> None:
        super().__init__()
        self._coaching = coaching
        self._team = team
        self._import = session_import
        self._today = today
        self._linked_tasks: set[int] = set()

        self.member_filter = QComboBox()
        self.member_filter.setAccessibleName("Filter by RT")
        self.member_filter.setMinimumWidth(200)
        self.member_filter.addItem("All RTs")
        self.member_filter.currentIndexChanged.connect(self._show_records)
        self.add_button = button("Plan session", "plus")
        self.add_button.clicked.connect(self.add)
        toolbar = QHBoxLayout()
        toolbar.addWidget(self.member_filter)
        toolbar.addStretch()
        toolbar.addWidget(self.add_button)

        self.session_table = RecordTable(
            ("Session", "RT", "Date", "Priority", "Status", "Notes"),
            flexible=("Session", "Notes"),
        )
        self.session_table.open_requested.connect(self.open)
        self.session_summary = QLabel(objectName="secondary")
        self.session_table.itemSelectionChanged.connect(self._update_controls)
        self.outlook_button = button("Add to Outlook…", "calendar")
        self.outlook_button.clicked.connect(self._add_to_outlook)
        sessions_panel = record_panel(
            "Sessions", self.session_summary, (), self.session_table, (self.outlook_button,)
        )

        self.review_text = QLabel(objectName="sectionTitle")
        review_button = button("Check…", "calendar")
        review_button.clicked.connect(self.review)
        self.review_bar, review_layout = panel()
        review_row = QHBoxLayout()
        review_row.addWidget(self.review_text, stretch=1)
        review_row.addWidget(review_button)
        review_layout.addLayout(review_row)

        self.action_table = RecordTable(
            ("RT", "Action", "Due", "From session"), flexible=("Action",)
        )
        self.action_table.open_requested.connect(lambda row: self.open(row.session))
        self.action_table.itemSelectionChanged.connect(self._update_controls)
        self.action_summary = QLabel(objectName="secondary")
        self.show_done = QCheckBox("Show done")
        self.show_done.toggled.connect(self._show_records)
        self.done_button = button("Mark as done", "check")
        self.done_button.clicked.connect(lambda: self._set_done(True))
        self.reopen_button = button("Mark as open", "flag")
        self.reopen_button.clicked.connect(lambda: self._set_done(False))
        actions_panel = record_panel(
            "Action plan",
            self.action_summary,
            (self.show_done,),
            self.action_table,
            (self.done_button, self.reopen_button),
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(toolbar)
        layout.addWidget(self.review_bar)
        layout.addWidget(sessions_panel, stretch=1)
        layout.addWidget(actions_panel, stretch=1)

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        reviews = len(self._import.list_reviews(today))
        self.review_text.setText(
            "1 calendar event needs your decision"
            if reviews == 1
            else f"{reviews} calendar events need your decision"
        )
        self.review_bar.setVisible(reviews > 0)
        self._linked_tasks = self._import.linked_tasks()
        self._update_member_filter()
        self._show_records()

    def review(self) -> None:
        dialog = ReviewDialog(self, self._import, self._today)
        dialog.exec()
        dialog.deleteLater()
        self.changed.emit()

    def add(self) -> None:
        if not self._team.list_members():
            dialog = MembersDialog(self, self._team)
            dialog.exec()
            dialog.deleteLater()
            self.changed.emit()
        if members := self._team.list_members():
            selected = next(
                (m for m in members if m.id == self.member_filter.currentData()), None
            )
            self._run_dialog(CoachingDialog(self, members, self._today, member=selected))

    def open(self, session: CoachingSession) -> None:
        self._run_dialog(
            CoachingDialog(self, self._team.list_members(), self._today, session)
        )

    def open_task(self, task_id: int) -> None:
        self.open(
            next(
                session
                for session in self._coaching.list_all()
                if session.task_id == task_id and not session.is_past
            )
        )

    def _run_dialog(self, dialog: CoachingDialog) -> None:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        session = dialog.value()
        if dialog.delete_confirmed:
            self._coaching.delete(session)
            self.changed.emit()
        elif accepted:
            self._coaching.save(session)
            # Otherwise the session could be hidden, as if it had not been saved.
            if self.member_filter.currentData() not in (None, _member_id(session)):
                self.member_filter.setCurrentIndex(0)
            self.changed.emit()
        dialog.deleteLater()

    def _add_to_outlook(self) -> None:
        session = self.session_table.selected_record()
        dialog = OutlookDialog(self, session.title, session.day, self._today)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            open_outlook(self, dialog.link())
        dialog.deleteLater()

    def _set_done(self, done: bool) -> None:
        self._coaching.set_done(self.action_table.selected_record().id, done)
        self.changed.emit()

    def _update_member_filter(self) -> None:
        # Includes RTs who left the team, as long as they have sessions.
        members = {m.id: m.name for m in self._team.list_members()}
        members |= {s.member.id: s.member.name for s in self._coaching.list_all() if s.member}
        selected = self.member_filter.currentData()
        with QSignalBlocker(self.member_filter):
            self.member_filter.clear()
            self.member_filter.addItem("All RTs")
            for member_id, name in sorted(members.items(), key=lambda m: m[1].casefold()):
                self.member_filter.addItem(name, member_id)
            self.member_filter.setCurrentIndex(max(self.member_filter.findData(selected), 0))

    def _show_records(self) -> None:
        member_id = self.member_filter.currentData()
        sessions = [
            session
            for session in self._coaching.list_all()
            if member_id in (None, _member_id(session))
        ]
        by_status = {
            status: [s for s in sessions if s.status(self._today) == status]
            for status in SessionStatus
        }
        # What needs attention comes first, then what is next, then the latest history.
        ordered = (
            by_status[SessionStatus.TO_LOG]
            + by_status[SessionStatus.PLANNED]
            + [s for s in sessions if s.status(self._today) in _FINISHED][::-1]
        )
        self.session_table.show_records(ordered, [self._session_cells(s) for s in ordered])
        self.session_summary.setText(
            f"{len(by_status[SessionStatus.PLANNED])} upcoming, "
            f"{len(by_status[SessionStatus.TO_LOG])} to log"
        )

        actions = [
            _ActionRow(session, action) for session in sessions for action in session.actions
        ]
        actions.sort(key=lambda row: (row.action.done, row.action.due_date, row.id))
        shown = [row for row in actions if self.show_done.isChecked() or not row.action.done]
        self.action_table.show_records(shown, [self._action_cells(row) for row in shown])
        self.action_summary.setText(
            f"{sum(not row.action.done for row in actions)} open, "
            f"{sum(row.action.is_overdue(self._today) for row in actions)} overdue"
        )
        self._update_controls()

    def _session_cells(self, session: CoachingSession) -> list[tuple[str, str | None]]:
        status = session.status(self._today)
        notes = session.log or session.preparation
        if not notes:
            notes = "No discussion notes yet" if session.needs_preparation(self._today) else ""
        return [
            (session.title or session.default_title, None),
            (_member_name(session), None),
            (format_date(session.day, self._today) if session.day else "", None),
            (session.priority.value, PRIORITY_COLORS[session.priority]),
            (status.value, _STATUS_COLORS[status]),
            (" ".join(notes.split()), None),
        ]

    def _action_cells(self, row: _ActionRow) -> list[tuple[str, str | None]]:
        action, session = row.action, row.session
        due = format_date(action.due_date, self._today)
        due_cell = (due, None)
        if action.done:
            due_cell = (f"{due}, done", MINT)
        elif action.is_overdue(self._today):
            due_cell = (f"{due}, overdue", CORAL)
        return [
            (_member_name(session), None),
            (action.text, None),
            due_cell,
            (
                f"{format_date(session.day, self._today)}, {session.type.lower()}"
                if session.day
                else session.type.value,
                None,
            ),
        ]

    def _update_controls(self) -> None:
        row = self.action_table.selected_record()
        session = self.session_table.selected_record()
        is_linked = session is not None and session.task_id in self._linked_tasks
        self.outlook_button.setEnabled(
            session is not None
            and not session.is_past
            and not is_linked
            and session.task_status != Status.COMPLETED
            and session.day is not None
            and session.day >= self._today
        )
        self.outlook_button.setToolTip("Already in your calendar" if is_linked else "")
        self.done_button.setEnabled(row is not None and not row.action.done)
        self.reopen_button.setEnabled(row is not None and row.action.done)


def _member_id(session: CoachingSession) -> int | None:
    return session.member.id if session.member else None


def _member_name(session: CoachingSession) -> str:
    return session.member.name if session.member else ""
