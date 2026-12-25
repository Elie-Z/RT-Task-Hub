"""A read-only table in which each row stands for one stored record."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from taskhub.ui.icons import icon
from taskhub.ui.theme import CREAM, DISPLAY_FONT, HOVER, MUTED, RAISED, ROW_LINE
from taskhub.ui.widgets import FadingButton, chip_width, paint_chip, panel

_GROUP_HEIGHT = 30
_PADDING = 12
# Narrower than this, the actions cover the end of the row instead of having room of their own.
_ROOM_FOR_ACTIONS = 780


@dataclass(frozen=True)
class _Action:
    text: str | Callable[[Any], str]
    button: FadingButton
    is_available: Callable[[Any], bool]

    def text_for(self, record: Any) -> str:
        return self.text(record) if callable(self.text) else self.text


class RecordTable(QTableWidget):
    """Double-click or press Enter to open a record.

    The row under the mouse, or else the selected row, shows what can be done with it.
    The `flexible` columns share the space left over by the others.
    """

    open_requested = Signal(object)

    def __init__(
        self,
        columns: Sequence[str],
        flexible: Sequence[str],
        empty_text: str,
        row_height: int = 44,
    ) -> None:
        super().__init__(0, len(columns) + 1)  # the last column makes room for the actions
        self._records: list[Any] = []
        self._groups: list[str | None] = []
        self._actions: list[_Action] = []
        self._actions_width = 0
        self._empty_text = empty_text
        self._row_height = row_height
        self.hovered_row = -1
        self.details_below: dict[int, Sequence[int]] = {}
        self.setHorizontalHeaderLabels([*columns, ""])
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for column in flexible:
            header.setSectionResizeMode(columns.index(column), QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(len(columns), QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(0)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        self.verticalHeader().hide()
        self.setItemDelegate(RowDelegate(self))
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.doubleClicked.connect(self._open_selected)
        self.itemSelectionChanged.connect(self._update_actions)

        self._bar = QWidget(self.viewport())
        self._bar.setAutoFillBackground(True)
        self._bar.hide()
        layout = QHBoxLayout(self._bar)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(5)

    def show_below(self, column: int, details: Sequence[int]) -> None:
        """Show the texts of some columns as a second line in another column."""
        self.details_below[column] = details
        for hidden in details:
            self.hideColumn(hidden)

    def add_action(
        self,
        text: str | Callable[[Any], str],
        icon_name: str,
        run: Callable[[Any], None],
        is_available: Callable[[Any], bool] = lambda record: True,
    ) -> FadingButton:
        """Add something that can be done with a record, as a button on its row.

        The first action that is available shows its text, and the others only their icon.
        """
        button = FadingButton(name="rowAction")
        button.setIcon(icon(icon_name))
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # a click leaves it in the table
        button.setEnabled(False)
        button.clicked.connect(lambda: self._run(run))
        self._bar.layout().addWidget(button)
        self._actions.append(_Action(text, button, is_available))
        return button

    def selected_record(self) -> Any | None:
        rows = self.selectionModel().selectedRows()
        return self._records[rows[0].row()] if rows else None

    def record(self, row: int) -> Any:
        return self._records[row]

    def group_above(self, row: int) -> str | None:
        return self._groups[row]

    def show_records(
        self,
        records: Sequence[Any],
        cells: Sequence[Sequence[tuple[str, str | None]]],
        groups: Sequence[str] | None = None,
    ) -> None:
        """Show records, each with its cells as (text, colour or None).

        `groups` names the group of each record, shown above the first one of the group.
        The selection stays on the same record if it is still shown.
        """
        groups = groups or [None] * len(records)
        selected = self.selected_record()
        self.clearSelection()
        self.hovered_row = -1
        self._records = list(records)
        self._groups = [
            group if index == 0 or group != groups[index - 1] else None
            for index, group in enumerate(groups)
        ]
        self.setRowCount(len(records))
        for row, row_cells in enumerate(cells):
            extra = _GROUP_HEIGHT if self._groups[row] else 0
            self.setRowHeight(row, self._row_height + extra)
            for column, (text, color) in enumerate(row_cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if color:
                    item.setForeground(QColor(color))
                self.setItem(row, column, item)
            for column, details in self.details_below.items():
                texts = [row_cells[each][0] for each in (column, *details)]
                self.item(row, column).setToolTip("\n".join(filter(None, texts)))
            if selected and _key(records[row]) == _key(selected):
                self.selectRow(row)
        self._actions_width = max(map(self._width_of_actions, records), default=0)
        self._make_room()
        self._find_hovered_row()
        self._update_actions()

    def _run(self, run: Callable[[Any], None]) -> None:
        row = self._active_row()
        self.selectRow(row)
        run(self._records[row])

    def _active_row(self) -> int:
        if self.hovered_row >= 0:
            return self.hovered_row
        rows = self.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _update_actions(self) -> None:
        """Move the buttons to the active row, and show the ones that make sense there."""
        row = self._active_row()
        record = self._records[row] if 0 <= row < len(self._records) else None
        is_first = True
        for action in self._actions:
            available = record is not None and action.is_available(record)
            action.button.setEnabled(available)
            action.button.setVisible(available)
            if available:
                text = action.text_for(record)
                action.button.setText(f" {text}" if is_first else "")
                action.button.setToolTip("" if is_first else text)
                action.button.setAccessibleName(text)
                is_first = False
        self._bar.setVisible(not is_first)
        if not is_first:
            is_selected = self.selectionModel().isRowSelected(row, QModelIndex())
            palette = self._bar.palette()
            palette.setColor(self._bar.backgroundRole(), QColor(row_color(is_selected)))
            self._bar.setPalette(palette)
            self._place_actions(row)

    def _place_actions(self, row: int) -> None:
        group = _GROUP_HEIGHT if self._groups[row] else 0
        width = self._bar.sizeHint().width()
        self._bar.setGeometry(
            self.viewport().width() - width,
            self.rowViewportPosition(row) + group,
            width,
            self.rowHeight(row) - group - 1,
        )

    def _width_of_actions(self, record: Any) -> int:
        """Estimate the width without showing the buttons."""
        available = [a for a in self._actions if a.is_available(record)]
        if not available:
            return 0
        text = self.fontMetrics().horizontalAdvance(available[0].text_for(record))
        return 16 + text + 52 + 39 * (len(available) - 1)

    def _make_room(self) -> None:
        has_room = self.viewport().width() >= _ROOM_FOR_ACTIONS
        self.setColumnWidth(self.columnCount() - 1, self._actions_width if has_room else 0)

    def _find_hovered_row(self) -> None:
        position = self.viewport().mapFromGlobal(QCursor.pos())
        inside = self.underMouse() and self.viewport().rect().contains(position)
        self._set_hovered_row(self.rowAt(position.y()) if inside else -1)

    def _set_hovered_row(self, row: int) -> None:
        if row != self.hovered_row:
            before, self.hovered_row = self.hovered_row, row
            for changed in (before, row):
                if changed >= 0:
                    top = self.rowViewportPosition(changed)
                    self.viewport().update(
                        0, top, self.viewport().width(), self.rowHeight(changed)
                    )
            self._update_actions()

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        self._set_hovered_row(self.rowAt(event.position().toPoint().y()))

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._set_hovered_row(-1)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self._find_hovered_row()
        self._update_actions()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._make_room()
        self._update_actions()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._records:
            painter = QPainter(self.viewport())
            painter.setPen(QColor(MUTED))
            painter.drawText(
                self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, self._empty_text
            )

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._open_selected()
        else:
            super().keyPressEvent(event)

    def _open_selected(self) -> None:
        record = self.selected_record()
        if record is not None:
            self.open_requested.emit(record)


class RowDelegate(QStyledItemDelegate):
    """Draws the cells. A cell with a colour is drawn as a label in that colour."""

    def __init__(self, table: RecordTable) -> None:
        super().__init__(table)
        self._table = table

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        area = QRect(option.rect)
        row = index.row()
        if group := self._table.group_above(row):
            if self._table.horizontalHeader().visualIndex(index.column()) == 0:
                painter.setPen(QColor(MUTED))
                painter.setFont(QFont(DISPLAY_FONT, 10, QFont.Weight.DemiBold))
                heading = QRect(area.left() + _PADDING, area.top(), 300, _GROUP_HEIGHT)
                painter.drawText(heading, Qt.AlignmentFlag.AlignVCenter, group)
            area.setTop(area.top() + _GROUP_HEIGHT)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if is_selected or row == self._table.hovered_row:
            painter.fillRect(area, QColor(row_color(is_selected)))
        painter.fillRect(area.left(), area.bottom(), area.width(), 1, QColor(ROW_LINE))
        painter.setFont(option.font)
        self.paint_cell(painter, area.adjusted(_PADDING, 0, -4, -1), index)
        painter.restore()

    def paint_cell(self, painter: QPainter, area: QRect, index) -> None:
        text = index.data() or ""
        color = index.data(Qt.ItemDataRole.ForegroundRole)
        if color and text:
            paint_chip(painter, area, text, color.color().name())
        elif index.column() in self._table.details_below:
            columns = self._table.details_below[index.column()]
            details = [index.siblingAtColumn(column).data() for column in columns]
            draw_two_lines(painter, area, text, "  ·  ".join(filter(None, details)))
        else:
            draw_line(painter, area, text, CREAM)

    def sizeHint(self, option, index) -> QSize:
        text = index.data() or ""
        if index.data(Qt.ItemDataRole.ForegroundRole):
            width = chip_width(text, option.font)
        else:
            width = option.fontMetrics.horizontalAdvance(text)
        return QSize(width + _PADDING + 12, 44)


def draw_line(painter: QPainter, area: QRect, text: str, color: str) -> None:
    """Draw one line of text, shortened with "…" when there is not enough room."""
    painter.setPen(QColor(color))
    text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, area.width())
    painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine, text)


def draw_two_lines(painter: QPainter, area: QRect, title: str, details: str) -> None:
    middle = area.center().y()
    font = painter.font()
    title_font = QFont(font)
    title_font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(title_font)
    top = middle - 20 if details else middle - 10
    draw_line(painter, QRect(area.left(), top, area.width(), 21), title, CREAM)
    painter.setFont(font)
    draw_line(painter, QRect(area.left(), middle + 1, area.width(), 20), details, MUTED)


def row_color(is_selected: bool) -> str:
    return HOVER if is_selected else RAISED


def _key(record: Any) -> Any:
    return getattr(record, "key", None) or record.id


def record_panel(
    title: str, summary: QLabel, header_controls: tuple[QWidget, ...], table: RecordTable
) -> QFrame:
    header = QHBoxLayout()
    header.addWidget(QLabel(title, objectName="sectionTitle"))
    header.addSpacing(8)
    header.addWidget(summary)
    header.addStretch()
    for control in header_controls:
        header.addWidget(control)

    frame, layout = panel(spacing=12)
    layout.addLayout(header)
    layout.addWidget(table)
    return frame
