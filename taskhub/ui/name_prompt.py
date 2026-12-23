"""Asking for a name that has to be unique."""

from collections.abc import Callable

from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox, QWidget

from taskhub.database.names import InvalidNameError


def ask_and_save_name(
    parent: QWidget, title: str, name: str, save: Callable[[str], str]
) -> str | None:
    """Ask until the name is saved or the user cancels. Returns the saved name."""
    while True:
        name, accepted = QInputDialog.getText(
            parent, title, "Name:", QLineEdit.EchoMode.Normal, name
        )
        if not accepted:
            return None
        try:
            return save(name)
        except InvalidNameError as error:
            QMessageBox.warning(parent, title, str(error))
