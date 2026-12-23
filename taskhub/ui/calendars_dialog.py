"""Window for connecting outside calendars."""

from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from taskhub.database.calendar_repository import CalendarRepository
from taskhub.sync.calendar_feed import FeedError, normalize_url
from taskhub.ui.calendar_sync import CalendarSync
from taskhub.ui.event_dialog import create_reminder_choice
from taskhub.ui.formatting import describe_sync

_HELP = (
    "Events from these calendars appear on the dashboard. This is one-way: changes made "
    "here are not sent back.\n\n"
    "Where to find the link:\n"
    "•  Google Calendar: Settings, choose the calendar, “Secret address in iCal format”.\n"
    "•  Outlook on the web: Settings, Shared calendars, publish a calendar, copy the ICS link.\n"
    "•  iCloud: share the calendar as a Public Calendar and copy its link.\n\n"
    "Anyone who has the link can read the calendar, so keep it private. "
    "It is stored only on this computer."
)


class CalendarsDialog(QDialog):
    """Changes are saved immediately."""

    def __init__(self, parent: QWidget, calendars: CalendarRepository, sync: CalendarSync) -> None:
        super().__init__(parent)
        self._calendars = calendars
        self._sync = sync
        self.setWindowTitle("Sync calendars")
        self.setMinimumWidth(560)

        self.list = QListWidget()
        self.list.setFixedHeight(110)
        self.list.currentRowChanged.connect(self._update_controls)
        self.sync_button = QPushButton("Sync now")
        self.sync_button.setAutoDefault(False)
        self.sync_button.clicked.connect(sync.sync_all)
        self.remove_button = QPushButton("Remove…", objectName="danger")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self._remove)
        list_buttons = QHBoxLayout()
        list_buttons.addWidget(self.sync_button)
        list_buttons.addWidget(self.remove_button)
        list_buttons.addStretch()

        help_text = QLabel(_HELP, objectName="secondary")
        help_text.setTextFormat(Qt.TextFormat.PlainText)
        help_text.setWordWrap(True)

        self.name = QLineEdit()
        self.name.setPlaceholderText("For example: Work")
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.reminder = create_reminder_choice()
        self.add_button = QPushButton("Connect calendar", objectName="primary")
        self.add_button.clicked.connect(self._add)
        for field in (self.name, self.url):
            field.textChanged.connect(self._update_controls)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(16)
        form.addRow("&Name", self.name)
        form.addRow("&Link", self.url)
        form.addRow("&Reminders", self.reminder)

        close_button = QPushButton("Close")
        close_button.setAutoDefault(False)
        close_button.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(close_button)
        bottom.addWidget(self.add_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Connected calendars", objectName="sectionTitle"))
        layout.addWidget(self.list)
        layout.addLayout(list_buttons)
        layout.addSpacing(6)
        layout.addWidget(QLabel("Connect a calendar", objectName="sectionTitle"))
        layout.addWidget(help_text)
        layout.addLayout(form)
        layout.addLayout(bottom)

        sync.updated.connect(self._reload)
        self._reload()

    def _reload(self) -> None:
        row = self.list.currentRow()
        self.list.clear()
        for calendar in self._calendars.list_calendars():
            item = QListWidgetItem(f"{calendar.name}: {describe_sync(calendar, date.today())}")
            item.setData(Qt.ItemDataRole.UserRole, calendar.id)
            self.list.addItem(item)
        self.list.setCurrentRow(min(max(row, 0), self.list.count() - 1))
        self._update_controls()

    def _update_controls(self) -> None:
        has_calendars = self.list.count() > 0
        self.sync_button.setEnabled(has_calendars and not self._sync.is_syncing)
        self.sync_button.setText("Syncing…" if self._sync.is_syncing else "Sync now")
        self.remove_button.setEnabled(self.list.currentItem() is not None)
        self.add_button.setEnabled(bool(self.name.text().strip() and self.url.text().strip()))

    def _add(self) -> None:
        try:
            url = normalize_url(self.url.text())
        except FeedError as error:
            QMessageBox.warning(self, "Connect calendar", str(error))
            return
        self._calendars.add_calendar(self.name.text(), url, self.reminder.currentData())
        self.name.clear()
        self.url.clear()
        self._sync.sync_all()

    def _remove(self) -> None:
        answer = QMessageBox.question(
            self,
            "Remove calendar",
            "Stop syncing this calendar and remove its events from this app? "
            "The original calendar is not changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._calendars.delete_calendar(self.list.currentItem().data(Qt.ItemDataRole.UserRole))
            self._reload()
