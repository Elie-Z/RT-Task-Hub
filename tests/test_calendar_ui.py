from contextlib import closing
from datetime import date, datetime, time, timedelta

import pytest
from PySide6.QtCore import QDateTime, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QMessageBox

from taskhub.core.events import CalendarEvent
from taskhub.core.outlook import new_event_link
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.connection import open_database
from taskhub.database.task_repository import TaskRepository
from taskhub.sync.calendar_feed import FeedError
from taskhub.ui import calendar_sync, main_window
from taskhub.ui.event_dialog import EventDialog
from tests.test_ui import app, create_window, during_dialog  # noqa: F401 (app is a fixture)

TODAY = date.today()


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def calendars(connection):
    return CalendarRepository(connection)


@pytest.fixture
def window(app, connection, calendars):  # noqa: F811
    window = create_window(connection)
    window.show()
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def items(window):
    """The events and tasks shown in the week, as (title, detail) pairs."""
    return [
        (item.title, item.detail)
        for item in window.dashboard.week._days.findChildren(QFrame, "item")
    ]


def event_at(hour, title="Team sync", day=TODAY, **details):
    start = datetime.combine(day, time(hour))
    return CalendarEvent(title, start, start + timedelta(minutes=30), **details)


def wait_until(condition):
    for _ in range(100):
        if condition():
            return
        QTest.qWait(20)
    raise AssertionError("Timed out")


def test_adding_an_event_shows_it_in_the_week(window, calendars):
    def fill_in(dialog):
        assert not dialog.save_button.isEnabled()
        dialog.title.setText("Client call")
        dialog.save_button.click()

    during_dialog(fill_in)
    window.dashboard.week.add_button.click()

    assert items(window) == [("Client call", "09:00–09:30")]
    (event,) = calendars.list_events(TODAY, TODAY)
    assert event.reminder_minutes == 15


def test_clicking_an_event_opens_it_for_editing(window, calendars):
    calendars.add_event(event_at(10))
    window.refresh_week()

    def rename(dialog):
        dialog.title.setText("Renamed")
        dialog.save_button.click()

    during_dialog(rename)
    item = window.dashboard.week._days.findChild(QFrame, "item")
    QTest.mouseClick(item, Qt.MouseButton.LeftButton)
    QTest.qWait(200)
    assert items(window) == [("Renamed", "10:00–10:30")]


def test_deleting_an_event(window, calendars, monkeypatch):
    calendars.add_event(event_at(10))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    during_dialog(lambda dialog: dialog._confirm_delete())
    window.open_event(calendars.list_events(TODAY, TODAY)[0])
    assert items(window) == []


def test_event_form_keeps_length_and_refuses_an_end_before_the_start(window):
    dialog = EventDialog(window, TODAY)
    dialog.title.setText("Workshop")
    start = datetime.combine(TODAY, time(13))
    dialog.start.setDateTime(QDateTime(start))
    assert dialog.value().end == start + timedelta(minutes=30)

    dialog.end.setDateTime(QDateTime(start - timedelta(hours=1)))
    assert not dialog.save_button.isEnabled()
    dialog.end.setDateTime(QDateTime(start + timedelta(hours=1)))
    assert dialog.save_button.isEnabled()


@pytest.mark.parametrize(
    "event",
    [
        event_at(10, notes="Line one\nLine two", reminder_minutes=60),
        CalendarEvent(
            "Leave",
            datetime.combine(TODAY, time()),
            datetime.combine(TODAY + timedelta(days=3), time()),
            all_day=True,
        ),
    ],
)
def test_opening_and_saving_an_event_changes_nothing(window, event):
    assert EventDialog(window, TODAY, event).value() == event


def test_week_shows_due_tasks_and_moves_between_weeks(window, connection):
    tasks = TaskRepository(connection)
    tasks.add("Due today", "Coaching", due_date=TODAY)
    tasks.add("Due next week", "Coaching", due_date=TODAY + timedelta(days=7))
    window.refresh()
    week = window.dashboard.week
    assert items(window) == [("Due today", "Task due")]
    assert not week.this_week_button.isEnabled()

    week._move(7)
    assert items(window) == [("Due next week", "Task due")]
    week.this_week_button.click()
    assert items(window) == [("Due today", "Task due")]


def test_calendar_moves_on_when_a_new_week_starts(window, monkeypatch):
    class NextWeek(date):
        @classmethod
        def today(cls):
            return TODAY + timedelta(days=7)

    first_day = window.dashboard.week.first_day
    monkeypatch.setattr(main_window, "date", NextWeek)
    window._check_for_new_day()
    assert window.dashboard.week.first_day == first_day + timedelta(days=7)


def test_reminder_bar_stays_until_dismissed(window, calendars):
    now = datetime.now()
    calendars.add_event(
        CalendarEvent("Soon", now, now + timedelta(minutes=30), reminder_minutes=5)
    )
    window.reminders.check()
    assert window.reminders.isVisible()
    assert window.reminders.text.text() == f"Soon: today at {now:%H:%M}"

    window.reminders.check()
    assert window.reminders.text.text().count("Soon") == 1
    window.reminders.dismiss()
    window.reminders.check()
    assert not window.reminders.isVisible()


def test_connecting_syncing_and_failing(window, calendars, monkeypatch):
    results = [[event_at(11, "From Outlook", uid="x")], FeedError("Offline"), ValueError("bug")]
    requested = []

    def fetch(url, today):
        requested.append(url)
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(calendar_sync, "fetch_events", fetch)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))

    def connect(dialog):
        dialog.name.setText("Work")
        dialog.url.setText("http://example.com/a.ics")
        dialog.add_button.click()
        assert len(warnings) == 1 and calendars.list_calendars() == []
        dialog.url.setText("webcal://example.com/a.ics")
        dialog.add_button.click()
        wait_until(lambda: not window.calendar_sync.is_syncing)
        assert "synced today at" in dialog.list.item(0).text()

    during_dialog(connect)
    window.manage_calendars()
    assert requested == ["https://example.com/a.ics"]
    assert items(window) == [("From Outlook", "11:00–11:30")]

    for message in ("Offline", "could not be read"):
        window.calendar_sync.sync_all()
        wait_until(lambda: not window.calendar_sync.is_syncing)
        assert message in window.dashboard.week.sync_status.text()
        assert items(window) == [("From Outlook", "11:00–11:30")]


def test_synced_event_opens_read_only(window, calendars):
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    event = event_at(11, "From Outlook", uid="x", location="Room 1")
    calendars.save_synced_events(calendar_id, [event], datetime.now())
    texts = []
    during_dialog(lambda dialog: texts.append(dialog.text()))
    window.open_event(calendars.list_events(TODAY, TODAY)[0])

    assert "From Outlook" in texts[0] and "Room 1" in texts[0]
    assert "“Work”" in texts[0]


def test_event_is_saved_and_handed_to_outlook(window, calendars, monkeypatch):
    opened = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded())) or True
    )

    def fill_in(dialog):
        assert not dialog.outlook_button.isEnabled()
        dialog.title.setText("Client call")
        dialog.notes.setPlainText("Private")
        dialog.outlook_button.click()

    during_dialog(fill_in)
    window.dashboard.week.add_button.click()
    (event,) = calendars.list_events(TODAY, TODAY)
    assert opened == [new_event_link("Client call", event.start, event.end).encode()]
    assert b"Private" not in opened[0]

    during_dialog(lambda dialog: dialog.outlook_button.click())
    window.open_event(event)
    assert len(opened) == 2
    during_dialog(lambda dialog: dialog.save_button.click())
    window.open_event(event)
    assert len(opened) == 2

    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    returned = event_at(9, "Client call", uid="x")
    calendars.save_synced_events(calendar_id, [returned], datetime.now())
    window.refresh_week()
    assert items(window) == [("Client call", "09:00–09:30")]

    def check(dialog):
        assert not dialog.outlook_button.isEnabled()
        assert dialog.outlook_button.toolTip() == "Already in your calendar"
        assert dialog.save_button.isEnabled()
        dialog.reject()

    during_dialog(check)
    window.open_event(event)


def test_all_day_event_is_handed_over_as_dates():
    link = new_event_link("Leave", datetime(2027, 1, 5), datetime(2027, 1, 7), all_day=True)
    assert "startdt=2027-01-05&enddt=2027-01-07&allday=true" in link
