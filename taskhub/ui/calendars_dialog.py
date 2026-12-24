"""Window for connecting outside calendars."""

from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QWidget,
)

from taskhub.core.session_import import ImportMode
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.sync.calendar_feed import FeedError, normalize_url
from taskhub.ui.calendar_sync import CalendarSync
from taskhub.ui.event_dialog import create_reminder_choice
from taskhub.ui.formatting import describe_sync
from taskhub.ui.forms import FormLayout, button_row, delete_button, dialog_layout
from taskhub.ui.widgets import button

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


class CalendarsDialog(QDialog):
    """Changes are saved immediately."""

    def __init__(self, parent: QWidget, calendars: CalendarRepository, sync: CalendarSync) -> None:
        super().__init__(parent)
        self._calendars = calendars
        self._sync = sync
        self.setWindowTitle("Sync calendars")
        self.setMinimumWidth(600)

        self.list = QListWidget()
        self.list.setFixedHeight(76)
        self.list.currentRowChanged.connect(self._update_controls)
        self.sync_button = button("Sync now", "sync")
        self.sync_button.setAutoDefault(False)
        self.sync_button.clicked.connect(sync.sync_all)
        self.remove_button = delete_button("Remove…")
        self.remove_button.clicked.connect(self._remove)

        self.imports = QComboBox()
        for label, mode in _IMPORT_CHOICES:
            self.imports.addItem(label, mode)
        self.imports.activated.connect(self._set_imports)
        imports_form = FormLayout()
        imports_form.add_row(("&Coaching cards from the selected calendar", self.imports))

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
        form = FormLayout()
        form.add_row(("&Name", self.name), ("&Reminders", self.reminder))
        form.add_row(("&Link", self.url))

        close_button = QPushButton("Close")
        close_button.setAutoDefault(False)
        close_button.clicked.connect(self.accept)

        layout = dialog_layout(self, "calendar", "See outside calendars next to your own events.")
        layout.setSpacing(12)
        layout.addWidget(QLabel("Connected calendars", objectName="sectionTitle"))
        layout.addWidget(self.list)
        layout.addLayout(button_row((self.sync_button, self.remove_button), ()))
        layout.addLayout(imports_form)
        layout.addSpacing(6)
        layout.addWidget(QLabel("Connect a calendar", objectName="sectionTitle"))
        layout.addWidget(help_text)
        layout.addLayout(form)
        layout.addSpacing(6)
        layout.addLayout(button_row((), (close_button, self.add_button)))

        sync.updated.connect(self._reload)
        self._reload()

    def _reload(self) -> None:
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
        self._reload()
        self.list.setCurrentRow(self.list.count() - 1)
        self.name.clear()
        self.url.clear()
        self._sync.sync_all()

    def _set_imports(self, index: int) -> None:
        calendar_id = self.list.currentItem().data(Qt.ItemDataRole.UserRole)
        self._calendars.set_imports(calendar_id, _IMPORT_CHOICES[index][1], date.today())
        self._reload()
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
            self._reload()
