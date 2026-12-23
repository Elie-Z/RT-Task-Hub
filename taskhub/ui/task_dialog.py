"""Form for creating or editing a task."""

from collections.abc import Sequence
from datetime import date
from typing import Any

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import Completion, Priority, Repeat, Status, Task
from taskhub.ui.formatting import REPEAT_LABELS, format_completion


class TaskDialog(QDialog):
    """Collects task details. The caller saves them.

    After exec(), check `delete_confirmed` first, then use `values()` if the
    dialog was accepted.
    """

    def __init__(
        self,
        parent: QWidget,
        categories: list[str],
        task: Task | None = None,
        completions: Sequence[Completion] = (),
    ) -> None:
        super().__init__(parent)
        self.delete_confirmed = False
        self.setWindowTitle("Edit task" if task else "New task")
        self.setMinimumWidth(480)

        self.title = QLineEdit()
        self.category = QComboBox()
        self.category.addItems(categories)
        self.priority = _choices({priority: priority.value for priority in Priority})
        self.status = _choices({status: status.value for status in Status})
        self.has_due_date = QCheckBox("Set a due date")
        self.due_date = QDateEdit(QDate.currentDate())
        self.due_date.setCalendarPopup(True)
        self.due_date.setDisplayFormat("d MMM yyyy")
        self.repeat = _choices(REPEAT_LABELS)
        self.repeat_help = QLabel(objectName="secondary")
        self.repeat_help.setWordWrap(True)
        self.notes = QPlainTextEdit()
        self.notes.setTabChangesFocus(True)
        self.notes.setFixedHeight(110)

        self.save_button = QPushButton(
            "Save changes" if task else "Create task", objectName="primary"
        )
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)

        due_row = QHBoxLayout()
        due_row.addWidget(self.has_due_date)
        due_row.addWidget(self.due_date, stretch=1)

        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(16)
        form.addRow("&Title", self.title)
        form.addRow("&Category", self.category)
        form.addRow("&Priority", self.priority)
        form.addRow("&Status", self.status)
        form.addRow("Due date", due_row)
        form.addRow("&Repeat", self.repeat)
        form.addRow("", self.repeat_help)
        form.addRow("&Notes", self.notes)

        self.history = QListWidget()
        self.history.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.history.setFixedHeight(96)
        self.history.addItems([format_completion(c, date.today()) for c in completions])
        if completions:
            form.addRow(f"Completed\n({len(completions)})", self.history)

        buttons = QHBoxLayout()
        if task:
            delete_button = QPushButton("Delete task…", objectName="danger")
            delete_button.setAutoDefault(False)
            delete_button.clicked.connect(self._confirm_delete)
            buttons.addWidget(delete_button)
        buttons.addStretch()
        buttons.addWidget(cancel_button)
        buttons.addWidget(self.save_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(18)
        layout.addLayout(form)
        layout.addLayout(buttons)

        self.priority.setCurrentText(Priority.MEDIUM.value)
        if task:
            self._load(task)

        self.title.textChanged.connect(self._update_controls)
        self.has_due_date.toggled.connect(self._update_controls)
        self.repeat.currentIndexChanged.connect(self._update_controls)
        self._update_controls()

    def values(self) -> dict[str, Any]:
        """Return the entered details, named as TaskRepository expects them."""
        due_date = self.due_date.date().toPython() if self.has_due_date.isChecked() else None
        return {
            "title": self.title.text(),
            "category": self.category.currentText(),
            "priority": Priority(self.priority.currentData()),
            "status": Status(self.status.currentData()),
            "due_date": due_date,
            "notes": self.notes.toPlainText().strip() or None,
            "repeat": Repeat(self.repeat.currentData()),
        }

    def _load(self, task: Task) -> None:
        self.title.setText(task.title)
        self.category.setCurrentText(task.category)
        self.priority.setCurrentText(task.priority.value)
        self.status.setCurrentText(task.status.value)
        self.repeat.setCurrentText(REPEAT_LABELS[task.repeat])
        self.notes.setPlainText(task.notes or "")
        if task.due_date:
            self.has_due_date.setChecked(True)
            self.due_date.setDate(task.due_date)

    def _update_controls(self) -> None:
        self.save_button.setEnabled(bool(self.title.text().strip()))
        self.due_date.setEnabled(self.has_due_date.isChecked())

        if self.repeat.currentData() == Repeat.NEVER:
            help_text = ""
        elif self.has_due_date.isChecked():
            help_text = "After you complete it, it returns to To Do on its next due date."
        else:
            help_text = (
                "After you complete it, it returns to To Do, counting from the day "
                "you completed it."
            )
        self.repeat_help.setText(help_text)

    def _confirm_delete(self) -> None:
        answer = QMessageBox.question(
            self,
            "Delete task",
            "Delete this task and its completion history? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_confirmed = True
            self.reject()


def _choices(labels: dict) -> QComboBox:
    combo = QComboBox()
    for value, label in labels.items():
        combo.addItem(label, value)
    return combo
