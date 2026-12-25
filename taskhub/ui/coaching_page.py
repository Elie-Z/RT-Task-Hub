"""Coaching page: sessions with RTs and the actions agreed in them."""

from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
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
from taskhub.ui.record_table import RecordTable, RowDelegate, draw_two_lines, record_panel
from taskhub.ui.review_dialog import ReviewDialog
from taskhub.ui.theme import (
    APRICOT,
    CORAL,
    CREAM,
    DISPLAY_FONT,
    INK,
    LINE,
    MINT,
    MUTED,
    PRIORITY_COLORS,
    SKY,
    SURFACE,
    YELLOW,
)
from taskhub.ui.widgets import button, panel

# The columns of the sessions
_SESSION, _RT, _DATE, _PRIORITY, _STATUS, _NOTES = range(6)

_STATUS_COLORS = {
    SessionStatus.TO_LOG: APRICOT,
    SessionStatus.PLANNED: SKY,
    SessionStatus.LOGGED: MINT,
    SessionStatus.COMPLETED: MINT,
}


_FINISHED = (SessionStatus.LOGGED, SessionStatus.COMPLETED)
_GROUPS = {SessionStatus.TO_LOG: "To log", SessionStatus.PLANNED: "Coming up"}
_STEPS = ("Prepared", "Held", "Logged")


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
            flexible=("Session",),
            empty_text="No coaching sessions yet",
            row_height=62,
        )
        self._session_delegate = _SessionDelegate(self.session_table, today)
        self.session_table.setItemDelegate(self._session_delegate)
        header = self.session_table.horizontalHeader()
        header.moveSection(_DATE, 0)
        header.hide()
        # The name of the RT and the notes are drawn below the title.
        self.session_table.hideColumn(_RT)
        self.session_table.hideColumn(_NOTES)
        self.session_table.open_requested.connect(self.open)
        self.session_summary = QLabel(objectName="secondary")
        self.session_table.add_action(self._next_step, "edit", self.open)
        self.outlook_button = self.session_table.add_action(
            "Add to Outlook…", "calendar", self._add_to_outlook, self._can_add_to_outlook
        )
        sessions_panel = record_panel(
            "Sessions", self.session_summary, (), self.session_table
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
            ("RT", "Action", "Due", "From session"),
            flexible=("Action",),
            empty_text="No open actions",
        )
        self.action_table.open_requested.connect(lambda row: self.open(row.session))
        self.action_summary = QLabel(objectName="secondary")
        self.show_done = QCheckBox("Show done")
        self.show_done.toggled.connect(self._show_records)
        self.done_button = self.action_table.add_action(
            "Mark as done",
            "check",
            lambda row: self._set_done(row, True),
            lambda row: not row.action.done,
        )
        self.reopen_button = self.action_table.add_action(
            "Mark as open",
            "flag",
            lambda row: self._set_done(row, False),
            lambda row: row.action.done,
        )
        self.action_table.add_action("Edit", "edit", lambda row: self.open(row.session))
        actions_panel = record_panel(
            "Action plan",
            self.action_summary,
            (self.show_done,),
            self.action_table,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(toolbar)
        layout.addWidget(self.review_bar)
        layout.addWidget(sessions_panel, stretch=3)
        layout.addWidget(actions_panel, stretch=2)

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        self._session_delegate.today = today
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

    def _next_step(self, session: CoachingSession) -> str:
        if session.member and session.status(self._today) == SessionStatus.TO_LOG:
            return "Write log"
        return "Add notes" if session.needs_preparation(self._today) else "Open"

    def _can_add_to_outlook(self, session: CoachingSession) -> bool:
        return (
            not session.is_past
            and session.task_id not in self._linked_tasks  # it is in the calendar already
            and session.task_status != Status.COMPLETED
            and session.day is not None
            and session.day >= self._today
        )

    def _add_to_outlook(self, session: CoachingSession) -> None:
        dialog = OutlookDialog(self, session.title, session.day, self._today)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            open_outlook(self, dialog.link())
        dialog.deleteLater()

    def _set_done(self, row: _ActionRow, done: bool) -> None:
        self._coaching.set_done(row.id, done)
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
        self.session_table.show_records(
            ordered,
            [self._session_cells(s) for s in ordered],
            [_GROUPS.get(s.status(self._today), "Earlier") for s in ordered],
        )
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


class _SessionDelegate(RowDelegate):
    """Draws a session with its date as a tile and its progress as three steps."""

    def __init__(self, table: RecordTable, today: date) -> None:
        super().__init__(table)
        self.today = today

    def paint_cell(self, painter: QPainter, area: QRect, index) -> None:
        session = self._table.record(index.row())
        if index.column() == _DATE:
            self._paint_date(painter, area, session.day)
        elif index.column() == _SESSION:
            self._paint_title(painter, area, index, session)
        elif index.column() == _STATUS and session.member:
            self._paint_steps(painter, area, session)
        else:
            super().paint_cell(painter, area, index)

    def sizeHint(self, option, index) -> QSize:
        fixed = {_DATE: 70, _STATUS: 216}
        if index.column() in fixed:
            return QSize(fixed[index.column()], 62)
        return super().sizeHint(option, index)

    def _paint_date(self, painter: QPainter, area: QRect, day: date | None) -> None:
        if day is None:
            return
        is_today = day == self.today
        tile = QRect(area.left(), area.center().y() - 22, 46, 45)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(YELLOW if is_today else SURFACE))
        painter.drawRoundedRect(tile, 9, 9)
        painter.setPen(QColor(INK if is_today else CREAM))
        painter.setFont(QFont(DISPLAY_FONT, 14, QFont.Weight.DemiBold))
        center = Qt.AlignmentFlag.AlignHCenter
        painter.drawText(tile.adjusted(0, 3, 0, 0), center, str(day.day))
        painter.setPen(QColor(INK if is_today else MUTED))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        month = f"{day:%b}" if day.year == self.today.year else f"{day:%b %y}"
        painter.drawText(tile.adjusted(0, 0, 0, -4), center | Qt.AlignmentFlag.AlignBottom, month)

    def _paint_title(self, painter: QPainter, area: QRect, index, session) -> None:
        name = _member_name(session)
        notes = index.siblingAtColumn(_NOTES).data()
        details = [name if name not in index.data() else "", notes]
        draw_two_lines(painter, area, index.data(), "  ·  ".join(filter(None, details)))

    def _paint_steps(self, painter: QPainter, area: QRect, session: CoachingSession) -> None:
        status = session.status(self.today)
        done = (
            bool(session.preparation),
            status != SessionStatus.PLANNED,
            status == SessionStatus.LOGGED,
        )
        if status == SessionStatus.PLANNED:
            following = 1 if session.preparation else 0
        else:
            following = 2
        painter.setFont(QFont("Segoe UI", 8))
        width = 64
        for step, text in enumerate(_STEPS):
            left = area.left() + step * (width + 4)
            color = MINT if done[step] else APRICOT if step == following else LINE
            painter.fillRect(left, area.center().y() - 8, width, 4, QColor(color))
            is_next = step == following and not done[step]
            painter.setPen(QColor(APRICOT if is_next else MUTED))
            painter.drawText(QRect(left, area.center().y(), width, 18), 0, text)


def _member_id(session: CoachingSession) -> int | None:
    return session.member.id if session.member else None


def _member_name(session: CoachingSession) -> str:
    return session.member.name if session.member else ""
