"""Dashboard page: headline figures, the week calendar and what to do next."""

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import Priority, Status, Task
from taskhub.core.summary import summarize
from taskhub.ui.formatting import format_date
from taskhub.ui.icons import dot
from taskhub.ui.theme import CORAL, CREAM, MINT, PRIORITY_COLORS, YELLOW, category_colors
from taskhub.ui.week_view import WeekView
from taskhub.ui.widgets import (
    ClickableFrame,
    ElidedLabel,
    Meter,
    ProgressRing,
    icon_chip,
    panel,
    picture,
    set_state,
    tag,
)

_UP_NEXT_LENGTH = 7


class Dashboard(QScrollArea):
    task_requested = Signal(int)  # task ID

    def __init__(self, today: date) -> None:
        super().__init__()
        self.week = WeekView(today)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="scrollContent")
        self.setWidget(content)

        self.total = QLabel(objectName="figure")
        self.in_progress = QLabel(objectName="figure")
        self.completed = QLabel(objectName="figure")
        self.overdue = QLabel(objectName="figure")
        figures = QHBoxLayout()
        figures.setSpacing(14)
        figures.addWidget(self._create_progress(), stretch=8)
        for caption, icon_name, color, figure in (
            ("Total tasks", "layers", CREAM, self.total),
            ("In progress", "progress", YELLOW, self.in_progress),
            ("Completed", "done", MINT, self.completed),
            ("Overdue", "alert", CORAL, self.overdue),
        ):
            figures.addWidget(_figure_card(caption, icon_name, color, figure), stretch=5)

        up_next, self._up_next_layout = panel(spacing=8)
        self.open_count = QLabel(objectName="secondary")
        heading = QHBoxLayout()
        heading.addWidget(QLabel("Up next", objectName="sectionTitle"))
        heading.addStretch()
        heading.addWidget(self.open_count)
        self._up_next_layout.addLayout(heading)
        self._up_next = QWidget()
        self._up_next_layout.addWidget(self._up_next)
        self._up_next_layout.addStretch()

        categories, self._category_layout = panel(spacing=14)
        self._category_layout.addWidget(QLabel("Progress by category", objectName="sectionTitle"))
        self._category_rows = QWidget()
        self._category_layout.addWidget(self._category_rows)
        self._category_layout.addStretch()

        overview = QHBoxLayout()
        overview.setSpacing(14)
        overview.addWidget(up_next, stretch=3)
        overview.addWidget(categories, stretch=2)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(figures)
        layout.addWidget(self.week)
        layout.addLayout(overview)
        layout.addStretch()

    def show_tasks(self, tasks: list[Task], categories: list[str], today: date) -> None:
        summary = summarize(tasks, today)
        self.total.setText(str(summary.total))
        self.in_progress.setText(str(summary.in_progress))
        self.completed.setText(str(summary.completed))
        self.overdue.setText(str(summary.overdue))
        set_state(self.overdue, "alert", summary.overdue > 0)
        self.progress_ring.set_value(summary.percent_complete)
        self.progress_text.setText(f"{summary.completed} of {summary.total} tasks completed")

        colors = category_colors(categories)
        self._show_up_next(tasks, colors, today)
        self._show_categories(tasks, colors, today)

    def _create_progress(self) -> QFrame:
        self.progress_ring = ProgressRing()
        self.progress_text = QLabel(objectName="secondary")
        self.progress_text.setWordWrap(True)
        text = QVBoxLayout()
        text.setSpacing(4)
        text.addStretch()
        title = QLabel("Overall progress", objectName="sectionTitle")
        title.setWordWrap(True)
        text.addWidget(title)
        text.addWidget(self.progress_text)
        text.addStretch()

        frame = QFrame(objectName="panel")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(16, 14, 14, 14)
        layout.setSpacing(14)
        layout.addWidget(self.progress_ring)
        layout.addLayout(text, stretch=1)
        return frame

    def _show_up_next(self, tasks: list[Task], colors: dict[str, str], today: date) -> None:
        open_tasks = sorted(
            (task for task in tasks if task.status != Status.COMPLETED), key=_up_next_key
        )
        shown = open_tasks[:_UP_NEXT_LENGTH]
        more = len(open_tasks) - len(shown)
        self.open_count.setText(
            f"{len(open_tasks)} open" + (f", {more} more on the board" if more else "")
        )

        rows = QWidget()
        layout = QVBoxLayout(rows)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        for task in shown:
            row = _TaskRow(task, colors[task.category], today)
            # Queued, because handling the click deletes the row that was clicked.
            row.activated.connect(
                lambda task_id=task.id: self.task_requested.emit(task_id),
                Qt.ConnectionType.QueuedConnection,
            )
            layout.addWidget(row)
        if not shown:
            text = "Everything is done." if tasks else "Create a task to get started."
            layout.addWidget(QLabel(text, objectName="secondary"))
        self._up_next = _replace(self._up_next_layout, self._up_next, rows)

    def _show_categories(self, tasks: list[Task], colors: dict[str, str], today: date) -> None:
        rows = QWidget()
        grid = QGridLayout(rows)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0, 1)
        for index, (category, color) in enumerate(colors.items()):
            summary = summarize((t for t in tasks if t.category == category), today)
            text = f"{summary.completed} of {summary.total}" if summary.total else "No tasks"
            grid.addWidget(ElidedLabel(category, "rowTitle"), index * 3, 0)
            grid.addWidget(QLabel(text, objectName="secondary"), index * 3, 1)
            grid.addWidget(Meter(summary.percent_complete, color), index * 3 + 1, 0, 1, 2)
            if index:
                grid.setRowMinimumHeight(index * 3 - 1, 6)
        self._category_rows = _replace(self._category_layout, self._category_rows, rows)


class _TaskRow(ClickableFrame):
    def __init__(self, task: Task, color: str, today: date) -> None:
        super().__init__("row")
        self.task = task
        due = ""
        overdue = task.is_overdue(today)
        if task.due_date:
            due = f"{'Overdue' if overdue else 'Due'} {format_date(task.due_date, today)}"
        elif task.status == Status.IN_PROGRESS:
            due = "In progress"
        self.setAccessibleName(f"{task.title}, {task.priority} priority, {due}")

        priority = picture(dot(PRIORITY_COLORS[task.priority]))
        priority.setToolTip(f"{task.priority} priority")
        due_label = QLabel(due, objectName="due")
        due_label.setProperty("overdue", overdue)
        due_label.setMinimumWidth(84)  # so that the categories line up
        due_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 7, 8, 7)
        layout.setSpacing(10)
        layout.addWidget(priority)
        layout.addWidget(ElidedLabel(task.title, "rowTitle"), stretch=1)
        layout.addWidget(tag(task.category, color))
        layout.addWidget(due_label)


def _figure_card(caption: str, icon_name: str, color: str, figure: QLabel) -> QFrame:
    card = QFrame(objectName="panel")
    top = QHBoxLayout()
    top.addWidget(figure)
    top.addStretch()
    top.addWidget(icon_chip(icon_name, color), alignment=Qt.AlignmentFlag.AlignTop)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 14, 14, 14)
    layout.setSpacing(2)
    layout.addLayout(top)
    layout.addStretch()
    layout.addWidget(QLabel(caption, objectName="secondary"))
    return card


def _replace(layout: QVBoxLayout, old: QWidget, new: QWidget) -> QWidget:
    layout.replaceWidget(old, new)
    old.hide()
    old.deleteLater()
    return new


def _up_next_key(task: Task) -> tuple:
    """Earliest due date first, then highest priority, then work already in progress."""
    return (
        task.due_date or date.max,
        list(Priority).index(task.priority),
        task.status != Status.IN_PROGRESS,
        task.id,
    )
