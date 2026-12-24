"""Keeps outside calendars up to date without freezing the window."""

from datetime import date, datetime
from threading import Thread

from PySide6.QtCore import QObject, QTimer, Signal

from taskhub.core.events import ExternalCalendar
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.sync.calendar_feed import FeedError, fetch_events

_SYNC_INTERVAL_MS = 15 * 60_000


class CalendarSync(QObject):
    """Downloads on background threads, and saves on the main one.

    SQLite connections belong to the thread that opened them, so the threads
    only download and hand over the result through a signal.
    """

    updated = Signal()  # events or sync status changed
    synced = Signal(int)  # calendar ID, after new events were stored
    _downloaded = Signal(int, object)  # calendar ID, list of events or FeedError

    def __init__(self, calendars: CalendarRepository, parent: QObject) -> None:
        super().__init__(parent)
        self._calendars = calendars
        self._in_progress: set[int] = set()
        self._downloaded.connect(self._save)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.sync_all)

    def start(self) -> None:
        self.sync_all()
        self._timer.start(_SYNC_INTERVAL_MS)

    @property
    def is_syncing(self) -> bool:
        return bool(self._in_progress)

    def sync_all(self) -> None:
        for calendar in self._calendars.list_calendars():
            if calendar.id not in self._in_progress:
                self._in_progress.add(calendar.id)
                # A daemon thread never keeps the application from closing.
                Thread(target=self._download, args=(calendar,), daemon=True).start()
        self.updated.emit()

    def _download(self, calendar: ExternalCalendar) -> None:
        try:
            result = fetch_events(calendar.url, date.today())
        except FeedError as error:
            result = error
        except Exception:
            result = FeedError("The calendar could not be read.")
        try:
            self._downloaded.emit(calendar.id, result)
        except RuntimeError:
            pass  # the application was closed in the meantime

    def _save(self, calendar_id: int, result: object) -> None:
        self._in_progress.discard(calendar_id)
        if isinstance(result, FeedError):
            self._calendars.save_sync_error(calendar_id, str(result))
        else:
            self._calendars.save_synced_events(calendar_id, result, datetime.now())
            self.synced.emit(calendar_id)
        self.updated.emit()
