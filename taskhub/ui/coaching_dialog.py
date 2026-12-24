"""Form for a coaching session: preparation, log and action plan."""

from dataclasses import replace
from datetime import date, timedelta

from PySide6.QtCore import QEvent, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.coaching import Action, CoachingSession, SessionType
from taskhub.core.models import Priority, Status
from taskhub.core.team import TeamMember
from taskhub.ui.forms import optional
from taskhub.ui.record_dialog import (
    RecordDialog,
    date_edit,
    enum_choice,
    notes_edit,
    priority_choice,
)
from taskhub.ui.team_dialogs import member_choice, selected_member
from taskhub.ui.widgets import button

_DAYS_FOR_AN_ACTION = 7
_ACTION_HEIGHT = 36
_ACTION_SPACING = 6
_ACTIONS_WITHOUT_SCROLLING = 2  # so that the form fits on a small laptop


class CoachingDialog(RecordDialog):
    """Asks before throwing away changes, because these notes can be long."""

    def __init__(
        self,
        parent: QWidget,
        members: list[TeamMember],
        today: date,
        session: CoachingSession | None = None,
        member: TeamMember | None = None,
    ) -> None:
        super().__init__(
            parent,
            "coaching session",
            "chat",
            is_new=session is None,
            deleted_with_it=(
                " and its action plan"
                if session and session.is_past
                else ", its action plan and its card on the board"
            ),
        )
        self.setMinimumWidth(620)
        # Holds what the form does not show, such as which task this belongs to.
        self._stored = session or CoachingSession(member, today)
        self._today = today
        self._has_log = False

        self.member = member_choice(
            members,
            self._stored.member,
            optional=session is not None and session.member is None,
        )
        self.type = enum_choice(SessionType)
        self.type.setCurrentText(self._stored.type.value)
        self.title = QLineEdit()
        self.has_day = QCheckBox("Set a date")
        self.has_day.setChecked(self._stored.day is not None)
        self.day = date_edit(self._stored.day or today)
        self.priority = priority_choice(self._stored.priority)
        self.task_status = enum_choice(Status)
        self.task_status.setCurrentText(self._stored.task_status.value)
        self.status = QLabel(objectName="secondary")
        self.preparation = notes_edit()
        self.preparation.setPlaceholderText("What you want to talk about")
        self.log = notes_edit()
        self.log.setPlaceholderText("Fill this in after the session to complete the log")
        self.actions = _ActionList()
        self.add_action_button = button("Add action", "plus")
        self.add_action_button.setAutoDefault(False)
        self.add_action_button.clicked.connect(self.add_action)
        if session:
            self.preparation.setPlainText(session.preparation or "")
            self.log.setPlainText(session.log or "")
            for action in session.actions:
                self.actions.add(action)

        self.form.add_row(("&RT", self.member), ("&Type", self.type))
        self.form.add_row(
            ("Ti&tle", self.title), ("Date", optional(self.has_day, self.day))
        )
        statuses = QHBoxLayout()
        statuses.setSpacing(12)
        statuses.addWidget(self.task_status, stretch=1)
        statuses.addWidget(self.status)
        self.form.add_row(("&Priority", self.priority), ("Status on the board", statuses))
        self.form.add_row(("&Before: discussion notes", self.preparation))
        self.form.add_row(("&After: what was discussed and agreed", self.log))
        plan = QVBoxLayout()
        plan.setSpacing(8)
        plan.addWidget(self.actions)
        add_row = QHBoxLayout()
        add_row.addWidget(self.add_action_button)
        add_row.addStretch()
        plan.addLayout(add_row)
        self.form.add_row(("Action plan", plan))

        # Unlike adjustSize(), this never squeezes the notes to stay below a part of the screen.
        self.actions.resized.connect(lambda: self.resize(self.sizeHint()))
        self._default_title = self.value().default_title
        self.title.setText(self._stored.title or self._default_title)
        # A past session keeps its own date. The rest belongs to the task, which is about
        # the next session by now.
        for field in (self.title, self.has_day, self.priority, self.task_status):
            field.setEnabled(not self._stored.is_past)

        self.member.currentIndexChanged.connect(self._update_title)
        self.type.currentIndexChanged.connect(self._update_title)
        self.has_day.toggled.connect(self._update_status)
        self.day.dateChanged.connect(self._update_status)
        self.task_status.currentIndexChanged.connect(self._update_status)
        self.log.textChanged.connect(self._complete_with_log)
        self.log.textChanged.connect(self._update_status)
        self._update_status()
        self._original = self.value()

    def value(self) -> CoachingSession:
        has_member = self.member.currentData() is not None
        return replace(
            self._stored,
            member=selected_member(self.member) if has_member else None,
            day=self.day.date().toPython() if self.has_day.isChecked() else None,
            type=SessionType(self.type.currentText()),
            preparation=self.preparation.toPlainText().strip() or None,
            log=self.log.toPlainText().strip() or None,
            actions=self.actions.value(),
            title=self.title.text().strip(),
            priority=Priority(self.priority.currentText()),
            task_status=Status(self.task_status.currentText()),
        )

    def add_action(self) -> None:
        start = max(self._today, self.value().day or self._today)
        self.actions.add(Action("", start + timedelta(_DAYS_FOR_AN_ACTION))).text.setFocus()

    def reject(self) -> None:
        if self.delete_confirmed or self.value() == self._original:
            super().reject()
            return
        answer = QMessageBox.question(
            self,
            "Discard changes",
            "Close without saving your changes?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Discard:
            super().reject()

    def _update_title(self) -> None:
        """Keep the title about this RT and type, unless the user wrote their own."""
        new_title = self.value().default_title
        if self.title.text().strip() in ("", self._default_title):
            self.title.setText(new_title)
        self._default_title = new_title

    def _complete_with_log(self) -> None:
        """Writing the log completes the task. The user can still choose another status."""
        if self._stored.log or self._stored.is_past:
            return
        has_log = bool(self.log.toPlainText().strip())
        if has_log != self._has_log:
            self._has_log = has_log
            status = Status.COMPLETED if has_log else self._stored.task_status
            self.task_status.setCurrentText(status.value)

    def _update_status(self) -> None:
        self.day.setEnabled(self.has_day.isChecked())
        self.status.setText(self.value().status(self._today).value)


class _ActionList(QScrollArea):
    """Editable actions, one per row. Rows without text are not saved."""

    resized = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[_ActionRow] = []
        content = QWidget(objectName="scrollContent")
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(0, 0, 4, _ACTION_SPACING)
        self._layout.setSpacing(_ACTION_SPACING)
        self._layout.addStretch()
        self.setWidgetResizable(True)
        self.setWidget(content)
        self._update_height()

    def value(self) -> tuple[Action, ...]:
        return tuple(row.value() for row in self.rows if row.text.text().strip())

    def add(self, action: Action) -> "_ActionRow":
        row = _ActionRow(action)
        row.remove_button.clicked.connect(lambda: self._remove(row))
        self._layout.insertWidget(len(self.rows), row)
        self.rows.append(row)
        self._update_height()
        # The row can only be scrolled to after it is laid out.
        QTimer.singleShot(0, row, lambda: self.ensureWidgetVisible(row))
        return row

    def _remove(self, row: "_ActionRow") -> None:
        self.rows.remove(row)
        self._layout.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._update_height()

    def _update_height(self) -> None:
        self.setVisible(bool(self.rows))
        visible = min(len(self.rows), _ACTIONS_WITHOUT_SCROLLING)
        self.setFixedHeight(visible * (_ACTION_HEIGHT + _ACTION_SPACING))
        self.resized.emit()


class _ActionRow(QWidget):
    def __init__(self, action: Action) -> None:
        super().__init__()
        self.setFixedHeight(_ACTION_HEIGHT)
        self._id = action.id
        self.done = QCheckBox()
        self.done.setChecked(action.done)
        self.done.setToolTip("Done")
        self.done.setAccessibleName("Done")
        self.text = QLineEdit(action.text)
        self.text.setPlaceholderText("What has to happen")
        self.text.setAccessibleName("Action")
        self.due_date = date_edit(action.due_date)
        self.due_date.setToolTip("Due date")
        self.due_date.setAccessibleName("Due date")
        self.due_date.installEventFilter(self)
        self.remove_button = button("", "x", "arrow")
        self.remove_button.setAutoDefault(False)
        self.remove_button.setToolTip("Remove this action")
        self.remove_button.setAccessibleName("Remove this action")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.done)
        layout.addWidget(self.text, stretch=1)
        layout.addWidget(self.due_date)
        layout.addWidget(self.remove_button)

    def eventFilter(self, watched, event) -> bool:
        # Scrolling the list must not change a date that happens to be under the mouse.
        if event.type() == QEvent.Type.Wheel:
            event.ignore()  # passes it on to the list
            return True
        return super().eventFilter(watched, event)

    def value(self) -> Action:
        return Action(
            text=self.text.text().strip(),
            due_date=self.due_date.date().toPython(),
            done=self.done.isChecked(),
            id=self._id,
        )
