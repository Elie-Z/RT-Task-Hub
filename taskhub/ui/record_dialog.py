"""Common base for forms that edit one stored record."""

from datetime import date

from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QWidget,
)

from taskhub.core.models import Priority
from taskhub.ui.forms import FormLayout, button_row, delete_button, dialog_layout, with_calendar
from taskhub.ui.icons import dot
from taskhub.ui.theme import PRIORITY_COLORS


class RecordDialog(QDialog):
    """Shared layout: a form with Save, Cancel and, for stored records, Delete.

    The caller saves. After exec(), check `delete_confirmed` first, then use
    `value()` if the dialog was accepted.
    """

    def __init__(
        self,
        parent: QWidget,
        noun: str,
        icon_name: str,
        is_new: bool,
        deleted_with_it: str = "",
    ) -> None:
        super().__init__(parent)
        self._noun = noun
        self._deleted_with_it = deleted_with_it
        self.delete_confirmed = False
        self.setWindowTitle(f"New {noun}" if is_new else f"Edit {noun}")
        self.setMinimumWidth(520)

        self.form = FormLayout()

        self.save_button = QPushButton(
            f"Add {noun}" if is_new else "Save changes", objectName="primary"
        )
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)
        left = ()
        if not is_new:
            left = (delete_button("Delete…"),)
            left[0].clicked.connect(self._confirm_delete)

        layout = dialog_layout(self, icon_name)
        layout.addLayout(self.form)
        layout.addLayout(button_row(left, (cancel_button, self.save_button)))

    def _confirm_delete(self) -> None:
        answer = QMessageBox.question(
            self,
            f"Delete {self._noun}",
            f"Delete this {self._noun}{self._deleted_with_it}? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_confirmed = True
            self.reject()


def enum_choice(values: type) -> QComboBox:
    combo = QComboBox()
    combo.addItems([value.value for value in values])
    return combo


def priority_choice(selected: Priority) -> QComboBox:
    combo = enum_choice(Priority)
    for index, priority in enumerate(Priority):
        combo.setItemIcon(index, dot(PRIORITY_COLORS[priority]))
    combo.setCurrentText(selected.value)
    return combo


def date_edit(day: date) -> QDateEdit:
    field = with_calendar(QDateEdit(day))
    field.setDisplayFormat("ddd d MMM yyyy")
    return field


def notes_edit() -> QPlainTextEdit:
    field = QPlainTextEdit()
    field.setTabChangesFocus(True)
    field.setFixedHeight(70)
    return field
