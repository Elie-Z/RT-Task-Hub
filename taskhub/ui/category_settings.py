"""The part of the settings for adding and renaming categories."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget

from taskhub.database.category_repository import CategoryRepository
from taskhub.ui.forms import button_row
from taskhub.ui.name_prompt import ask_and_save_name
from taskhub.ui.widgets import button, panel


class CategorySettings(QWidget):
    """Changes are saved immediately."""

    changed = Signal()

    def __init__(self, categories: CategoryRepository) -> None:
        super().__init__()
        self._categories = categories

        self.list = QListWidget()
        self.list.setAccessibleName("Categories")
        self.list.setMinimumHeight(250)
        self.list.itemDoubleClicked.connect(self.rename_selected)
        add_button = button("Add…", "plus")
        add_button.clicked.connect(self.add)
        rename_button = QPushButton("Rename…")
        rename_button.clicked.connect(self.rename_selected)
        help_text = QLabel(
            "Tasks are grouped by these. Renaming keeps their tasks.", objectName="secondary"
        )
        help_text.setWordWrap(True)

        frame, content = panel(spacing=12)
        content.addWidget(QLabel("Categories", objectName="sectionTitle"))
        content.addWidget(help_text)
        content.addWidget(self.list, stretch=1)
        content.addLayout(button_row((add_button, rename_button), ()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)
        self._reload()

    def add(self) -> None:
        self._update(ask_and_save_name(self, "Add category", "", self._categories.add))

    def rename_selected(self) -> None:
        current = self.list.currentItem().text()
        self._update(
            ask_and_save_name(
                self,
                "Rename category",
                current,
                lambda new_name: self._categories.rename(current, new_name),
            )
        )

    def _update(self, saved_name: str | None) -> None:
        if saved_name:
            self._reload(saved_name)
            self.changed.emit()

    def _reload(self, select: str | None = None) -> None:
        names = self._categories.list_names()
        self.list.clear()
        self.list.addItems(names)
        self.list.setCurrentRow(names.index(select) if select else 0)
