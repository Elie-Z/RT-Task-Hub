"""Shows event reminders while the application is running."""

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSystemTrayIcon,
    QWidget,
)

from taskhub.database.calendar_repository import CalendarRepository
from taskhub.ui.formatting import describe_start
from taskhub.ui.icons import pixmap
from taskhub.ui.theme import INK
from taskhub.ui.widgets import picture

_CHECK_INTERVAL_MS = 20_000
_NOTIFICATION_MS = 10_000
_MAX_LINES = 5


class ReminderBar(QFrame):
    """A bar that stays until dismissed, alongside a Windows notification.

    Windows notifications disappear by themselves and can be switched off, so
    they are not relied on alone.
    """

    def __init__(self, calendars: CalendarRepository, parent: QWidget) -> None:
        super().__init__(parent, objectName="reminders")
        self._calendars = calendars
        self._lines: list[str] = []
        self.hide()

        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setWordWrap(True)
        dismiss_button = QPushButton("Dismiss")
        dismiss_button.clicked.connect(self.dismiss)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 8, 24, 8)
        layout.setSpacing(12)
        layout.addWidget(picture(pixmap("bell", INK)))
        layout.addWidget(self.text, stretch=1)
        layout.addWidget(dismiss_button)

        self._tray_icon = QSystemTrayIcon(QApplication.windowIcon(), self)
        self._tray_icon.setToolTip(QApplication.applicationName())
        self._tray_icon.messageClicked.connect(self._show_window)
        self._tray_icon.activated.connect(self._show_window)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check)

    def start(self) -> None:
        self._tray_icon.show()
        self.check()
        self._timer.start(_CHECK_INTERVAL_MS)

    def stop(self) -> None:
        self._timer.stop()
        self._tray_icon.hide()

    def check(self) -> None:
        now = datetime.now()
        new_lines = [
            f"{event.title}: {describe_start(event, now)}"
            for event in self._calendars.take_due_reminders(now)
        ]
        if not new_lines:
            return
        self._lines = (self._lines + new_lines)[-_MAX_LINES:]
        self.text.setText("\n".join(self._lines))
        self.show()
        self._tray_icon.showMessage(
            "Reminder",
            "\n".join(new_lines[-_MAX_LINES:]),
            QSystemTrayIcon.MessageIcon.Information,
            _NOTIFICATION_MS,
        )
        QApplication.alert(self.window())

    def dismiss(self) -> None:
        self._lines = []
        self.hide()

    def _show_window(self) -> None:
        window = self.window()
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()
