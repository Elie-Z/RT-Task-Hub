"""Window for managing the list of RTs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QWidget,
)

from taskhub.database.team_repository import TeamRepository
from taskhub.ui.forms import button_row, delete_button, dialog_layout
from taskhub.ui.name_prompt import ask_and_save_name
from taskhub.ui.widgets import button


class MembersDialog(QDialog):
    """Changes are saved immediately."""

    def __init__(self, parent: QWidget, team: TeamRepository) -> None:
        super().__init__(parent)
        self._team = team
        self.setWindowTitle("RTs")
        self.setMinimumSize(480, 460)

        self.empty_text = QLabel("Add the RTs you manage to get started.", objectName="secondary")
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self.rename_selected)
        self.add_button = button("Add…", "plus")
        self.add_button.clicked.connect(self.add)
        self.rename_button = QPushButton("Rename…")
        self.rename_button.clicked.connect(self.rename_selected)
        self.remove_button = delete_button("Remove…")
        self.remove_button.clicked.connect(self.remove_selected)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)

        layout = dialog_layout(self, "users", "The people whose PTO and time you look after.")
        layout.addWidget(self.empty_text)
        layout.addWidget(self.list)
        layout.addLayout(
            button_row((self.add_button, self.rename_button, self.remove_button), (close_button,))
        )
        self._reload()

    def add(self) -> None:
        self._reload(select=ask_and_save_name(self, "Add RT", "", self._team.add_member))

    def rename_selected(self) -> None:
        item = self.list.currentItem()
        member_id = item.data(Qt.ItemDataRole.UserRole)
        name = ask_and_save_name(
            self,
            "Rename RT",
            item.text(),
            lambda new_name: self._team.rename_member(member_id, new_name),
        )
        self._reload(select=name or item.text())

    def remove_selected(self) -> None:
        item = self.list.currentItem()
        answer = QMessageBox.question(
            self,
            "Remove RT",
            "Remove this RT from the list? Their PTO, time corrections, coaching sessions and "
            "answers to activities are kept, and adding the same name again brings them back.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._team.remove_member(item.data(Qt.ItemDataRole.UserRole))
            self._reload()

    def _reload(self, select: str | None = None) -> None:
        self.list.clear()
        for member in self._team.list_members():
            item = QListWidgetItem(member.name)
            item.setData(Qt.ItemDataRole.UserRole, member.id)
            self.list.addItem(item)
            if member.name == select:
                self.list.setCurrentItem(item)
        has_members = self.list.count() > 0
        if has_members and self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self.empty_text.setVisible(not has_members)
        self.rename_button.setEnabled(has_members)
        self.remove_button.setEnabled(has_members)
