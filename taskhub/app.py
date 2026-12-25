"""Application startup: opens the database and shows the window."""

import ctypes
import sqlite3
import sys
import traceback
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from taskhub import APP_NAME, __version__, single_instance
from taskhub.config import DATABASE_FILENAME, data_directory, database_path
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.coaching_repository import CoachingRepository
from taskhub.database.connection import open_database
from taskhub.database.engagement_repository import EngagementRepository
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.database.link_repository import LinkRepository
from taskhub.database.migrations import DatabaseVersionError
from taskhub.database.notices import clear_notice, read_notice
from taskhub.database.session_import import SessionImport
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.sync.calendar_feed import parse_events
from taskhub.ui.icon import create_icon
from taskhub.ui.main_window import MainWindow
from taskhub.ui.theme import apply_theme

# Read by the launcher after an update, to try a new version before using it.
SELF_CHECK_OPTION = "--self-check"

_SAMPLE_CALENDAR = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:sample
BEGIN:VEVENT
UID:1
DTSTART;TZID=America/New_York:20260105T090000
RRULE:FREQ=DAILY
SUMMARY:Sample
END:VEVENT
END:VCALENDAR
"""


def run() -> int:
    """Run the application and return its exit code."""
    if SELF_CHECK_OPTION in sys.argv:
        return _self_check()

    # Windows groups the window with the shortcut that has the same ID.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RTTaskHub")
    app = _create_application()
    if not single_instance.acquire(single_instance.app_lock()):
        QMessageBox.information(
            None, APP_NAME, f"{APP_NAME} is already open. Look for it on the taskbar."
        )
        return 0
    sys.excepthook = _show_unexpected_error

    path = database_path()
    try:
        connection = open_database(path)
    except (sqlite3.Error, OSError, DatabaseVersionError) as error:
        QMessageBox.critical(
            None,
            APP_NAME,
            f"The task database could not be opened. It has not been replaced or reset.\n\n"
            f"{error}\n\nFile: {path}",
        )
        return 1

    with closing(connection):
        window = _create_window(connection)
        window.show()
        window.start_background_work()
        # Once app.exec() runs. Before that, closing the window would not end the program.
        QTimer.singleShot(0, lambda: _show_notice(window, connection))
        return app.exec()


def _show_notice(window: MainWindow, connection: sqlite3.Connection) -> None:
    if notice := read_notice(connection):
        QMessageBox.information(window, APP_NAME, notice)
        clear_notice(connection)


def _create_application() -> QApplication:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(create_icon())
    apply_theme(app)
    return app


def _create_window(connection: sqlite3.Connection) -> MainWindow:
    return MainWindow(
        TaskRepository(connection),
        CategoryRepository(connection),
        CalendarRepository(connection),
        TeamRepository(connection),
        CoachingRepository(connection),
        EscalationRepository(connection),
        EngagementRepository(connection),
        LinkRepository(connection),
        SessionImport(connection),
    )


def _self_check() -> int:
    """Start up with a copy of the user's database, without showing anything.

    Returns 0 if everything works. The real database is only read.
    """
    try:
        app = _create_application()  # noqa: F841 (windows need it to exist)
        with TemporaryDirectory() as folder:
            copy = Path(folder) / DATABASE_FILENAME
            if database_path().exists():
                source = f"{database_path().absolute().as_uri()}?mode=ro"
                with (
                    closing(sqlite3.connect(source, uri=True)) as original,
                    closing(sqlite3.connect(copy)) as target,
                ):
                    original.backup(target)
            with closing(open_database(copy)) as connection:
                _create_window(connection)
        # Also proves that the time zone data was packaged.
        if not parse_events(_SAMPLE_CALENDAR, date(2026, 1, 10)):
            raise RuntimeError("Calendars cannot be read.")
    except Exception:
        log = data_directory() / "self-check.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(traceback.format_exc(), encoding="utf-8")
        return 1
    return 0


def _show_unexpected_error(error_type, error, error_traceback) -> None:
    """Tell the user when an action fails; a packaged app has no console."""
    sys.__excepthook__(error_type, error, error_traceback)
    QMessageBox.critical(
        None,
        APP_NAME,
        f"Something went wrong, and your last change may not have been saved.\n\n{error}",
    )
