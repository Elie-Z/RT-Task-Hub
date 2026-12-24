"""Form for a coaching session: preparation, log and action plan."""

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
from taskhub.core.team import TeamMember
from taskhub.ui.record_dialog import RecordDialog, date_edit, enum_choice, notes_edit
from taskhub.ui.team_dialogs import member_choice, selected_member
from taskhub.ui.widgets import button

_DAYS_FOR_AN_ACTION = 7
_ACTION_HEIGHT = 36
_ACTION_SPACING = 6
_ACTIONS_WITHOUT_SCROLLING = 3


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
            deleted_with_it=" and its action plan",
        )
        self.setMinimumWidth(620)
        self._id = session.id if session else None
        self._today = today

        self.member = member_choice(members, session.member if session else member)
        self.type = enum_choice(SessionType)
        self.day = date_edit(session.day if session else today)
        self.status = QLabel(objectName="secondary")
        self.preparation = notes_edit()
        self.preparation.setPlaceholderText("What you want to talk about")
        self.log = notes_edit()
        self.log.setPlaceholderText("Fill this in after the session to complete the log")
        self.log.setFixedHeight(90)
        self.actions = _ActionList()
        self.add_action_button = button("Add action", "plus")
        self.add_action_button.setAutoDefault(False)
        self.add_action_button.clicked.connect(self.add_action)
        if session:
            self.type.setCurrentText(session.type.value)
            self.preparation.setPlainText(session.preparation or "")
            self.log.setPlainText(session.log or "")
            for action in session.actions:
                self.actions.add(action)

        self.form.add_row(("&RT", self.member), ("&Type", self.type))
        self.form.add_row(("&Date", self.day), ("Status", self.status))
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

        self.actions.resized.connect(self.adjustSize)
        self.day.dateChanged.connect(self._update_status)
        self.log.textChanged.connect(self._update_status)
        self._update_status()
        self._original = self.value()

    def value(self) -> CoachingSession:
        return CoachingSession(
            member=selected_member(self.member),
            day=self.day.date().toPython(),
            type=SessionType(self.type.currentText()),
            preparation=self.preparation.toPlainText().strip() or None,
            log=self.log.toPlainText().strip() or None,
            actions=self.actions.value(),
            id=self._id,
        )

    def add_action(self) -> None:
        start = max(self._today, self.day.date().toPython())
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

    def _update_status(self) -> None:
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
