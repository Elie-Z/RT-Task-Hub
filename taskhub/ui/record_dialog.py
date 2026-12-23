"""Common base for forms that edit one stored record."""

from datetime import date

from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class RecordDialog(QDialog):
    """Shared layout: a form with Save, Cancel and, for stored records, Delete.

    The caller saves. After exec(), check `delete_confirmed` first, then use
    `value()` if the dialog was accepted.
    """

    def __init__(self, parent: QWidget, noun: str, is_new: bool) -> None:
        super().__init__(parent)
        self._noun = noun
        self.delete_confirmed = False
        self.setWindowTitle(f"New {noun}" if is_new else f"Edit {noun}")
        self.setMinimumWidth(460)

        self.form = QFormLayout()
        self.form.setVerticalSpacing(12)
        self.form.setHorizontalSpacing(16)

        self.save_button = QPushButton(
            f"Add {noun}" if is_new else "Save changes", objectName="primary"
        )
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        cancel_button = QPushButton("Cancel")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        if not is_new:
            delete_button = QPushButton("Delete…", objectName="danger")
            delete_button.setAutoDefault(False)
            delete_button.clicked.connect(self._confirm_delete)
            buttons.addWidget(delete_button)
        buttons.addStretch()
        buttons.addWidget(cancel_button)
        buttons.addWidget(self.save_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(18)
        layout.addLayout(self.form)
        layout.addLayout(buttons)

    def _confirm_delete(self) -> None:
        answer = QMessageBox.question(
            self,
            f"Delete {self._noun}",
            f"Delete this {self._noun}? This cannot be undone.",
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


def date_edit(day: date) -> QDateEdit:
    field = QDateEdit(day)
    field.setCalendarPopup(True)
    field.setDisplayFormat("ddd d MMM yyyy")
    return field


def notes_edit() -> QPlainTextEdit:
    field = QPlainTextEdit()
    field.setTabChangesFocus(True)
    field.setFixedHeight(70)
    return field
