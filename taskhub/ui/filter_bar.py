"""Search box and filters shown above the board."""

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QWidget

from taskhub.core.models import Priority
from taskhub.core.task_filter import TaskFilter
from taskhub.ui.icons import dot, icon
from taskhub.ui.theme import MUTED, PRIORITY_COLORS
from taskhub.ui.widgets import button


class FilterBar(QWidget):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search titles and notes (Ctrl+F)")
        self.search.setAccessibleName("Search tasks")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", MUTED), QLineEdit.ActionPosition.LeadingPosition)

        self.category = QComboBox()
        self.category.setAccessibleName("Filter by category")
        self.category.addItem("All categories")

        self.priority = QComboBox()
        self.priority.setAccessibleName("Filter by priority")
        self.priority.addItem("All priorities")
        for priority in Priority:
            self.priority.addItem(
                dot(PRIORITY_COLORS[priority]), f"{priority} priority", priority.value
            )

        self.clear_button = button("Clear filters", "x")
        self.clear_button.setEnabled(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.search, stretch=1)
        layout.addWidget(self.category)
        layout.addWidget(self.priority)
        layout.addWidget(self.clear_button)

        self.search.textChanged.connect(self._on_change)
        self.category.currentIndexChanged.connect(self._on_change)
        self.priority.currentIndexChanged.connect(self._on_change)
        self.clear_button.clicked.connect(self.clear)

    def current_filter(self) -> TaskFilter:
        priority = self.priority.currentData()
        return TaskFilter(
            text=self.search.text(),
            category=self.category.currentData(),
            priority=Priority(priority) if priority else None,
        )

    def set_categories(self, names: list[str]) -> None:
        """Update the choices without emitting `changed`.

        The selection is kept, or returns to all categories if it was renamed.
        """
        selected = self.category.currentData()
        with QSignalBlocker(self.category):
            self.category.clear()
            self.category.addItem("All categories")
            for name in names:
                self.category.addItem(name, name)
            if selected in names:
                self.category.setCurrentIndex(names.index(selected) + 1)
        self._update_clear_button()

    def clear(self) -> None:
        self.search.clear()
        self.category.setCurrentIndex(0)
        self.priority.setCurrentIndex(0)
        self.search.setFocus()

    def _on_change(self) -> None:
        self._update_clear_button()
        self.changed.emit()

    def _update_clear_button(self) -> None:
        self.clear_button.setEnabled(self.current_filter().is_active)
