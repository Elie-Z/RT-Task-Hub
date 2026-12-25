"""The part of the settings for connecting outside calendars."""

from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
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

from taskhub.core.session_import import ImportMode
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.sync.calendar_feed import FeedError, normalize_url
from taskhub.ui.calendar_sync import CalendarSync
from taskhub.ui.event_dialog import create_reminder_choice
from taskhub.ui.formatting import describe_sync
from taskhub.ui.forms import FormLayout, button_row, delete_button
from taskhub.ui.widgets import button, panel

_IMPORTS_ROLE = Qt.ItemDataRole.UserRole + 1
_HELP = (
    "Events from these calendars appear on the dashboard. This is one-way: changes made "
    "here are not sent back. For coaching cards, publish the calendar with titles, not only "
    "with your availability.\n"
    "•  Google Calendar: Settings, choose the calendar, “Secret address in iCal format”.\n"
    "•  Outlook on the web: Settings, Shared calendars, publish a calendar, copy the ICS link.\n"
    "•  iCloud: share the calendar as a Public Calendar and copy its link.\n"
    "Anyone who has the link can read the calendar, so keep it private. "
    "It is stored only on this computer."
)


_IMPORT_CHOICES = (
    ("Do not make cards", ImportMode.NONE),
    ("Events starting with “Coaching”, ask about others that mention it", ImportMode.MATCHING),
    ("Every event in this calendar", ImportMode.ALL),
)


class CalendarSettings(QWidget):
    """Changes are saved immediately."""

    changed = Signal()  # a calendar was connected or removed

    def __init__(self, calendars: CalendarRepository, sync: CalendarSync) -> None:
        super().__init__()
        self._calendars = calendars
        self._sync = sync

        self.list = QListWidget()
        self.list.setFixedHeight(76)
        self.list.currentRowChanged.connect(self._update_controls)
        self.sync_button = button("Sync now", "sync")
        self.sync_button.clicked.connect(sync.sync_all)
        self.remove_button = delete_button("Remove…")
        self.remove_button.clicked.connect(self._remove)

        self.imports = QComboBox()
        for label, mode in _IMPORT_CHOICES:
            self.imports.addItem(label, mode)
        self.imports.activated.connect(self._set_imports)
        imports_form = FormLayout()
        imports_form.add_row(("&Coaching cards from the selected calendar", self.imports))

        self.empty = QLabel("No calendar is connected yet.", objectName="secondary")
        self._connected = QWidget()
        connected = QVBoxLayout(self._connected)
        connected.setContentsMargins(0, 0, 0, 0)
        connected.setSpacing(12)
        connected.addWidget(self.list)
        connected.addLayout(button_row((self.sync_button, self.remove_button), ()))
        connected.addLayout(imports_form)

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
            field.returnPressed.connect(self.add_button.click)
        form = FormLayout()
        form.add_row(("&Name", self.name), ("&Reminders", self.reminder))
        link = QHBoxLayout()
        link.setSpacing(10)
        link.addWidget(self.url, stretch=1)
        link.addWidget(self.add_button)
        form.add_row(("Link", link))
        self.url.setAccessibleName("Link")

        frame, content = panel(spacing=12)
        content.addWidget(QLabel("Connected calendars", objectName="sectionTitle"))
        content.addWidget(self.empty)
        content.addWidget(self._connected)
        content.addSpacing(6)
        content.addWidget(QLabel("Connect a calendar", objectName="sectionTitle"))
        content.addWidget(help_text)
        content.addLayout(form)
        content.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)

        sync.updated.connect(self.reload)
        self.reload()

    def reload(self) -> None:
        """Show what is currently stored."""
        row = self.list.currentRow()
        self.list.clear()
        for calendar in self._calendars.list_calendars():
            item = QListWidgetItem(f"{calendar.name}: {describe_sync(calendar, date.today())}")
            item.setData(Qt.ItemDataRole.UserRole, calendar.id)
            item.setData(_IMPORTS_ROLE, calendar.imports.value)
            self.list.addItem(item)
        self.list.setCurrentRow(min(max(row, 0), self.list.count() - 1))
        self._update_controls()

    def _update_controls(self) -> None:
        has_calendars = self.list.count() > 0
        self.empty.setVisible(not has_calendars)
        self._connected.setVisible(has_calendars)
        self.sync_button.setEnabled(has_calendars and not self._sync.is_syncing)
        self.sync_button.setText(" Syncing…" if self._sync.is_syncing else " Sync now")
        item = self.list.currentItem()
        self.remove_button.setEnabled(item is not None)
        self.imports.setEnabled(item is not None)
        mode = item.data(_IMPORTS_ROLE) if item else ImportMode.NONE
        self.imports.setCurrentIndex(
            next(i for i, (_, each) in enumerate(_IMPORT_CHOICES) if each == mode)
        )
        self.add_button.setEnabled(bool(self.name.text().strip() and self.url.text().strip()))

    def _add(self) -> None:
        try:
            url = normalize_url(self.url.text())
        except FeedError as error:
            QMessageBox.warning(self, "Connect calendar", str(error))
            return
        self._calendars.add_calendar(self.name.text(), url, self.reminder.currentData())
        self.reload()
        self.list.setCurrentRow(self.list.count() - 1)
        self.name.clear()
        self.url.clear()
        self.changed.emit()
        self._sync.sync_all()

    def _set_imports(self, index: int) -> None:
        calendar_id = self.list.currentItem().data(Qt.ItemDataRole.UserRole)
        self._calendars.set_imports(calendar_id, _IMPORT_CHOICES[index][1], date.today())
        self.reload()
        self._sync.sync_all()  # the cards are made from what this downloads

    def _remove(self) -> None:
        answer = QMessageBox.question(
            self,
            "Remove calendar",
            "Stop syncing this calendar and remove its events from this app? "
            "The original calendar and the cards made from it are not changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._calendars.delete_calendar(self.list.currentItem().data(Qt.ItemDataRole.UserRole))
            self.reload()
            self.changed.emit()
