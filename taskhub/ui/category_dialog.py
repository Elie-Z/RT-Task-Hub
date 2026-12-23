"""Window for adding and renaming categories."""

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.database.category_repository import CategoryRepository
from taskhub.ui.name_prompt import ask_and_save_name


class CategoryDialog(QDialog):
    """Changes are saved immediately."""

    def __init__(self, parent: QWidget, categories: CategoryRepository) -> None:
        super().__init__(parent)
        self._categories = categories
        self.setWindowTitle("Categories")
        self.setMinimumSize(400, 380)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self.rename_selected)
        add_button = QPushButton("Add…")
        add_button.clicked.connect(self.add)
        rename_button = QPushButton("Rename…")
        rename_button.clicked.connect(self.rename_selected)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)

        buttons = QHBoxLayout()
        buttons.addWidget(add_button)
        buttons.addWidget(rename_button)
        buttons.addStretch()
        buttons.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(14)
        layout.addWidget(self.list)
        layout.addLayout(buttons)
        self._reload()

    def add(self) -> None:
        self._reload(ask_and_save_name(self, "Add category", "", self._categories.add))

    def rename_selected(self) -> None:
        current = self.list.currentItem().text()
        name = ask_and_save_name(
            self,
            "Rename category",
            current,
            lambda new_name: self._categories.rename(current, new_name),
        )
        self._reload(name or current)

    def _reload(self, select: str | None = None) -> None:
        names = self._categories.list_names()
        self.list.clear()
        self.list.addItems(names)
        self.list.setCurrentRow(names.index(select) if select else 0)
