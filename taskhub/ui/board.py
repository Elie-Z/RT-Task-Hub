"""Kanban board page: filters above one column of draggable cards per status."""

from datetime import date

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMargins,
    QMimeData,
    QPoint,
    QPropertyAnimation,
    QRect,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QDrag, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.core.models import Priority, Repeat, Status, Task, TrackedWork
from taskhub.ui import motion
from taskhub.ui.filter_bar import FilterBar
from taskhub.ui.formatting import REPEAT_LABELS, describe_open_work, format_date
from taskhub.ui.icons import pixmap
from taskhub.ui.theme import (
    CORAL,
    CREAM,
    HOVER,
    MUTED,
    NAVY,
    RAISED,
    STATUS_COLORS,
    YELLOW,
    category_colors,
    mix,
)
from taskhub.ui.widgets import (
    ClickableFrame,
    FadingButton,
    Lifting,
    PriorityTag,
    picture,
    plain_label,
    set_state,
    tag,
)

_TASK_MIME_TYPE = "application/x-taskhub-task-id"
_STATUS_ICONS = {Status.TO_DO: "inbox", Status.IN_PROGRESS: "progress", Status.COMPLETED: "done"}
_ACTIONS = {
    Status.TO_DO: (("Start", Status.IN_PROGRESS), ("Complete", Status.COMPLETED)),
    Status.IN_PROGRESS: (("Complete", Status.COMPLETED),),
    Status.COMPLETED: (("Reopen", Status.TO_DO),),
}


class Board(QWidget):
    """Shows tasks and reports what the user wants to do with them."""

    open_requested = Signal(int)  # task ID
    move_requested = Signal(int, Status)  # task ID, new status

    def __init__(self) -> None:
        super().__init__()
        self._pending_drop: tuple[int, Status] | None = None
        self._pending_position: tuple[int, QPoint] | None = None
        self._slides: list[QPropertyAnimation] = []
        self._flying: list[tuple[TaskCard, QLabel]] = []
        self._tasks: list[Task] = []
        self._today = date.today()
        self._open_work: dict[TrackedWork, int] = {}
        self._category_colors: dict[str, str] = {}

        self.filters = FilterBar()
        self.filters.changed.connect(self._update_columns)

        self.columns = {status: _Column(status) for status in Status}
        columns = QHBoxLayout()
        columns.setSpacing(14)
        for column in self.columns.values():
            column.task_dropped.connect(self._remember_drop)
            columns.addWidget(column, stretch=1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.setSpacing(14)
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
        self._category_colors = category_colors(categories)
        self.filters.set_categories(categories)
        self._update_columns(animated=True)

    def _update_columns(self, animated: bool = False) -> None:
        animated = animated and self.isVisible() and motion.is_wanted()
        before = self._card_positions() if animated else {}
        self._stop_motion()
        task_filter = self.filters.current_filter()
        existing = {card.shows: card for column in self.columns.values() for card in column.cards}
        for status, column in self.columns.items():
            in_column = [task for task in self._tasks if task.status == status]
            matching = sorted(filter(task_filter.matches, in_column), key=_sort_key)
            column.show_cards([self._card_for(task, existing) for task in matching], len(in_column))
        moved = [
            card
            for column in self.columns.values()
            for card in column.cards
            if card.task.id in before and before[card.task.id][0] != card.task.status
        ]
        if moved:
            # The new cards get their places only once this method has returned. Nothing
            # is drawn until then, or the cards would be seen there before they move.
            self.setUpdatesEnabled(False)
            QTimer.singleShot(0, self, lambda: self._show_moves(moved, before))

    def _card_positions(self) -> dict[int, tuple[Status, QPoint]]:
        positions = {
            card.task.id: (card.task.status, card.mapTo(self, QPoint()))
            for column in self.columns.values()
            for card in column.cards
        }
        if self._pending_position:
            task_id, position = self._pending_position
            positions[task_id] = (positions[task_id][0], position)
        return positions

    def _show_moves(
        self, moved: list["TaskCard"], before: dict[int, tuple[Status, QPoint]]
    ) -> None:
        """Let moved cards fly to their new column, and their neighbours make room."""
        self.setUpdatesEnabled(True)
        for card in moved:
            self.columns[card.task.status].scroll_to(card)
        for column in self.columns.values():
            for card in column.cards:
                if card in moved:
                    self._fly(card, before[card.task.id][1])
                elif card.task.id in before and not card.visibleRegion().isEmpty():
                    start = card.parentWidget().mapFrom(self, before[card.task.id][1])
                    if start != card.pos():
                        self._slide(card, start, card.pos())

    def _fly(self, card: "TaskCard", start: QPoint) -> None:
        picture_of_card = picture(motion.snapshot(card))
        picture_of_card.setParent(self)
        picture_of_card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        picture_of_card.resize(card.size())
        picture_of_card.move(start)
        picture_of_card.show()
        self._flying.append((card, picture_of_card))
        card.hide()  # it keeps its place in the column

        def land() -> None:
            card.show()
            picture_of_card.hide()
            column = self.columns[card.task.status]
            column.count.flash()
            area = QRect(card.mapTo(self, card.surface().topLeft()), card.surface().size())
            motion.pulse(self, area, STATUS_COLORS[card.task.status])

        self._slide(picture_of_card, start, card.mapTo(self, QPoint())).finished.connect(land)

    def _slide(self, widget: QWidget, start: QPoint, end: QPoint) -> QPropertyAnimation:
        slide = QPropertyAnimation(widget, b"pos", self)
        slide.setDuration(motion.MOVE_MS)
        slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        slide.setStartValue(start)
        slide.setEndValue(end)
        slide.start()
        self._slides.append(slide)
        return slide

    def _stop_motion(self) -> None:
        for slide in self._slides:
            slide.stop()
            slide.deleteLater()
        for card, picture_of_card in self._flying:
            card.show()
            picture_of_card.hide()
            picture_of_card.deleteLater()
        self._slides, self._flying = [], []

    def _card_for(self, task: Task, existing: dict[tuple, "TaskCard"]) -> "TaskCard":
        """Return the card that already shows exactly this, or else a new one."""
        color = self._category_colors[task.category]
        shows = (task, self._today, color, self._open_work.get(task.tracks, 0))
        if shows in existing:
            return existing[shows]
        card = TaskCard(*shows)
        # Handling these requests can replace this card with a new one.
        # Queued connections delay that until the card's own event has finished.
        queued = Qt.ConnectionType.QueuedConnection
        card.open_requested.connect(self.open_requested, queued)
        card.move_requested.connect(self.move_requested, queued)
        card.drag_finished.connect(self._finish_drop, queued)
        return card

    def _remember_drop(self, task_id: int, status: Status, position: QPoint) -> None:
        self._pending_drop = (task_id, status)
        self._pending_position = (task_id, self.sender().mapTo(self, position))

    def _finish_drop(self) -> None:
        if self._pending_drop:
            task_id, status = self._pending_drop
            self._pending_drop = None
            self.move_requested.emit(task_id, status)
            self._pending_position = None


class _Column(QFrame):
    task_dropped = Signal(int, Status, QPoint)  # task ID, new status, where the card was

    def __init__(self, status: Status) -> None:
        super().__init__(objectName="column")
        self._status = status
        self.cards: list[TaskCard] = []
        self._gap: _Gap | None = None
        self.setProperty("status", status.value)
        self.setAcceptDrops(True)
        self.setMinimumWidth(210)

        self.count = _Count(STATUS_COLORS[status])
        heading = QHBoxLayout()
        heading.setContentsMargins(8, 4, 6, 4)
        heading.setSpacing(9)
        heading.addWidget(picture(pixmap(_STATUS_ICONS[status], STATUS_COLORS[status], 19)))
        heading.addWidget(QLabel(status.value, objectName="columnTitle"))
        heading.addStretch()
        heading.addWidget(self.count)

        content = QWidget(objectName="scrollContent")
        self._card_layout = QVBoxLayout(content)
        self._card_layout.setContentsMargins(4, 2, 4, 0)
        self._card_layout.setSpacing(3)  # besides the room for a shadow below each card
        self._empty = QLabel("No tasks", objectName="secondary")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._card_layout.addWidget(self._empty)
        self._card_layout.addStretch()

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 6, 8)
        layout.addLayout(heading)
        layout.addWidget(self._scroll)

    def show_cards(self, cards: list["TaskCard"], total: int) -> None:
        """Show these cards, out of `total` tasks that have this status."""
        scroll_bar = self._scroll.verticalScrollBar()
        position = scroll_bar.value()

        self._close_gap()
        for card in self.cards:
            self._card_layout.removeWidget(card)
            if card not in cards:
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

    def scroll_to(self, card: "TaskCard") -> None:
        self._scroll.ensureWidgetVisible(card, 0, 8)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(_TASK_MIME_TYPE):
            event.acceptProposedAction()
            self._highlight(True)
            card = event.source()
            if isinstance(card, TaskCard) and card not in self.cards:
                self._open_gap(card)

    def dragLeaveEvent(self, event) -> None:
        self._highlight(False)
        self._close_gap()

    def dropEvent(self, event) -> None:
        self._highlight(False)
        event.acceptProposedAction()
        task_id = int(event.mimeData().data(_TASK_MIME_TYPE).data())
        card = event.source()
        held_at = card.held_at if isinstance(card, TaskCard) else QPoint()
        self.task_dropped.emit(task_id, self._status, event.position().toPoint() - held_at)

    def _highlight(self, on: bool) -> None:
        set_state(self, "dropTarget", on)

    def _open_gap(self, card: "TaskCard") -> None:
        """Make room where the card will be, which depends on its priority and date."""
        self._close_gap()
        index = sum(_sort_key(each.task) < _sort_key(card.task) for each in self.cards)
        self._gap = _Gap(card.surface().height())
        self._card_layout.insertWidget(index, self._gap)
        self._empty.hide()

    def _close_gap(self) -> None:
        if self._gap:
            self._card_layout.removeWidget(self._gap)
            self._gap.hide()
            self._gap.deleteLater()
            self._gap = None
            self._empty.setVisible(not self.cards)


class _Gap(QFrame):
    """The place that opens in a column for the card above it."""

    def __init__(self, height: int) -> None:
        super().__init__(objectName="gap")
        self.setFixedHeight(4)
        self._height = motion.Glide(
            self, 150, start=4, on_step=lambda: self.setFixedHeight(round(self._height.value))
        )
        self._full_height = height

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._height.to(self._full_height)


class _Count(QLabel):
    """The number of tasks in a column. It lights up when a card arrives."""

    def __init__(self, color: str) -> None:
        super().__init__("0", objectName="count")
        self._color = color
        self._light = motion.Glide(self, 700)

    def flash(self) -> None:
        self._light.value = 1.0
        self._light.target = 1.0
        self._light.to(0)

    def paintEvent(self, event) -> None:
        if self._light.value:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(mix(RAISED, self._color, self._light.value * 0.6))
            painter.drawRoundedRect(self.rect(), 9, 9)
            painter.setPen(QColor(CREAM))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        else:
            super().paintEvent(event)


class TaskCard(Lifting, ClickableFrame):
    """One task. Click or press Enter to open it; drag or right-click to move it."""

    open_requested = Signal(int)
    move_requested = Signal(int, Status)
    drag_finished = Signal()

    def __init__(self, task: Task, today: date, category_color: str, open_work: int = 0) -> None:
        super().__init__("card")
        self.task = task
        self.shows = (task, today, category_color, open_work)
        self.held_at = QPoint()  # where the mouse holds the card while it is dragged
        self._press_position = None
        self.activated.connect(lambda: self.open_requested.emit(task.id))
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self.setAccessibleName(f"{task.full_title}, {task.priority} priority, {task.status}")

        done = task.status == Status.COMPLETED
        overdue = task.is_overdue(today)
        self.setProperty("done", done)

        labels = QHBoxLayout()
        labels.setSpacing(6)
        labels.addWidget(tag(task.category, category_color))
        labels.addStretch()
        self._priority = PriorityTag(task.priority)
        labels.addWidget(self._priority)

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.addLayout(labels)
        layout.addWidget(plain_label(task.full_title, "cardTitle", wrap=True))

        details = QVBoxLayout()
        details.setSpacing(6)
        if open_work:
            label = plain_label(describe_open_work(task.tracks, open_work), "openWork", wrap=True)
            details.addLayout(_detail("inbox", YELLOW, label))
        if task.calendar_changed:
            label = plain_label("Changed in your calendar", "openWork", wrap=True)
            details.addLayout(_detail("calendar", YELLOW, label))
        if task.waiting:
            label = plain_label("Waiting for someone else", "cardDetail", wrap=True)
            details.addLayout(_detail("users", MUTED, label))
        if task.due_date:
            prefix = "Overdue: was due" if overdue else "Due"
            label = QLabel(f"{prefix} {format_date(task.due_date, today)}", objectName="cardDetail")
            label.setProperty("overdue", overdue)
            details.addLayout(
                _detail("alert" if overdue else "clock", CORAL if overdue else MUTED, label)
            )
        if task.repeat != Repeat.NEVER:
            text = REPEAT_LABELS[task.repeat].replace("Every", "Repeats every")
            if task.next_repeat:
                text = f"Returns to To Do on {format_date(task.next_repeat, today)}"
            details.addLayout(
                _detail("repeat", MUTED, plain_label(text, "cardDetail", wrap=True))
            )
        if details.count():
            line = QFrame(objectName="cardLine")
            line.setFixedHeight(1)
            layout.addSpacing(2)
            layout.addWidget(line)
            layout.addLayout(details)

        self.actions: QWidget | None = None  # created when first needed
        # Only what is late has a colour of its own, so that it stands out.
        self.set_surface(
            CORAL if overdue else HOVER,
            NAVY if done else RAISED,
            (12, 11, 12, 12),
            strength=0.24 if overdue else 0.5,
            is_flat=done,
        )

    def _create_actions(self) -> None:
        # Takes the place of the priority, so that the title stays readable.
        self.actions = QWidget(self)
        layout = QHBoxLayout(self.actions)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        previous = self
        for text, status in _ACTIONS[self.task.status]:
            action = FadingButton(text, "cardAction")
            action.setAccessibleName(f"{text} {self.task.title}")
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.clicked.connect(
                lambda _, status=status: self.move_requested.emit(self.task.id, status)
            )
            action.installEventFilter(self)
            layout.addWidget(action)
            QWidget.setTabOrder(previous, action)  # the Tab key goes from the card to these
            previous = action
        self.actions.adjustSize()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.FocusOut:
            self.update_lift()
        return super().eventFilter(watched, event)

    def is_active(self) -> bool:
        focused = QApplication.focusWidget()
        return super().is_active() or (focused is not None and self.isAncestorOf(focused))

    def leaveEvent(self, event) -> None:
        self.update_lift()

    def _show_lift(self) -> None:
        super()._show_lift()
        self._show_actions(self._lift.target > 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_actions()

    def _show_actions(self, shown: bool) -> None:
        if shown and not self.actions:
            self._create_actions()
        if self.actions:
            self.actions.setVisible(shown)
            self._priority.setVisible(not shown)
            self._place_actions()

    def _place_actions(self) -> None:
        if self.actions:
            surface = self.surface()
            self.actions.move(surface.right() - self.actions.width() - 7, surface.top() + 7)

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
        self._show_actions(False)
        image, offset = _picked_up(motion.snapshot(self))
        drag.setPixmap(image)
        drag.setHotSpot(self._press_position + offset)
        self.held_at = self._press_position
        self._press_position = None
        faded = QGraphicsOpacityEffect(self)
        faded.setOpacity(0.35)
        self.setGraphicsEffect(faded)
        drag.exec(Qt.DropAction.MoveAction)
        self.setGraphicsEffect(None)
        self.drag_finished.emit()

    def mouseReleaseEvent(self, event) -> None:
        if self._press_position is not None and event.button() == Qt.MouseButton.LeftButton:
            self._press_position = None
            self.open_requested.emit(self.task.id)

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


def _picked_up(card: QPixmap) -> tuple[QPixmap, QPoint]:
    """Return a picture of a card tilted above its shadow, and where the card is in it."""
    margin = 16
    size = card.deviceIndependentSize().toSize()
    ratio = card.devicePixelRatio()
    image = QPixmap((size.grownBy(QMargins(margin, margin, margin, margin))) * ratio)
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
    )
    middle = QPoint(margin + size.width() // 2, margin + size.height() // 2)
    painter.setTransform(
        QTransform().translate(middle.x(), middle.y()).rotate(2).translate(-middle.x(), -middle.y())
    )
    area = QRect(QPoint(margin, margin), size)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 16))
    for spread in range(8):
        painter.drawRoundedRect(area.adjusted(spread, 6 + spread, -spread, spread), 12, 12)
    painter.setOpacity(0.94)
    painter.drawPixmap(area.topLeft(), card)
    painter.end()
    return image, QPoint(margin, margin)


def _detail(icon_name: str, color: str, label: QLabel) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(7)
    row.addWidget(picture(pixmap(icon_name, color, 14)))
    row.addWidget(label, stretch=1)
    return row


def _sort_key(task: Task) -> tuple:
    """Highest priority first, then earliest due date, then oldest task."""
    return list(Priority).index(task.priority), task.due_date or date.max, task.id
