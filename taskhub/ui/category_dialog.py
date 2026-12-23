"""Window for adding and renaming categories."""

from PySide6.QtWidgets import QDialog, QListWidget, QPushButton, QWidget

from taskhub.database.category_repository import CategoryRepository
from taskhub.ui.forms import button_row, dialog_layout
from taskhub.ui.name_prompt import ask_and_save_name
from taskhub.ui.widgets import button


class CategoryDialog(QDialog):
    """Changes are saved immediately."""

    def __init__(self, parent: QWidget, categories: CategoryRepository) -> None:
        super().__init__(parent)
        self._categories = categories
        self.setWindowTitle("Categories")
        self.setMinimumSize(440, 460)

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self.rename_selected)
        add_button = button("Add…", "plus")
        add_button.clicked.connect(self.add)
        rename_button = QPushButton("Rename…")
        rename_button.clicked.connect(self.rename_selected)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)

        layout = dialog_layout(self, "tag", "Tasks are grouped by these. Renaming keeps their tasks.")
        layout.addWidget(self.list)
        layout.addLayout(button_row((add_button, rename_button), (close_button,)))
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
