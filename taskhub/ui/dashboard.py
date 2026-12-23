"""Dashboard page: headline figures, the week calendar and completion progress."""

from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import Task
from taskhub.core.summary import summarize
from taskhub.ui.week_view import WeekView


class Dashboard(QScrollArea):
    def __init__(self, today: date) -> None:
        super().__init__()
        self.week = WeekView(today)
        self.setWidgetResizable(True)
        content = QWidget(objectName="scrollContent")
        self.setWidget(content)

        self.total = QLabel(objectName="figure")
        self.in_progress = QLabel(objectName="figure")
        self.completed = QLabel(objectName="figure")
        self.overdue = QLabel(objectName="figure")
        tiles = QHBoxLayout()
        tiles.setSpacing(16)
        for caption, figure in (
            ("Total tasks", self.total),
            ("In progress", self.in_progress),
            ("Completed", self.completed),
            ("Overdue", self.overdue),
        ):
            tile, tile_layout = _panel()
            tile_layout.addWidget(QLabel(caption, objectName="secondary"))
            tile_layout.addWidget(figure)
            tiles.addWidget(tile)

        progress_panel, progress_layout = _panel()
        progress_layout.addWidget(QLabel("Overall progress", objectName="sectionTitle"))
        self.progress_text = QLabel(objectName="secondary")
        self.progress_bar = _progress_bar()
        progress_layout.addWidget(self.progress_text)
        progress_layout.addWidget(self.progress_bar)

        category_panel, self._category_layout = _panel()
        self._category_layout.addWidget(
            QLabel("Progress by category", objectName="sectionTitle")
        )
        self._category_rows = QWidget()
        self._category_layout.addWidget(self._category_rows)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addLayout(tiles)
        layout.addWidget(self.week)
        layout.addWidget(progress_panel)
        layout.addWidget(category_panel)
        layout.addStretch()

    def show_tasks(self, tasks: list[Task], categories: list[str], today: date) -> None:
        summary = summarize(tasks, today)
        self.total.setText(str(summary.total))
        self.in_progress.setText(str(summary.in_progress))
        self.completed.setText(str(summary.completed))
        self.overdue.setText(str(summary.overdue))
        self.overdue.setProperty("alert", summary.overdue > 0)
        self.overdue.style().polish(self.overdue)
        self.progress_text.setText(
            f"{summary.completed} of {summary.total} tasks completed "
            f"({summary.percent_complete}%)"
        )
        self.progress_bar.setValue(summary.percent_complete)
        self._show_categories(tasks, categories, today)

    def _show_categories(self, tasks: list[Task], categories: list[str], today: date) -> None:
        rows = QWidget()
        grid = QGridLayout(rows)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(1, 1)
        for row, category in enumerate(categories):
            summary = summarize((t for t in tasks if t.category == category), today)
            name = QLabel(category)
            name.setTextFormat(Qt.TextFormat.PlainText)
            bar = _progress_bar()
            bar.setValue(summary.percent_complete)
            text = f"{summary.completed} of {summary.total}" if summary.total else "No tasks"
            grid.addWidget(name, row, 0)
            grid.addWidget(bar, row, 1)
            grid.addWidget(QLabel(text, objectName="secondary"), row, 2)

        self._category_layout.replaceWidget(self._category_rows, rows)
        self._category_rows.hide()
        self._category_rows.deleteLater()
        self._category_rows = rows


def _panel() -> tuple[QFrame, QVBoxLayout]:
    panel = QFrame(objectName="panel")
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(18, 14, 18, 16)
    return panel, layout


def _progress_bar() -> QProgressBar:
    bar = QProgressBar()
    bar.setRange(0, 100)
    bar.setTextVisible(False)
    return bar
