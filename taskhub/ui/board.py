"""Kanban board page: filters above one column of draggable cards per status."""

from datetime import date

from PySide6.QtCore import QMimeData, Qt, QTimer, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import Priority, Repeat, Status, Task, TrackedWork
from taskhub.ui.filter_bar import FilterBar
from taskhub.ui.formatting import REPEAT_LABELS, describe_open_work, format_date

_TASK_MIME_TYPE = "application/x-taskhub-task-id"


class Board(QWidget):
    """Shows tasks and reports what the user wants to do with them."""

    open_requested = Signal(int)  # task ID
    move_requested = Signal(int, Status)  # task ID, new status

    def __init__(self) -> None:
        super().__init__()
        self._pending_drop: tuple[int, Status] | None = None
        self._tasks: list[Task] = []
        self._today = date.today()
        self._open_work: dict[TrackedWork, int] = {}

        self.filters = FilterBar()
        self.filters.changed.connect(self._update_columns)

        self.columns = {status: _Column(status) for status in Status}
        columns = QHBoxLayout()
        columns.setSpacing(16)
        for column in self.columns.values():
            column.task_dropped.connect(self._remember_drop)
            columns.addWidget(column, stretch=1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(self.filters)
        layout.addLayout(columns, stretch=1)

    def show_tasks(
        self,
        tasks: list[Task],
        categories: list[str],
        open_work: dict[TrackedWork, int],
        today: date,
    ) -> None:
        self._tasks = tasks
        self._open_work = open_work
        self._today = today
        self.filters.set_categories(categories)
        self._update_columns()

    def _update_columns(self) -> None:
        task_filter = self.filters.current_filter()
        for status, column in self.columns.items():
            in_column = [task for task in self._tasks if task.status == status]
            matching = sorted(filter(task_filter.matches, in_column), key=_sort_key)
            column.show_cards([self._create_card(task) for task in matching], len(in_column))

    def _create_card(self, task: Task) -> "TaskCard":
        card = TaskCard(task, self._today, self._open_work.get(task.tracks, 0))
        # Handling these requests rebuilds the board and deletes this card.
        # Queued connections delay that until the card's own event has finished.
        queued = Qt.ConnectionType.QueuedConnection
        card.open_requested.connect(self.open_requested, queued)
        card.move_requested.connect(self.move_requested, queued)
        card.drag_finished.connect(self._finish_drop, queued)
        return card

    def _remember_drop(self, task_id: int, status: Status) -> None:
        self._pending_drop = (task_id, status)

    def _finish_drop(self) -> None:
        if self._pending_drop:
            task_id, status = self._pending_drop
            self._pending_drop = None
            self.move_requested.emit(task_id, status)


class _Column(QFrame):
    task_dropped = Signal(int, Status)

    def __init__(self, status: Status) -> None:
        super().__init__(objectName="column")
        self._status = status
        self.cards: list[TaskCard] = []
        self.setAcceptDrops(True)
        self.setMinimumWidth(240)

        self.count = QLabel("0", objectName="secondary")
        heading = QHBoxLayout()
        heading.setContentsMargins(6, 2, 6, 2)
        heading.addWidget(QLabel(status.value, objectName="columnTitle"))
        heading.addStretch()
        heading.addWidget(self.count)

        content = QWidget(objectName="scrollContent")
        self._card_layout = QVBoxLayout(content)
        self._card_layout.setContentsMargins(4, 4, 4, 4)
        self._card_layout.setSpacing(10)
        self._empty = QLabel("No tasks", objectName="secondary")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._card_layout.addWidget(self._empty)
        self._card_layout.addStretch()

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.addLayout(heading)
        layout.addWidget(self._scroll)

    def show_cards(self, cards: list["TaskCard"], total: int) -> None:
        """Show these cards, out of `total` tasks that have this status."""
        scroll_bar = self._scroll.verticalScrollBar()
        position = scroll_bar.value()

        for card in self.cards:
            self._card_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.cards = cards
        for index, card in enumerate(cards):
            self._card_layout.insertWidget(index, card)
        self.count.setText(str(total) if len(cards) == total else f"{len(cards)} of {total}")
        self._empty.setText("No matching tasks" if total else "No tasks")
        self._empty.setVisible(not cards)

        # The scroll range is only known after the new cards are laid out.
        QTimer.singleShot(0, scroll_bar, lambda: scroll_bar.setValue(position))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(_TASK_MIME_TYPE):
            event.acceptProposedAction()
            self._highlight(True)

    def dragLeaveEvent(self, event) -> None:
        self._highlight(False)

    def dropEvent(self, event) -> None:
        self._highlight(False)
        event.acceptProposedAction()
        task_id = int(event.mimeData().data(_TASK_MIME_TYPE).data())
        self.task_dropped.emit(task_id, self._status)

    def _highlight(self, on: bool) -> None:
        self.setProperty("dropTarget", on)
        self.style().polish(self)


class TaskCard(QFrame):
    """One task. Click or press Enter to open it; drag or right-click to move it."""

    open_requested = Signal(int)
    move_requested = Signal(int, Status)
    drag_finished = Signal()

    def __init__(self, task: Task, today: date, open_work: int = 0) -> None:
        super().__init__(objectName="card")
        self.task = task
        self._press_position = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{task.title}, {task.priority} priority, {task.status}")

        priority = QLabel(task.priority.value, objectName="priority")
        priority.setProperty("level", task.priority.value)
        top = QHBoxLayout()
        top.addWidget(_plain_label(task.title, "cardTitle"), stretch=1)
        top.addWidget(priority, alignment=Qt.AlignmentFlag.AlignTop)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(_plain_label(task.category, "cardDetail"))

        if open_work:
            layout.addWidget(_plain_label(describe_open_work(task.tracks, open_work), "openWork"))
        if task.due_date:
            overdue = task.is_overdue(today)
            prefix = "Overdue: was due" if overdue else "Due"
            due = _plain_label(f"{prefix} {format_date(task.due_date, today)}", "cardDetail")
            due.setProperty("overdue", overdue)
            layout.addWidget(due)
        if task.repeat != Repeat.NEVER:
            text = REPEAT_LABELS[task.repeat].replace("Every", "Repeats every")
            if task.next_repeat:
                text = f"Returns to To Do on {format_date(task.next_repeat, today)}"
            layout.addWidget(_plain_label(text, "cardDetail"))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._press_position is None:
            return
        distance = (event.position().toPoint() - self._press_position).manhattanLength()
        if distance < QApplication.startDragDistance():
            return

        data = QMimeData()
        data.setData(_TASK_MIME_TYPE, str(self.task.id).encode())
        drag = QDrag(self)
        drag.setMimeData(data)
        drag.setPixmap(self.grab())
        drag.setHotSpot(self._press_position)
        self._press_position = None
        drag.exec(Qt.DropAction.MoveAction)
        self.drag_finished.emit()

    def mouseReleaseEvent(self, event) -> None:
        if self._press_position is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press_position = None
            self.open_requested.emit(self.task.id)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_requested.emit(self.task.id)
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        self.create_menu().exec(event.globalPos())

    def create_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction("Open", lambda: self.open_requested.emit(self.task.id))
        menu.addSeparator()
        for status in Status:
            if status != self.task.status:
                menu.addAction(
                    f"Move to {status}",
                    lambda status=status: self.move_requested.emit(self.task.id, status),
                )
        return menu


def _plain_label(text: str, name: str) -> QLabel:
    label = QLabel(text, objectName=name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _sort_key(task: Task) -> tuple:
    """Highest priority first, then earliest due date, then oldest task."""
    return list(Priority).index(task.priority), task.due_date or date.max, task.id
