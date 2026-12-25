from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest
from PySide6.QtCore import QDate
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QMessageBox

from taskhub.core.events import MEETING_SLOTS, CalendarEvent
from taskhub.core.models import Status
from taskhub.core.session_import import ImportMode
from taskhub.database import migrations
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.session_import import SessionImport
from taskhub.database.task_repository import TaskRepository
from taskhub.ui import main_window
from tests.test_ui import app, create_window, during_dialog  # noqa: F401

TODAY = date.today()


def at(hour, day=TODAY):
    return datetime.combine(day, time(hour))


def meeting(title="Standup", hour=9, day=TODAY, **details):
    start = at(hour, day)
    return CalendarEvent(title, start, start + timedelta(minutes=30), **details)


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def calendars(connection):
    return CalendarRepository(connection)


@pytest.fixture
def work(calendars):
    """A synced calendar with one meeting. Returns a function that syncs it again."""
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", 15)

    def sync(*events):
        calendars.save_synced_events(calendar_id, events, datetime.now())

    sync(meeting(uid="a", location="Room 1"))
    return sync


@pytest.fixture
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(2).click()
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def shown(page):
    return [
        (slot.meeting.title, slot.notes.text(), slot.done.isChecked()) for slot in page.slots
    ]


def free_slots(page):
    return len(page._scroll.widget().findChildren(QFrame, "freeSlot"))


def only(calendars, day=TODAY):
    (event,) = calendars.list_events(day, day)
    return event


# Storing


def test_notes_and_completion_of_an_own_event(calendars):
    calendars.add_event(meeting(notes="Agenda"))
    calendars.save_meeting(only(calendars), "Agreed", True)
    assert (only(calendars).notes, only(calendars).done) == ("Agreed", True)
    # Changing the event in its form does not reopen it.
    calendars.update_event(only(calendars).id, replace(only(calendars), title="Renamed"))
    assert (only(calendars).title, only(calendars).done) == ("Renamed", True)


def test_notes_of_a_synced_meeting_survive_every_sync(calendars, work):
    calendars.save_meeting(only(calendars), "Agreed", True)
    for _ in range(2):
        work(meeting(uid="a"))
    event = only(calendars)
    assert (event.title, event.notes, event.done) == ("Standup", "Agreed", True)
    assert event.reminder_minutes == 15

    work(meeting("Standup moved", 14, uid="a"))
    event = only(calendars)
    assert (event.title, event.start, event.notes) == ("Standup moved", at(14), "Agreed")

    work()  # cancelled, or too long ago for the calendar's link
    assert only(calendars).notes == "Agreed"


def test_meeting_that_changed_while_its_notes_were_open(calendars, work):
    opened = only(calendars)
    work(meeting("Standup", 11, uid="a"))
    calendars.save_meeting(opened, "Agreed", False)
    assert (only(calendars).start, only(calendars).notes) == (at(11), "Agreed")


def test_one_date_of_a_series_has_its_own_notes(calendars, work):
    tomorrow = TODAY + timedelta(days=1)
    series = [
        meeting(uid="s", occurrence=TODAY.isoformat()),
        meeting(uid="s", occurrence=tomorrow.isoformat(), day=tomorrow),
    ]
    work(*series)
    calendars.save_meeting(only(calendars, tomorrow), "Tomorrow's", False)
    work(*series)
    assert only(calendars).notes is None
    assert only(calendars, tomorrow).notes == "Tomorrow's"


def test_taking_notes_does_not_remind_again(calendars, work):
    now = at(9)
    assert len(calendars.take_due_reminders(now)) == 1
    calendars.save_meeting(only(calendars), "Agreed", False)
    assert calendars.take_due_reminders(now) == []


def test_upgrade_keeps_events_and_marks_none_as_done(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:11])
        with closing(open_database(db_path)) as connection:
            connection.execute(
                "INSERT INTO events (title, starts_at, ends_at, all_day, notes)"
                " VALUES ('Old', ?, ?, 0, 'N')",
                (f"{TODAY}T10:00:00", f"{TODAY}T11:00:00"),
            )
    with closing(open_database(db_path)) as connection:
        event = only(CalendarRepository(connection))
    assert (event.title, event.notes, event.done) == ("Old", "N", False)


# The page


def test_day_has_five_slots_and_room_for_more(window, calendars):
    page = window.meetings_page
    assert (free_slots(page), page.summary.text()) == (MEETING_SLOTS, "No meetings")
    holiday = CalendarEvent("Holiday", at(0), at(0) + timedelta(days=1), all_day=True)
    calendars.add_event(holiday)
    calendars.add_event(meeting("Second", 11))
    calendars.add_event(meeting("First", 10))
    window.refresh()
    assert [title for title, *_ in shown(page)] == ["First", "Second"]
    assert free_slots(page) == 3
    for hour in range(12, 16):
        calendars.add_event(meeting(hour=hour))
    window.refresh()
    assert (len(page.slots), free_slots(page)) == (6, 0)


def test_adding_a_meeting_suggests_the_time_after_the_last_one(window, calendars):
    page = window.meetings_page
    page.go_to(TODAY + timedelta(days=1))
    starts = []

    def fill_in(dialog):
        starts.append(dialog.start.dateTime().toPython())
        dialog.title.setText("Planning")
        dialog.save_button.click()

    for _ in range(2):
        during_dialog(fill_in)
        page.add_button.click()
    tomorrow = TODAY + timedelta(days=1)
    assert starts == [at(9, tomorrow), at(9, tomorrow) + timedelta(minutes=30)]
    assert len(page.slots) == 2


def test_taking_notes_and_ticking_done(window, calendars, work):
    window.refresh()
    page = window.meetings_page
    count = window.page_buttons.button(2)
    assert shown(page) == [("Standup", "No notes yet", False)]
    assert count.accessibleName() == "Meetings, 1 open"
    assert page.slots[0].edit_button.isHidden()  # it is changed in its own calendar

    def write(dialog):
        dialog.notes.setPlainText("Line one\nLine two")
        dialog.accept()

    during_dialog(write)
    page.slots[0].open_button.click()
    QTest.qWait(200)
    assert shown(page) == [("Standup", "Line one Line two", False)]
    assert page.slots[0].edit_button.isHidden()

    page.slots[0].done.click()
    QTest.qWait(20)
    assert shown(page) == [("Standup", "Line one Line two", True)]
    assert page.summary.text() == "1 of 1 done"
    assert count.accessibleName() == "Meetings"
    (item,) = window.dashboard.week._days.findChildren(QFrame, "item")
    assert item.detail == "09:00–09:30, done"

    page.slots[0].done.click()
    QTest.qWait(20)
    assert not only(calendars).done


def test_closing_the_notes_without_saving_changes_nothing(window, calendars, work):
    window.refresh()
    during_dialog(lambda dialog: dialog.notes.setPlainText("x") or dialog.reject())
    window.meetings_page.slots[0].open_button.click()
    QTest.qWait(200)
    during_dialog(lambda dialog: dialog.accept())
    window.meetings_page.slots[0].open_button.click()
    QTest.qWait(200)
    assert not only(calendars).is_editable  # nothing was stored


def test_coaching_session_uses_the_notes_and_status_of_its_card(window, connection, calendars):
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    calendars.set_imports(calendar_id, ImportMode.ALL, TODAY)
    calendars.save_synced_events(calendar_id, [meeting("Coaching: Ana", uid="a")], datetime.now())
    SessionImport(connection).run(calendar_id, TODAY)
    tasks = TaskRepository(connection)
    task_id = only(calendars).task_id
    tasks.change(task_id, notes="Goals")
    window.refresh()
    page = window.meetings_page
    assert shown(page) == [("Coaching: Ana", "Goals", False)]
    assert page.slots[0].open_button.text().strip() == "Open card"

    page.slots[0].done.click()
    QTest.qWait(20)
    assert tasks.get(task_id).status == Status.COMPLETED
    assert shown(page)[0][2]
    titles = []
    during_dialog(lambda dialog: titles.append(dialog.title.text()) or dialog.reject())
    page.slots[0].open_button.click()
    QTest.qWait(200)
    assert titles == ["Coaching: Ana"]


def test_changing_and_deleting_an_own_meeting(window, calendars, monkeypatch):
    calendars.add_event(meeting())
    window.refresh()
    page = window.meetings_page
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    during_dialog(lambda dialog: dialog._confirm_delete())
    page.slots[0].edit_button.click()
    QTest.qWait(200)
    assert page.slots == []


def test_moving_between_days(window, calendars):
    yesterday = TODAY - timedelta(days=1)
    calendars.add_event(meeting("Yesterday's", day=yesterday))
    page = window.meetings_page
    assert not page.today_button.isEnabled()
    page.date.setDate(QDate(yesterday))
    assert [title for title, *_ in shown(page)] == ["Yesterday's"]
    window.refresh()
    assert page.day == yesterday
    page.today_button.click()
    assert (page.day, page.slots) == (TODAY, [])


def test_page_moves_on_with_the_day_unless_another_day_is_open(window, monkeypatch):
    class Tomorrow(date):
        @classmethod
        def today(cls):
            return TODAY + timedelta(days=1)

    monkeypatch.setattr(main_window, "date", Tomorrow)
    window._check_for_new_day()
    assert window.meetings_page.day == TODAY + timedelta(days=1)
