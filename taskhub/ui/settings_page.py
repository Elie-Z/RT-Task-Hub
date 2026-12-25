"""Settings page: where the data is, the categories and the connected calendars."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.category_repository import CategoryRepository
from taskhub.ui.calendar_settings import CalendarSettings
from taskhub.ui.calendar_sync import CalendarSync
from taskhub.ui.category_settings import CategorySettings
from taskhub.ui.icons import icon
from taskhub.ui.theme import CREAM, MINT, MUTED, YELLOW
from taskhub.ui.widgets import button, panel

_COPIED_MS = 1500


class SettingsPage(QWidget):
    def __init__(
        self,
        database: Path,
        categories: CategoryRepository,
        calendars: CalendarRepository,
        sync: CalendarSync,
    ) -> None:
        super().__init__()
        self.data = DataLocation(database)
        self.categories = CategorySettings(categories)
        self.calendars = CalendarSettings(calendars, sync)

        lists = QHBoxLayout()
        lists.setSpacing(14)
        lists.addWidget(self.categories, stretch=2)
        lists.addWidget(self.calendars, stretch=5)
        content = QWidget(objectName="scrollContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(14)
        content_layout.addWidget(self.data)
        content_layout.addLayout(lists)
        content_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 4, 24, 24)
        layout.addWidget(scroll)

        for choice in self.findChildren(QComboBox):
            choice.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        # Scrolling the page must not change a setting that passes under the mouse.
        if event.type() == QEvent.Type.Wheel:
            event.ignore()  # hands it on to the page
            return True
        return super().eventFilter(watched, event)


class DataLocation(QWidget):
    """The path of the database as breadcrumbs. Click a folder to open it."""

    def __init__(self, database: Path) -> None:
        super().__init__()
        self._database = database.absolute()
        # From the drive down to the folder of the database
        self._folders = [*reversed(self._database.parent.parents), self._database.parent]

        links = [
            f'<a href="{index}" style="color: {CREAM}; text-decoration: none;">'
            f"{escape(folder.name or folder.drive or str(folder))}</a>"
            for index, folder in enumerate(self._folders)
        ]
        file_name = f'<span style="color: {YELLOW};">{escape(self._database.name)}</span>'
        separator = f' <span style="color: {MUTED};">&nbsp;›&nbsp;</span> '
        self.path = QLabel(separator.join([*links, file_name]))
        self.path.setTextFormat(Qt.TextFormat.RichText)
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.path.setWordWrap(True)
        self.path.setAccessibleName(f"Stored in {self._database}")
        self.path.setToolTip("Click a folder to open it")
        self.path.linkActivated.connect(lambda index: self._open(self._folders[int(index)]))

        self.open_button = button("Open folder", "external")
        self.open_button.clicked.connect(lambda: self._open(self._database.parent))
        self.copy_button = button("Copy path", "copy")
        self.copy_button.clicked.connect(self._copy)
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(_COPIED_MS)
        self._copied_timer.timeout.connect(self._reset_copy_button)
        help_text = QLabel(
            "Everything you enter is in this one file on this computer. To back it up, close "
            "the application and copy the file to a safe place.",
            objectName="secondary",
        )
        help_text.setWordWrap(True)

        header = QHBoxLayout()
        header.addWidget(QLabel("Where your data is stored", objectName="sectionTitle"))
        header.addStretch()
        header.addWidget(self.copy_button)
        header.addWidget(self.open_button)
        frame, content = panel()
        content.addLayout(header)
        content.addWidget(self.path)
        content.addWidget(help_text)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)

    def _open(self, folder: Path) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            QMessageBox.warning(self, "Open folder", f"Windows could not open {folder}.")

    def _copy(self) -> None:
        QApplication.clipboard().setText(str(self._database))
        self.copy_button.setIcon(icon("check", MINT))
        self.copy_button.setText(" Copied")
        self._copied_timer.start()

    def _reset_copy_button(self) -> None:
        self.copy_button.setIcon(icon("copy"))
        self.copy_button.setText(" Copy path")
