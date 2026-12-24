"""Escalations page and its form."""

from dataclasses import replace
from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QDialog,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.escalations import Escalation, EscalationStatus
from taskhub.core.models import Priority
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.ui.formatting import format_date
from taskhub.ui.forms import optional
from taskhub.ui.record_dialog import (
    RecordDialog,
    date_edit,
    enum_choice,
    notes_edit,
    priority_choice,
)
from taskhub.ui.record_table import RecordTable, record_panel
from taskhub.ui.theme import APRICOT, CORAL, MINT, PRIORITY_COLORS, SKY
from taskhub.ui.widgets import button

_STATUS_COLORS = {
    EscalationStatus.OPEN: APRICOT,
    EscalationStatus.IN_PROGRESS: SKY,
    EscalationStatus.WAITING: None,
    EscalationStatus.RESOLVED: MINT,
}


class EscalationsPage(QWidget):
    """Shows the board's escalation tasks with their client and next step.

    Saves changes itself and reports them, so other pages can update.
    """

    changed = Signal()

    def __init__(self, escalations: EscalationRepository, today: date) -> None:
        super().__init__()
        self._escalations = escalations
        self._today = today

        self.table = RecordTable(
            ("Client", "Issue", "Next step", "Due", "Priority", "Status", "Opened"),
            flexible=("Client", "Issue", "Next step"),
        )
        self.table.open_requested.connect(self.open)
        self.table.itemSelectionChanged.connect(self._update_controls)
        self.summary = QLabel(objectName="secondary")
        self.show_resolved = QCheckBox("Show resolved")
        self.show_resolved.toggled.connect(self._show_records)
        self.add_button = button("Add escalation", "plus")
        self.add_button.clicked.connect(self.add)
        self.status_buttons = {
            EscalationStatus.RESOLVED: button("Resolve", "check"),
            EscalationStatus.IN_PROGRESS: button("Start", "progress"),
            EscalationStatus.WAITING: button("Mark as waiting", "clock"),
            EscalationStatus.OPEN: button("Mark as open", "flag"),
        }
        for status, status_button in self.status_buttons.items():
            status_button.clicked.connect(
                lambda _=False, status=status: self._set_status(status)
            )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.addWidget(
            record_panel(
                "Client escalations",
                self.summary,
                (self.show_resolved, self.add_button),
                self.table,
                tuple(self.status_buttons.values()),
            )
        )

    def refresh(self, today: date) -> None:
        """Show what is currently stored."""
        self._today = today
        unresolved = [e for e in self._escalations.list_all() if not e.is_resolved]
        overdue = sum(e.is_overdue(today) for e in unresolved)
        self.summary.setText(f"{len(unresolved)} unresolved, {overdue} overdue")
        self._show_records()

    def add(self) -> None:
        self._run_dialog(EscalationDialog(self, self._client_names(), self._today))

    def open(self, escalation: Escalation) -> None:
        self._run_dialog(EscalationDialog(self, self._client_names(), self._today, escalation))

    def open_task(self, task_id: int) -> None:
        self.open(next(e for e in self._escalations.list_all() if e.id == task_id))

    def _run_dialog(self, dialog: "EscalationDialog") -> None:
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if dialog.delete_confirmed:
            self._escalations.delete(dialog.value().id)
            self.changed.emit()
        elif accepted:
            self._escalations.save(dialog.value())
            self.changed.emit()
        dialog.deleteLater()

    def _client_names(self) -> list[str]:
        clients = {e.client for e in self._escalations.list_all() if e.client}
        return sorted(clients, key=str.casefold)

    def _set_status(self, status: EscalationStatus) -> None:
        self._escalations.save(replace(self.table.selected_record(), status=status))
        self.changed.emit()

    def _show_records(self) -> None:
        shown = [
            escalation
            for escalation in self._escalations.list_all()
            if self.show_resolved.isChecked() or not escalation.is_resolved
        ]
        self.table.show_records(shown, [self._cells(e) for e in shown])
        self._update_controls()

    def _cells(self, escalation: Escalation) -> list[tuple[str, str | None]]:
        due = ("", None)
        if escalation.due_date:
            text = format_date(escalation.due_date, self._today)
            overdue = escalation.is_overdue(self._today)
            due = (f"{text}, overdue", CORAL) if overdue else (text, None)
        status = escalation.status.value
        if escalation.resolved_on:
            status = f"{status} {format_date(escalation.resolved_on, self._today)}"
        return [
            (escalation.client or "", None),
            (escalation.issue, None),
            (escalation.next_step or "", None),
            due,
            (escalation.priority.value, PRIORITY_COLORS[escalation.priority]),
            (status, _STATUS_COLORS[escalation.status]),
            (format_date(escalation.opened_on, self._today), None),
        ]

    def _update_controls(self) -> None:
        escalation = self.table.selected_record()
        for status, status_button in self.status_buttons.items():
            status_button.setEnabled(escalation is not None and escalation.status != status)


class EscalationDialog(RecordDialog):
    def __init__(
        self,
        parent: QWidget,
        client_names: list[str],
        today: date,
        escalation: Escalation | None = None,
    ) -> None:
        super().__init__(
            parent,
            "escalation",
            "flag",
            is_new=escalation is None,
            deleted_with_it=" and its card on the board",
        )
        self._id = escalation.id if escalation else None
        # A task from the board may not have a client yet.
        self._client_is_required = escalation is None or bool(escalation.client)
        self._resolved_on = escalation.resolved_on if escalation else None

        self.client = QLineEdit()
        # Suggesting earlier clients keeps their names spelled the same way.
        completer = QCompleter(client_names, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.client.setCompleter(completer)
        self.issue = QLineEdit()
        self.next_step = QLineEdit()
        self.has_due_date = QCheckBox("Set a due date")
        self.due_date = date_edit(today)
        self.status = enum_choice(EscalationStatus)
        self.priority = priority_choice(escalation.priority if escalation else Priority.HIGH)
        self.opened_on = date_edit(today)
        self.notes = notes_edit()
        if escalation:
            self.client.setText(escalation.client or "")
            self.issue.setText(escalation.issue)
            self.next_step.setText(escalation.next_step or "")
            self.status.setCurrentText(escalation.status.value)
            self.opened_on.setDate(escalation.opened_on)
            self.notes.setPlainText(escalation.notes or "")
            if escalation.due_date:
                self.has_due_date.setChecked(True)
                self.due_date.setDate(escalation.due_date)

        self.form.add_row(("&Client", self.client))
        self.form.add_row(("&Issue", self.issue))
        self.form.add_row(("Ne&xt step", self.next_step))
        self.form.add_row(("&Status", self.status), ("&Priority", self.priority))
        self.form.add_row(
            ("Due", optional(self.has_due_date, self.due_date)), ("&Opened", self.opened_on)
        )
        self.form.add_row(("&Notes", self.notes))

        self.client.textChanged.connect(self._update_controls)
        self.issue.textChanged.connect(self._update_controls)
        self.has_due_date.toggled.connect(self._update_controls)
        self._update_controls()

    def value(self) -> Escalation:
        return Escalation(
            client=self.client.text().strip() or None,
            issue=self.issue.text().strip(),
            opened_on=self.opened_on.date().toPython(),
            next_step=self.next_step.text().strip() or None,
            due_date=self.due_date.date().toPython() if self.has_due_date.isChecked() else None,
            status=EscalationStatus(self.status.currentText()),
            notes=self.notes.toPlainText().strip() or None,
            priority=Priority(self.priority.currentText()),
            resolved_on=self._resolved_on,
            id=self._id,
        )

    def _update_controls(self) -> None:
        self.due_date.setEnabled(self.has_due_date.isChecked())
        has_client = bool(self.client.text().strip()) or not self._client_is_required
        self.save_button.setEnabled(has_client and bool(self.issue.text().strip()))
