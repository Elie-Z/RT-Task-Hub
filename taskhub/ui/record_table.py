"""A read-only table in which each row stands for one stored record."""

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from taskhub.ui.icons import dot
from taskhub.ui.widgets import panel

class RecordTable(QTableWidget):
    """Double-click or press Enter to open a record.

    The `flexible` columns share the space left over by the others.
    """

    open_requested = Signal(object)

    def __init__(self, columns: Sequence[str], flexible: Sequence[str]) -> None:
        super().__init__(0, len(columns))
        self._records: list[Any] = []
        self.setHorizontalHeaderLabels(columns)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for column in flexible:
            header.setSectionResizeMode(columns.index(column), QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setHighlightSections(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(40)
        self.setIconSize(QSize(8, 8))
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.doubleClicked.connect(self._open_selected)

    def selected_record(self) -> Any | None:
        rows = self.selectionModel().selectedRows()
        return self._records[rows[0].row()] if rows else None

    def show_records(
        self, records: Sequence[Any], cells: Sequence[Sequence[tuple[str, str | None]]]
    ) -> None:
        """Show records, each with its cells as (text, colour or None).

        The selection stays on the same record if it is still shown.
        """
        selected = self.selected_record()
        self.clearSelection()
        self._records = list(records)
        self.setRowCount(len(records))
        for row, row_cells in enumerate(cells):
            for column, (text, color) in enumerate(row_cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if color:
                    item.setForeground(QColor(color))
                    item.setIcon(dot(color, 8))
                self.setItem(row, column, item)
            if selected and _key(records[row]) == _key(selected):
                self.selectRow(row)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._open_selected()
        else:
            super().keyPressEvent(event)

    def _open_selected(self) -> None:
        record = self.selected_record()
        if record is not None:
            self.open_requested.emit(record)


def _key(record: Any) -> Any:
    return getattr(record, "key", None) or record.id


def record_panel(
    title: str,
    summary: QLabel,
    header_controls: tuple[QWidget, ...],
    table: RecordTable,
    actions: tuple[QPushButton, ...],
) -> QFrame:
    header = QHBoxLayout()
    header.addWidget(QLabel(title, objectName="sectionTitle"))
    header.addSpacing(8)
    header.addWidget(summary)
    header.addStretch()
    for control in header_controls:
        header.addWidget(control)
    footer = QHBoxLayout()
    for button in actions:
        footer.addWidget(button)
    footer.addStretch()
    footer.addWidget(QLabel("Double-click a row to edit it", objectName="secondary"))

    frame, layout = panel(spacing=12)
    layout.addLayout(header)
    layout.addWidget(table)
    layout.addLayout(footer)
    return frame
