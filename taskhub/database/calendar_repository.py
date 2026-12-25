"""Reading and writing calendar events, synced calendars and reminders."""

import sqlite3
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from taskhub.core.events import REMINDER_GRACE, CalendarEvent, ExternalCalendar
from taskhub.core.session_import import ImportMode
from taskhub.database.transaction import transaction

# Reminders shown longer ago than this can no longer come up again.
_KEEP_SHOWN_REMINDERS = timedelta(days=60)

# An event of the user that is also in a synced calendar, usually because it was added to
# Outlook from here. Nothing else tells them apart, since Outlook gives it an identifier
# only when it is saved there.
_SAME_EVENT = """
    events.title = external_events.title AND events.starts_at = external_events.starts_at
    AND events.ends_at = external_events.ends_at AND events.all_day = external_events.all_day
"""

# An event that is in both is listed once, as the user's own, which can be edited.
_SELECT_EVENTS = f"""
    SELECT * FROM (
        SELECT id, title, starts_at, ends_at, all_day, notes, NULL AS location,
               reminder_minutes, NULL AS calendar, NULL AS uid, NULL AS task_id,
               done, '' AS occurrence
        FROM events
        UNION ALL
        SELECT NULL, external_events.title, starts_at, ends_at, all_day, NULL, location,
               calendars.reminder_minutes, calendars.name,
               calendars.id || '|' || external_events.uid, event_links.task_id,
               0, external_events.occurrence
        FROM external_events
        JOIN calendars ON calendars.id = external_events.calendar_id
        LEFT JOIN event_links ON event_links.uid = external_events.uid
            AND event_links.occurrence = external_events.occurrence
        WHERE NOT EXISTS (SELECT 1 FROM events WHERE {_SAME_EVENT})
    )
"""


class CalendarRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # Events

    def list_events(self, first_day: date, last_day: date) -> list[CalendarEvent]:
        """Return every event taking place between two days, both included."""
        rows = self._connection.execute(
            f"""
            {_SELECT_EVENTS}
            WHERE starts_at < ? AND (ends_at > ? OR starts_at >= ?)
            ORDER BY all_day DESC, starts_at, title
            """,
            (
                _to_text(datetime.combine(last_day + timedelta(days=1), time())),
                _to_text(datetime.combine(first_day, time())),
                _to_text(datetime.combine(first_day, time())),
            ),
        )
        return [_to_event(row) for row in rows]

    def add_event(self, event: CalendarEvent) -> int:
        """Store a new event and return its ID."""
        cursor = self._connection.execute(
            """
            INSERT INTO events (title, starts_at, ends_at, all_day, notes, reminder_minutes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            _event_values(event),
        )
        return cursor.lastrowid

    def update_event(self, event_id: int, event: CalendarEvent) -> None:
        self._connection.execute(
            """
            UPDATE events
            SET title = ?, starts_at = ?, ends_at = ?, all_day = ?, notes = ?,
                reminder_minutes = ?
            WHERE id = ?
            """,
            (*_event_values(event), event_id),
        )

    def save_meeting(self, event: CalendarEvent, notes: str | None, done: bool) -> None:
        """Store the notes of an event and whether it is done.

        An event from a synced calendar becomes an event of the user for that, since synced
        ones are replaced with every sync. It still follows its calendar, and it stays when
        the calendar no longer has it.
        """
        with transaction(self._connection):
            event_id = event.id if event.is_editable else self._adopt(event)
            self._connection.execute(
                "UPDATE events SET notes = ?, done = ? WHERE id = ?", (notes, done, event_id)
            )

    def _adopt(self, event: CalendarEvent) -> int:
        # It may have changed in its calendar since it was read.
        row = self._connection.execute(
            f"{_SELECT_EVENTS} WHERE id IS NULL AND uid = ? AND occurrence IS ?",
            (event.uid, event.occurrence),
        ).fetchone()
        event = _to_event(row) if row else event
        event_id = self.add_event(event)
        self._connection.execute(
            """
            INSERT OR IGNORE INTO shown_reminders (reminder, shown_at)
            SELECT ?, shown_at FROM shown_reminders WHERE reminder = ?
            """,
            (_reminder_key(replace(event, id=event_id)), _reminder_key(event)),
        )
        return event_id

    def delete_event(self, event_id: int) -> None:
        self._connection.execute("DELETE FROM events WHERE id = ?", (event_id,))

    def is_in_calendar(self, event_id: int) -> bool:
        """Whether an event of the user is also in a synced calendar."""
        row = self._connection.execute(
            f"SELECT 1 FROM events JOIN external_events ON {_SAME_EVENT} WHERE events.id = ?",
            (event_id,),
        ).fetchone()
        return row is not None

    # Outside calendars

    def list_calendars(self) -> list[ExternalCalendar]:
        rows = self._connection.execute("SELECT * FROM calendars ORDER BY id")
        return [
            ExternalCalendar(
                id=row["id"],
                name=row["name"],
                url=row["url"],
                reminder_minutes=row["reminder_minutes"],
                last_synced_at=(
                    datetime.fromisoformat(row["last_synced_at"])
                    if row["last_synced_at"]
                    else None
                ),
                last_error=row["last_error"],
                imports=ImportMode(row["imports"]),
            )
            for row in rows
        ]

    def add_calendar(self, name: str, url: str, reminder_minutes: int | None) -> int:
        cursor = self._connection.execute(
            "INSERT INTO calendars (name, url, reminder_minutes) VALUES (?, ?, ?)",
            (name.strip(), url, reminder_minutes),
        )
        return cursor.lastrowid

    def set_imports(self, calendar_id: int, mode: ImportMode, today: date) -> None:
        """Choose which events become coaching sessions, starting with those of today."""
        self._connection.execute(
            "UPDATE calendars SET imports = ?, imports_from = ? WHERE id = ?",
            (mode, today.isoformat(), calendar_id),
        )

    def delete_calendar(self, calendar_id: int) -> None:
        """Disconnect a calendar and remove its events from this application."""
        self._connection.execute("DELETE FROM calendars WHERE id = ?", (calendar_id,))

    def save_synced_events(
        self, calendar_id: int, events: Iterable[CalendarEvent], synced_at: datetime
    ) -> None:
        """Replace a calendar's events with a freshly downloaded set.

        If one of them was the same as an event of the user, that event follows its changes.
        """
        events = list(events)
        with transaction(self._connection):
            cursor = self._connection.execute(
                "UPDATE calendars SET last_synced_at = ?, last_error = NULL WHERE id = ?",
                (_to_text(synced_at), calendar_id),
            )
            if cursor.rowcount == 0:
                return  # the calendar was removed while it was being downloaded
            self._update_own_events(calendar_id, events)
            self._connection.execute(
                "DELETE FROM external_events WHERE calendar_id = ?", (calendar_id,)
            )
            self._connection.executemany(
                """
                INSERT INTO external_events
                    (calendar_id, uid, occurrence, title, starts_at, ends_at, all_day, location)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        calendar_id,
                        event.uid,
                        event.occurrence,
                        event.title,
                        _to_text(event.start),
                        _to_text(event.end),
                        event.all_day,
                        event.location,
                    )
                    for event in events
                ],
            )

    def _update_own_events(self, calendar_id: int, events: list[CalendarEvent]) -> None:
        own = self._connection.execute(
            f"""
            SELECT events.id, uid, occurrence
            FROM events JOIN external_events ON {_SAME_EVENT}
            WHERE calendar_id = ? AND uid <> ''
            """,
            (calendar_id,),
        ).fetchall()
        latest = {(event.uid, event.occurrence): event for event in events}
        for row in own:
            if event := latest.get((row["uid"], row["occurrence"])):
                self._connection.execute(
                    """
                    UPDATE events SET title = ?, starts_at = ?, ends_at = ?, all_day = ?
                    WHERE id = ?
                    """,
                    (*_event_values(event)[:4], row["id"]),
                )

    def save_sync_error(self, calendar_id: int, message: str) -> None:
        """Note that a sync failed. The events from the last good sync are kept."""
        self._connection.execute(
            "UPDATE calendars SET last_error = ? WHERE id = ?", (message, calendar_id)
        )

    # Reminders

    def take_due_reminders(self, now: datetime) -> list[CalendarEvent]:
        """Return events to remind the user of, and mark those reminders as shown.

        A reminder that came up while the application was closed is still
        returned if the event is not over. Changing an event's start or
        reminder makes it a new reminder.
        """
        rows = self._connection.execute(
            f"{_SELECT_EVENTS} WHERE reminder_minutes IS NOT NULL AND ends_at >= ? "
            "ORDER BY starts_at",
            (_to_text(now - REMINDER_GRACE),),
        )
        due = [event for event in map(_to_event, rows) if event.needs_reminder(now)]
        if not due:
            return []

        new = []
        with transaction(self._connection):
            self._connection.execute(
                "DELETE FROM shown_reminders WHERE shown_at < ?",
                (_to_text(now - _KEEP_SHOWN_REMINDERS),),
            )
            for event in due:
                cursor = self._connection.execute(
                    "INSERT OR IGNORE INTO shown_reminders (reminder, shown_at) VALUES (?, ?)",
                    (_reminder_key(event), _to_text(now)),
                )
                if cursor.rowcount:
                    new.append(event)
        return new


def _reminder_key(event: CalendarEvent) -> str:
    source = f"event|{event.id}" if event.is_editable else f"calendar|{event.uid}"
    return f"{source}|{_to_text(event.start)}|{event.reminder_minutes}"


def _event_values(event: CalendarEvent) -> tuple:
    return (
        event.title.strip(),
        _to_text(event.start),
        _to_text(event.end),
        event.all_day,
        event.notes,
        event.reminder_minutes,
    )


def _to_text(moment: datetime) -> str:
    # One fixed format, so that comparing the text also compares the times.
    return moment.isoformat(timespec="seconds")


def _to_event(row: sqlite3.Row) -> CalendarEvent:
    return CalendarEvent(
        title=row["title"],
        start=datetime.fromisoformat(row["starts_at"]),
        end=datetime.fromisoformat(row["ends_at"]),
        all_day=bool(row["all_day"]),
        notes=row["notes"],
        location=row["location"],
        reminder_minutes=row["reminder_minutes"],
        id=row["id"],
        calendar=row["calendar"],
        uid=row["uid"],
        task_id=row["task_id"],
        occurrence=row["occurrence"],
        done=bool(row["done"]),
    )
