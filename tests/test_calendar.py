from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from taskhub.core.events import CalendarEvent, start_of_week
from taskhub.database import migrations
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS
from taskhub.sync.calendar_feed import FeedError, fetch_events, normalize_url, parse_events

MONDAY = date(2027, 1, 4)


def at(day, hour=0, minute=0):
    return datetime(2027, 1, day, hour, minute)


MEETING = CalendarEvent("Team sync", at(4, 10), at(4, 10, 30), reminder_minutes=15)

FEED = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Test//EN
BEGIN:VEVENT
UID:standup
DTSTART;TZID=Eastern Standard Time:20270104T090000
DTEND;TZID=Eastern Standard Time:20270104T093000
RRULE:FREQ=DAILY;COUNT=3
EXDATE;TZID=Eastern Standard Time:20270105T090000
SUMMARY:Standup
LOCATION:Room 1
END:VEVENT
BEGIN:VEVENT
UID:holiday
DTSTART;VALUE=DATE:20270106
DTEND;VALUE=DATE:20270108
SUMMARY:Holiday
END:VEVENT
BEGIN:VEVENT
UID:utc
DTSTART:20270104T120000Z
DTEND:20270104T130000Z
SUMMARY:Call
END:VEVENT
BEGIN:VEVENT
UID:cancelled
DTSTART:20270104T150000Z
STATUS:CANCELLED
SUMMARY:Cancelled meeting
END:VEVENT
BEGIN:VEVENT
UID:old
DTSTART:20200101T120000Z
SUMMARY:Long ago
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def calendars(db_path):
    with closing(open_database(db_path)) as connection:
        yield CalendarRepository(connection)


def titles(events):
    return [event.title for event in events]


# Events


def test_event_is_stored_changed_and_deleted(calendars):
    event_id = calendars.add_event(replace(MEETING, notes="Bring figures"))
    (stored,) = calendars.list_events(MONDAY, MONDAY)
    assert stored == replace(MEETING, notes="Bring figures", id=event_id)

    calendars.update_event(event_id, replace(stored, title="Moved", start=at(5, 9), end=at(5, 10)))
    assert calendars.list_events(MONDAY, MONDAY) == []
    assert titles(calendars.list_events(date(2027, 1, 5), date(2027, 1, 5))) == ["Moved"]

    calendars.delete_event(event_id)
    assert calendars.list_events(MONDAY, date(2027, 1, 10)) == []


def test_week_includes_only_events_that_touch_it(calendars):
    for title, start, end in (
        ("Before", at(3, 9), at(3, 10)),
        ("Ends at midnight", at(3, 22), at(4)),
        ("Runs into the week", at(3, 22), at(4, 1)),
        ("No length", at(4), at(4)),
        ("Last minute", at(10, 23, 59), at(11, 1)),
        ("After", at(11), at(11, 1)),
    ):
        calendars.add_event(CalendarEvent(title, start, end))

    events = calendars.list_events(MONDAY, date(2027, 1, 10))
    assert titles(events) == ["Runs into the week", "No length", "Last minute"]


def test_days_an_event_covers():
    all_day = CalendarEvent("Leave", at(4), at(6), all_day=True)
    assert [all_day.occurs_on(date(2027, 1, day)) for day in (3, 4, 5, 6)] == [
        False,
        True,
        True,
        False,
    ]
    assert CalendarEvent("No length", at(4), at(4)).occurs_on(MONDAY)


def test_start_of_week():
    assert start_of_week(date(2027, 1, 10), first_weekday=0) == MONDAY
    assert start_of_week(MONDAY, first_weekday=0) == MONDAY
    assert start_of_week(MONDAY, first_weekday=6) == date(2027, 1, 3)


# Reminders


def test_reminder_is_shown_once_at_the_right_time(calendars):
    calendars.add_event(MEETING)
    assert calendars.take_due_reminders(at(4, 9, 44)) == []
    assert titles(calendars.take_due_reminders(at(4, 9, 45))) == ["Team sync"]
    assert calendars.take_due_reminders(at(4, 9, 46)) == []


def test_reminder_missed_while_closed_is_shown_until_the_event_ends(calendars):
    calendars.add_event(MEETING)
    calendars.add_event(replace(MEETING, title="Over", start=at(4, 8), end=at(4, 9)))
    assert titles(calendars.take_due_reminders(at(4, 10, 20))) == ["Team sync"]


def test_rescheduling_an_event_reminds_again(calendars):
    event_id = calendars.add_event(MEETING)
    calendars.take_due_reminders(at(4, 9, 45))
    calendars.update_event(event_id, replace(MEETING, start=at(4, 14), end=at(4, 15)))

    assert calendars.take_due_reminders(at(4, 10)) == []
    assert titles(calendars.take_due_reminders(at(4, 13, 45))) == ["Team sync"]


@pytest.mark.parametrize(
    ("event", "too_early", "on_time"),
    [
        (CalendarEvent("No length", at(4, 9), at(4, 9), reminder_minutes=0), at(4, 8, 59), at(4, 9, 1)),
        (CalendarEvent("All day", at(4), at(5), True, reminder_minutes=0), at(4, 8, 59), at(4, 9)),
        (CalendarEvent("Day before", at(4), at(5), True, reminder_minutes=1440), at(3, 8), at(3, 9)),
    ],
)
def test_special_reminder_times(calendars, event, too_early, on_time):
    calendars.add_event(event)
    assert calendars.take_due_reminders(too_early) == []
    assert titles(calendars.take_due_reminders(on_time)) == [event.title]


def test_event_without_reminder_never_reminds(calendars):
    calendars.add_event(replace(MEETING, reminder_minutes=None))
    assert calendars.take_due_reminders(at(4, 10)) == []


# Outside calendars


def test_reading_a_feed():
    events = {(e.title, e.start.date()): e for e in parse_events(FEED, MONDAY)}
    assert len(events) == 4  # without the skipped, cancelled and very old ones

    standup = events["Standup", MONDAY]
    expected = datetime(2027, 1, 4, 14, tzinfo=UTC).astimezone().replace(tzinfo=None)
    assert (standup.start, standup.end) == (expected, expected + timedelta(minutes=30))
    assert (standup.location, standup.uid, standup.all_day) == ("Room 1", "standup", False)
    assert ("Standup", date(2027, 1, 5)) not in events

    holiday = events["Holiday", date(2027, 1, 6)]
    assert (holiday.all_day, holiday.last_day) == (True, date(2027, 1, 7))


@pytest.mark.parametrize("content", [b"", b"<html>Sign in</html>", b"BEGIN:VCALENDAR\n", b"\xff\xfe\x00"])
def test_other_content_is_not_accepted_as_a_calendar(content):
    with pytest.raises(FeedError):
        parse_events(content, MONDAY)


def test_only_secure_links_are_accepted():
    assert normalize_url(" webcal://example.com/a.ics ") == "https://example.com/a.ics"
    assert normalize_url("https://example.com/a.ics") == "https://example.com/a.ics"
    for url in ("", "https://", "http://example.com/a.ics", "file:///C:/secret.txt", "example.com"):
        with pytest.raises(FeedError):
            normalize_url(url)


def test_downloading_from_a_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/good.ics" else 404)
            self.end_headers()
            self.wfile.write(FEED if self.path == "/good.ics" else b"")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert len(fetch_events(f"{base}/good.ics", MONDAY)) == 4
        with pytest.raises(FeedError, match="no longer works"):
            fetch_events(f"{base}/missing.ics", MONDAY)
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(FeedError, match="Could not reach"):
        fetch_events(f"{base}/good.ics", MONDAY)


def test_syncing_replaces_events_and_a_failure_keeps_them(calendars):
    calendar_id = calendars.add_calendar(" Work ", "https://example.com/a.ics", 15)
    calendars.add_event(MEETING)
    for _ in range(2):  # syncing again must not duplicate anything
        calendars.save_synced_events(calendar_id, parse_events(FEED, MONDAY), at(4, 8))
    calendars.save_sync_error(calendar_id, "Offline")

    events = calendars.list_events(MONDAY, date(2027, 1, 10))
    assert len(events) == 5
    assert {e.calendar for e in events if not e.is_editable} == {"Work"}
    (calendar,) = calendars.list_calendars()
    assert (calendar.name, calendar.last_synced_at, calendar.last_error) == (
        "Work",
        at(4, 8),
        "Offline",
    )

    calendars.delete_calendar(calendar_id)
    assert titles(calendars.list_events(MONDAY, date(2027, 1, 10))) == ["Team sync"]


def test_synced_event_reminds_once_even_after_syncing_again(calendars):
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", 15)
    synced = [CalendarEvent("Call", at(4, 12), at(4, 13), uid="call")]
    calendars.save_synced_events(calendar_id, synced, at(4, 8))
    assert titles(calendars.take_due_reminders(at(4, 11, 50))) == ["Call"]
    calendars.save_synced_events(calendar_id, synced, at(4, 11, 55))
    assert calendars.take_due_reminders(at(4, 11, 56)) == []


def test_result_for_a_removed_calendar_is_ignored(calendars):
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    calendars.delete_calendar(calendar_id)
    calendars.save_synced_events(calendar_id, parse_events(FEED, MONDAY), at(4, 8))
    assert calendars.list_events(MONDAY, date(2027, 1, 10)) == []


def test_upgrading_the_previous_version(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:4])
        with closing(open_database(db_path)) as connection:
            connection.execute("UPDATE tasks SET title = 'Mine' WHERE id = 1")

    with closing(open_database(db_path)) as connection:
        assert connection.execute("SELECT title FROM tasks WHERE id = 1").fetchone()[0] == "Mine"
        assert CalendarRepository(connection).list_events(MONDAY, MONDAY) == []
    assert len(list(db_path.parent.glob("taskhub-backup-v4-*.db"))) == 1


def test_event_that_is_also_in_a_synced_calendar_is_listed_once(calendars):
    own_id = calendars.add_event(replace(MEETING, notes="Mine"))
    assert not calendars.is_in_calendar(own_id)
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", 5)
    same = replace(MEETING, uid="a", reminder_minutes=None)
    other = replace(same, title="Other", uid="b")
    calendars.save_synced_events(calendar_id, [same, other], at(4))
    assert titles(calendars.list_events(MONDAY, MONDAY)) == ["Other", "Team sync"]
    assert calendars.is_in_calendar(own_id)
    due = calendars.take_due_reminders(at(4, 9, 56))
    assert sorted(titles(due)) == ["Other", "Team sync"]

    # It follows the calendar, and keeps what only this application knows.
    moved = replace(same, title="Moved", start=at(4, 13), end=at(4, 14))
    calendars.save_synced_events(calendar_id, [moved], at(4))
    (event,) = calendars.list_events(MONDAY, MONDAY)
    assert (event.id, event.title, event.start) == (own_id, "Moved", at(4, 13))
    assert (event.notes, event.reminder_minutes) == ("Mine", 15)


def test_different_times_here_and_in_the_calendar_are_both_shown(calendars):
    own_id = calendars.add_event(MEETING)
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    same = replace(MEETING, uid="a")
    calendars.save_synced_events(calendar_id, [same], at(4))
    calendars.update_event(own_id, replace(MEETING, start=at(4, 9)))
    for _ in range(2):
        calendars.save_synced_events(calendar_id, [same], at(4))
        assert [e.start for e in calendars.list_events(MONDAY, MONDAY)] == [at(4, 9), at(4, 10)]
    calendars.save_synced_events(calendar_id, [replace(same, start=at(4, 9))], at(4))
    assert len(calendars.list_events(MONDAY, MONDAY)) == 1


def test_event_deleted_from_the_calendar_or_disconnected_stays_here(calendars):
    calendars.add_event(MEETING)
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    calendars.save_synced_events(calendar_id, [replace(MEETING, uid="a")], at(4))
    calendars.save_synced_events(calendar_id, [], at(4))
    assert titles(calendars.list_events(MONDAY, MONDAY)) == ["Team sync"]
    calendars.save_synced_events(calendar_id, [replace(MEETING, uid="a")], at(4))
    calendars.delete_calendar(calendar_id)
    assert titles(calendars.list_events(MONDAY, MONDAY)) == ["Team sync"]
