"""Dashboard page: headline figures, the week calendar and what to do next."""

from datetime import date

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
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
from taskhub.ui import motion
from taskhub.ui.formatting import format_date
from taskhub.ui.icons import dot, icon
from taskhub.ui.theme import (
    CORAL,
    CREAM,
    MINT,
    PRIORITY_COLORS,
    SURFACE,
    YELLOW,
    category_colors,
)
from taskhub.ui.week_view import WeekView
from taskhub.ui.widgets import (
    ClickableFrame,
    CountingLabel,
    ElidedLabel,
    FadingButton,
    Lifting,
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
    complete_requested = Signal(int)  # task ID

    def __init__(self, today: date) -> None:
        super().__init__()
        self.week = WeekView(today)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(objectName="scrollContent")
        self.setWidget(content)

        self.total = CountingLabel("figure")
        self.in_progress = CountingLabel("figure")
        self.completed = CountingLabel("figure")
        self.overdue = CountingLabel("figure")
        self._figure_cards: list[_FigureCard] = []
        figures = QHBoxLayout()
        figures.setSpacing(14)
        figures.addWidget(self._create_progress(), stretch=8)
        for caption, icon_name, color, figure in (
            ("Total tasks", "layers", CREAM, self.total),
            ("In progress", "progress", YELLOW, self.in_progress),
            ("Completed", "done", MINT, self.completed),
            ("Overdue", "alert", CORAL, self.overdue),
        ):
            card = _FigureCard(caption, icon_name, color, figure)
            self._figure_cards.append(card)
            figures.addWidget(card, stretch=5)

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
        self._meters: dict[str, Meter] = {}
        self._category_layout.addWidget(self._category_rows)
        self._category_layout.addStretch()

        overview = QHBoxLayout()
        overview.setSpacing(14)
        overview.addWidget(up_next, stretch=3)
        overview.addWidget(categories, stretch=2)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 2, 24, 24)
        layout.setSpacing(14)
        layout.addLayout(figures)
        layout.addSpacing(-5)  # the figures have room for a shadow below them
        layout.addWidget(self.week)
        layout.addLayout(overview)
        layout.addStretch()

    def show_tasks(self, tasks: list[Task], categories: list[str], today: date) -> None:
        summary = summarize(tasks, today)
        numbers = (summary.total, summary.in_progress, summary.completed, summary.overdue)
        labels = (self.total, self.in_progress, self.completed, self.overdue)
        for card, label, number in zip(self._figure_cards, labels, numbers, strict=True):
            label.show_number(number)
            card.show_share(number / summary.total if summary.total else 0)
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

        frame = _ProgressCard()
        layout = QHBoxLayout(frame)
        frame.set_surface(SURFACE, SURFACE, (16, 14, 14, 14), radius=14)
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
            row.completed.connect(self._complete, Qt.ConnectionType.QueuedConnection)
            layout.addWidget(row)
        if not shown:
            text = "Everything is done." if tasks else "Create a task to get started."
            layout.addWidget(QLabel(text, objectName="secondary"))
        self._up_next = _replace(self._up_next_layout, self._up_next, rows)

    def _complete(self, row: "_TaskRow") -> None:
        # The list is rebuilt at once; a picture of the finished row fades out over it.
        position = row.mapTo(self.widget(), QPoint())
        image = motion.snapshot(row, SURFACE)
        self.complete_requested.emit(row.task.id)
        if self.isVisible():
            motion.fade_out(self.widget(), position, image)

    def _show_categories(self, tasks: list[Task], colors: dict[str, str], today: date) -> None:
        rows = QWidget()
        grid = QGridLayout(rows)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(0, 1)
        previous, self._meters = self._meters, {}
        for index, (category, color) in enumerate(colors.items()):
            summary = summarize((t for t in tasks if t.category == category), today)
            text = f"{summary.completed} of {summary.total}" if summary.total else "No tasks"
            grid.addWidget(ElidedLabel(category, "rowTitle"), index * 3, 0)
            grid.addWidget(QLabel(text, objectName="secondary"), index * 3, 1)
            start = previous[category].shown() if category in previous else 0
            meter = Meter(summary.percent_complete, color, start)
            self._meters[category] = meter
            grid.addWidget(meter, index * 3 + 1, 0, 1, 2)
            if index:
                grid.setRowMinimumHeight(index * 3 - 1, 6)
        self._category_rows = _replace(self._category_layout, self._category_rows, rows)


class _TaskRow(ClickableFrame):
    completed = Signal(object)  # this row

    def __init__(self, task: Task, color: str, today: date) -> None:
        super().__init__("row")
        self.task = task
        due = ""
        overdue = task.is_overdue(today)
        if task.due_date:
            due = f"{'Overdue' if overdue else 'Due'} {format_date(task.due_date, today)}"
        elif task.status == Status.IN_PROGRESS:
            due = "In progress"
        self.setAccessibleName(f"{task.full_title}, {task.priority} priority, {due}")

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
        layout.addWidget(ElidedLabel(task.full_title, "rowTitle"), stretch=1)
        layout.addWidget(tag(task.category, color))
        layout.addWidget(due_label)

        self.complete_button = _TickButton()
        self.complete_button.setToolTip("Mark as completed")
        self.complete_button.setAccessibleName(f"Complete {task.full_title}")
        self.complete_button.clicked.connect(self._complete)
        layout.addWidget(self.complete_button)

    def _complete(self) -> None:
        self.complete_button.setEnabled(False)  # a double-click must not count twice
        self.complete_button.setStyleSheet(f"background: {MINT}; border-color: {MINT};")
        self.complete_button.setIcon(icon("check-dark"))
        self.completed.emit(self)


class _TickButton(FadingButton):
    """Completes a task. The tick is faint until the mouse or the keyboard reaches it."""

    def __init__(self) -> None:
        super().__init__(name="tick")
        self._show_tick()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._show_tick()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._show_tick()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._show_tick()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._show_tick()

    def _show_tick(self) -> None:
        if self.isEnabled():
            reached = self.underMouse() or self.hasFocus()
            self.setIcon(icon("check", MINT if reached else "#4A6679"))


class _ProgressCard(Lifting, QFrame):
    pass


class _FigureCard(Lifting, QFrame):
    """A headline figure, with its share of all tasks as a line along the bottom."""

    def __init__(self, caption: str, icon_name: str, color: str, figure: QLabel) -> None:
        super().__init__()
        self._color = color
        self._share = motion.Glide(self, motion.PROGRESS_MS)
        top = QHBoxLayout()
        top.addWidget(figure)
        top.addStretch()
        top.addWidget(icon_chip(icon_name, color), alignment=Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setSpacing(2)
        layout.addLayout(top)
        layout.addStretch()
        layout.addWidget(QLabel(caption, objectName="secondary"))
        self.set_surface(color, SURFACE, (16, 14, 14, 14), radius=14)

    def show_share(self, share: float) -> None:
        self._share.to(share)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        surface = self.surface()
        line = QRectF(surface.left() + 14, surface.bottom() - 3, surface.width() - 28, 3)
        line.setWidth(line.width() * self._share.value)
        painter = QPainter(self)
        painter.fillRect(line, QColor(self._color))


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
