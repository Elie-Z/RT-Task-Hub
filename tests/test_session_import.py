from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from PySide6.QtCore import QTime
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QMessageBox, QPushButton

from taskhub.core.events import CalendarEvent
from taskhub.core.models import Status
from taskhub.core.outlook import new_event_link
from taskhub.core.session_import import (
    ImportMode,
    Match,
    ReviewKind,
    match,
    member_named_in,
)
from taskhub.core.team import TeamMember
from taskhub.database import migrations
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.coaching_repository import CoachingRepository
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.session_import import SessionImport
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.sync.calendar_feed import FeedError, parse_events
from taskhub.ui import calendar_sync
from tests.test_ui import app, create_window, during_dialog  # noqa: F401

TODAY = date.today()


def day(offset):
    return TODAY + timedelta(offset)


def event(title="Coaching: Ana", offset=1, uid="a", occurrence="", hour=10):
    start = datetime.combine(day(offset), time(hour))
    return CalendarEvent(
        title, start, start + timedelta(minutes=30), uid=uid, occurrence=occurrence
    )


def series(title="Coaching: Ana", offsets=(1, 8), moved=0):
    return [event(title, n + moved, "s", day(n + moved).isoformat()) for n in offsets]


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def tasks(connection):
    return TaskRepository(connection)


@pytest.fixture
def coaching(connection):
    return CoachingRepository(connection)


@pytest.fixture
def calendars(connection):
    return CalendarRepository(connection)


class Outlook:
    """A connected calendar whose content the test decides."""

    def __init__(self, connection, mode):
        self.calendars = CalendarRepository(connection)
        self.importer = SessionImport(connection)
        self.connect(mode)

    def connect(self, mode):
        self.id = self.calendars.add_calendar("Work", "https://example.com/a.ics", None)
        self.calendars.set_imports(self.id, mode, TODAY)

    def sync(self, *events, today=TODAY):
        self.calendars.save_synced_events(self.id, events, datetime.now())
        self.importer.run(self.id, today)

    def reviews(self):
        return self.importer.list_reviews(TODAY)

    def answer(self, accepted):
        (review,) = self.reviews()
        self.importer.answer(review, accepted, TODAY)


@pytest.fixture
def outlook(connection):
    return Outlook(connection, ImportMode.ALL)


@pytest.fixture
def mixed(connection):
    return Outlook(connection, ImportMode.MATCHING)


def cards(coaching):
    return [(s.title, s.day) for s in coaching.list_all()]


# Rules


@pytest.mark.parametrize(
    ("title", "matching", "every"),
    [
        ("Coaching: Ana", Match.YES, Match.YES),
        ("COACHING with Ana", Match.YES, Match.YES),
        ("Webinar on coaching", Match.ASK, Match.YES),
        ("Coachingtools demo", Match.NO, Match.YES),
        ("Budget meeting", Match.NO, Match.YES),
        ("Canceled: Coaching: Ana", Match.NO, Match.NO),
        ("Cancelled: Coaching", Match.NO, Match.NO),
        ("Busy", Match.NO, Match.NO),
        ("(No title)", Match.NO, Match.NO),
    ],
)
def test_which_titles_count_as_coaching(title, matching, every):
    assert match(title, ImportMode.MATCHING) == matching
    assert match(title, ImportMode.ALL) == every
    assert match(title, ImportMode.NONE) == Match.NO


def test_rt_is_only_filled_in_when_it_is_clear():
    ana, ben, anabel = TeamMember(1, "Ana"), TeamMember(2, "Ben Li"), TeamMember(3, "Anabel")
    members = [ana, ben, anabel]
    assert member_named_in("Coaching: ana", members) == ana
    assert member_named_in("Coaching (Ben Li)", members) == ben
    assert member_named_in("Coaching: Anabel", members) == anabel
    assert member_named_in("Coaching: Ben", members) is None
    assert member_named_in("Coaching: Ana and Ben Li", members) is None


# Importing


def test_events_become_cards_once_however_often_they_are_synced(outlook, connection, coaching):
    TeamRepository(connection).add_member("Ana")
    for _ in range(3):
        outlook.sync(event(), event("Coaching: Zoe", 2, "b"))
    assert cards(coaching) == [("Coaching: Ana", day(1)), ("Coaching: Zoe", day(2))]
    ana, zoe = coaching.list_all()
    assert ana.member.name == "Ana"
    assert zoe.member is None
    assert outlook.reviews() == []


def test_calendar_without_the_setting_creates_nothing(connection, calendars, coaching):
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    calendars.save_synced_events(calendar_id, [event()], datetime.now())
    SessionImport(connection).run(calendar_id, TODAY)
    assert coaching.list_all() == []


def test_only_the_coming_two_weeks_are_added(outlook, coaching):
    weekly = series(offsets=range(-7, 60, 7))
    outlook.sync(*weekly)
    assert [d for _, d in cards(coaching)] == [day(0), day(7), day(14)]
    outlook.sync(*weekly, today=day(7))
    assert [d for _, d in cards(coaching)][-1] == day(21)


def test_session_held_while_the_app_was_closed_is_still_added(outlook, coaching):
    outlook.sync(event(offset=3), today=day(5))
    assert cards(coaching) == [("Coaching: Ana", day(3))]


def test_unrelated_events_stay_out_and_unclear_ones_are_asked_about(mixed, coaching):
    webinar = series("Webinar on coaching", (1, 8))
    mixed.sync(event("Budget meeting", uid="x"), event(), *webinar)
    assert cards(coaching) == [("Coaching: Ana", day(1))]
    (review,) = mixed.reviews()  # one question for the whole series
    assert (review.kind, review.title, review.day) == (
        ReviewKind.UNCLEAR,
        "Webinar on coaching",
        day(1),
    )
    mixed.answer(False)
    mixed.sync(event(), *webinar)
    assert mixed.reviews() == []
    assert len(coaching.list_all()) == 1


def test_accepting_an_unclear_event_adds_its_series(mixed, coaching):
    mixed.sync(*series("Webinar on coaching", (1, 8)))
    mixed.answer(True)
    assert [d for _, d in cards(coaching)] == [day(1), day(8)]
    assert mixed.reviews() == []


def test_card_the_user_already_made_is_used(outlook, coaching, tasks):
    task = tasks.add("Coaching: Ana", "Coaching", due_date=day(1), notes="Mine")
    tasks.add("Coaching: Ana", "Engagement", due_date=day(1))
    count = len(tasks.list_tasks())
    outlook.sync(event())
    assert len(tasks.list_tasks()) == count
    assert outlook.importer.linked_tasks() == {task.id}
    outlook.sync(event("Coaching: Ana", 1), event("Coaching: Ana", 1, uid="other"))
    assert len(tasks.list_tasks()) == count + 1  # a linked card is not used twice


def test_session_added_to_outlook_is_recognized_whatever_its_title(mixed, coaching, tasks):
    task = tasks.add("Check-in: Ana", "Coaching", due_date=day(40))
    mixed.sync(event("Check-in: Ana", 40), event("Check-in: Zoe", 3, "b"))
    assert mixed.importer.linked_tasks() == {task.id}
    mixed.sync(event("Check-in: Ana", 41), event("Check-in: Zoe", 3, "b"))
    assert cards(coaching) == [("Check-in: Ana", day(41))]
    assert mixed.reviews() == []


# Changes


def test_card_follows_the_calendar(outlook, coaching, tasks):
    outlook.sync(event())
    (session,) = coaching.list_all()
    tasks.change(session.task_id, notes="Mine", status=Status.IN_PROGRESS)
    outlook.sync(event("Coaching: Ana B", 3))
    (session,) = coaching.list_all()
    assert (session.title, session.day) == ("Coaching: Ana B", day(3))
    assert (session.preparation, session.task_status) == ("Mine", Status.IN_PROGRESS)


def test_users_change_stays_when_the_calendar_did_not_change(outlook, coaching, tasks):
    outlook.sync(event())
    tasks.change(coaching.list_all()[0].task_id, title="Mine", due_date=day(5))
    outlook.sync(event())
    assert cards(coaching) == [("Mine", day(5))]
    assert outlook.reviews() == []


@pytest.mark.parametrize("accepted", [True, False])
def test_change_on_both_sides_is_asked_about_once(outlook, coaching, tasks, accepted):
    outlook.sync(event())
    task_id = coaching.list_all()[0].task_id
    tasks.change(task_id, due_date=day(5))
    for _ in range(2):
        outlook.sync(event("Coaching: Ana B", 3))
    assert cards(coaching) == [("Coaching: Ana B", day(5))]  # only the date is contested
    (review,) = outlook.reviews()
    assert (review.kind, review.new_title, review.new_day) == (ReviewKind.CHANGED, None, day(3))
    assert tasks.get(task_id).calendar_changed

    outlook.answer(accepted)
    outlook.sync(event("Coaching: Ana B", 3))
    assert outlook.reviews() == []
    assert not tasks.get(task_id).calendar_changed
    assert cards(coaching)[0][1] == (day(3) if accepted else day(5))


def test_question_goes_away_when_both_agree_again(outlook, coaching, tasks):
    outlook.sync(event())
    tasks.change(coaching.list_all()[0].task_id, due_date=day(5))
    outlook.sync(event(offset=3))
    assert len(outlook.reviews()) == 1
    outlook.sync(event(offset=5))
    assert outlook.reviews() == []


def test_event_renamed_to_something_else_is_asked_about(mixed, coaching):
    mixed.sync(event())
    mixed.sync(event("Lunch"))
    assert cards(coaching) == [("Coaching: Ana", day(1))]
    assert mixed.reviews()[0].new_title == "Lunch"


def test_completed_card_no_longer_changes(outlook, coaching, tasks):
    outlook.sync(event(), event(uid="other"))
    task_id = coaching.list_all()[0].task_id
    tasks.set_status(task_id, Status.COMPLETED)
    before = tasks.get(task_id)
    for _ in range(3):
        outlook.sync(event("Coaching: Zoe", 4, uid="a"), event(uid="other"))
        outlook.sync(event(uid="other"))
    assert tasks.get(task_id) == before
    assert outlook.reviews() == []


def test_category_chosen_by_the_user_stays(outlook, coaching, tasks):
    outlook.sync(event())
    task_id = coaching.list_all()[0].task_id
    tasks.change(task_id, category="Engagement")
    outlook.sync(event(offset=2))
    assert coaching.list_all() == []
    assert (tasks.get(task_id).category, tasks.get(task_id).due_date) == ("Engagement", day(2))


# Cancelled and deleted


@pytest.mark.parametrize("rest", [(), (event("Canceled: Coaching: Ana"),)])
def test_missing_event_is_asked_about_and_never_deletes_by_itself(outlook, coaching, rest):
    other = event("Coaching: Zoe", 2, "b")
    outlook.sync(event(), other)
    outlook.sync(other, *rest)
    assert outlook.reviews() == []  # may have been a hiccup
    outlook.sync(other, *rest)
    assert outlook.reviews()[0].kind == ReviewKind.MISSING
    assert len(coaching.list_all()) == 2
    outlook.answer(True)
    assert cards(coaching) == [("Coaching: Zoe", day(2))]
    outlook.sync(other, *rest)
    assert outlook.reviews() == []


def test_keeping_the_card_of_a_missing_event(outlook, coaching):
    other = event("Coaching: Zoe", 2, "b")
    outlook.sync(event(), other)
    for _ in range(2):
        outlook.sync(other)
    outlook.answer(False)
    outlook.sync(other)
    assert outlook.reviews() == []
    assert len(coaching.list_all()) == 2


def test_event_that_comes_back_ends_the_question(outlook):
    other = event("Coaching: Zoe", 2, "b")
    outlook.sync(event(), other)
    for _ in range(2):
        outlook.sync(other)
    assert len(outlook.reviews()) == 1
    outlook.sync(event(), other)
    assert outlook.reviews() == []


def test_empty_or_failed_download_is_no_reason_to_ask(outlook, coaching):
    outlook.sync(event())
    for _ in range(3):
        outlook.sync()
        outlook.calendars.save_sync_error(outlook.id, "Offline")
    assert outlook.reviews() == []
    assert len(coaching.list_all()) == 1


def test_event_that_has_passed_is_not_missed(outlook):
    other = event("Coaching: Zoe", 9, "b")
    outlook.sync(event(), other)
    for _ in range(3):
        outlook.sync(other, today=day(3))
    assert outlook.importer.list_reviews(day(3)) == []


def test_deleted_card_does_not_come_back(outlook, coaching, tasks):
    outlook.sync(event())
    tasks.delete(coaching.list_all()[0].task_id)
    for offset in (1, 2):
        outlook.sync(event(offset=offset))
    assert coaching.list_all() == []


def test_reconnecting_the_calendar_creates_no_duplicates(outlook, coaching):
    outlook.sync(event(), *series())
    before = coaching.list_all()
    outlook.calendars.delete_calendar(outlook.id)
    assert coaching.list_all() == before
    outlook.connect(ImportMode.ALL)
    outlook.sync(event(), *series())
    assert coaching.list_all() == before


def test_same_event_in_two_calendars_is_one_card(outlook, connection, coaching):
    outlook.sync(event())
    second = Outlook(connection, ImportMode.MATCHING)
    second.sync(event())
    outlook.sync(event(offset=2))
    second.sync(event(offset=2))
    assert cards(coaching) == [("Coaching: Ana", day(2))]


# Series


def test_moving_a_whole_series_moves_its_cards(outlook, coaching, tasks):
    outlook.sync(*series())
    first = coaching.list_all()[0]
    tasks.change(first.task_id, notes="Mine")
    for _ in range(2):
        outlook.sync(*series(moved=2))
    assert [d for _, d in cards(coaching)] == [day(3), day(10)]
    assert coaching.list_all()[0].preparation == "Mine"
    assert outlook.reviews() == []


def test_cancelling_one_date_does_not_move_its_card_to_a_later_one(outlook, coaching):
    outlook.sync(*series(offsets=(1, 8)))
    for _ in range(2):
        outlook.sync(*series(offsets=(8, 15)), today=day(1))
    assert [d for _, d in cards(coaching)] == [day(1), day(8), day(15)]
    (review,) = outlook.reviews()
    assert (review.kind, review.day) == (ReviewKind.MISSING, day(1))


def test_feed_tells_the_dates_of_a_series_apart():
    feed = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n"
        "BEGIN:VEVENT\r\nUID:s\r\nDTSTART:20270105T100000\r\nDTEND:20270105T103000\r\n"
        "RRULE:FREQ=WEEKLY;COUNT=3\r\nSUMMARY:Coaching\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:s\r\nRECURRENCE-ID:20270112T100000\r\nDTSTART:20270114T150000\r\n"
        "DTEND:20270114T153000\r\nSUMMARY:Coaching\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:one\r\nDTSTART:20270106T100000\r\nDTEND:20270106T103000\r\n"
        "SUMMARY:Coaching\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    events = parse_events(feed.encode(), date(2027, 1, 1))
    found = {(e.uid, e.occurrence, e.start.day) for e in events}
    assert found == {
        ("s", "2027-01-05", 5),
        ("s", "2027-01-12", 14),
        ("s", "2027-01-19", 19),
        ("one", "", 6),  # so that moving it does not make it another event
    }


def test_upgrade_leaves_connected_calendars_as_they_were(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:10])
        with closing(open_database(db_path)) as connection:
            connection.execute("INSERT INTO calendars (name, url) VALUES ('Work', 'https://x')")
            connection.execute(
                "INSERT INTO external_events (calendar_id, uid, title, starts_at, ends_at, all_day)"
                " VALUES (1, 'a', 'Coaching', ?, ?, 0)",
                (f"{day(1)}T10:00:00", f"{day(1)}T11:00:00"),
            )
    with closing(open_database(db_path)) as connection:
        calendars = CalendarRepository(connection)
        assert calendars.list_calendars()[0].imports == ImportMode.NONE
        assert [e.title for e in calendars.list_events(day(1), day(1))] == ["Coaching"]
        calendars.set_imports(1, ImportMode.ALL, TODAY)
        SessionImport(connection).run(1, TODAY)  # not before the next sync
        assert CoachingRepository(connection).list_all() == []


# To Outlook


def test_link_to_outlook_has_the_title_and_exact_times():
    start = datetime(2027, 1, 5, 9)
    link = new_event_link("Coaching: Ana & Ben + 1", start, start + timedelta(minutes=45))
    parts = urlsplit(link)
    details = {name: value for name, (value,) in parse_qs(parts.query).items()}
    assert (parts.scheme, parts.netloc) == ("https", "outlook.office.com")
    assert details["subject"] == "Coaching: Ana & Ben + 1"
    assert datetime.fromisoformat(details["startdt"]) == start.astimezone(UTC)
    assert datetime.fromisoformat(details["enddt"]) - datetime.fromisoformat(
        details["startdt"]
    ) == timedelta(minutes=45)


# Windows


@pytest.fixture
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def wait_until(condition):
    for _ in range(150):
        if condition():
            return
        QTest.qWait(20)
    raise AssertionError("Timed out")


def calendar_items(window):
    return [
        (item.title, item.detail)
        for item in window.dashboard.week._days.findChildren(QFrame, "item")
    ]


def test_refresh_button_imports_right_away(window, calendars, coaching, monkeypatch):
    week = window.dashboard.week
    assert week.refresh_button.isHidden()  # nothing to refresh without a calendar
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    calendars.set_imports(calendar_id, ImportMode.ALL, TODAY)
    window.refresh_week()
    assert not week.refresh_button.isHidden()

    monkeypatch.setattr(calendar_sync, "fetch_events", lambda url, today: [event(offset=0)])
    week.refresh_button.click()
    assert not week.refresh_button.isEnabled()
    wait_until(coaching.list_all)
    assert week.refresh_button.isEnabled()
    assert calendar_items(window) == [("Coaching: Ana", "10:00–10:30, task due")]

    def fail(url, today):
        raise FeedError("No internet")

    monkeypatch.setattr(calendar_sync, "fetch_events", fail)
    week.refresh_button.click()
    wait_until(week.refresh_button.isEnabled)
    assert "No internet" in week.sync_status.text()


def test_session_with_an_rt_is_shown_once_with_its_time(window, connection, outlook, tasks):
    TeamRepository(connection).add_member("Ana")
    outlook.sync(event(offset=0))
    window.refresh()
    assert calendar_items(window) == [("Ana", "10:00–10:30, coaching")]
    tasks.change(tasks.list_tasks()[-1].id, due_date=day(30))
    window.refresh()
    assert calendar_items(window) == [("Coaching: Ana", "10:00–10:30")]


def test_import_waits_until_a_form_is_closed(window, calendars, coaching):
    calendar_id = calendars.add_calendar("Work", "https://example.com/a.ics", None)
    calendars.set_imports(calendar_id, ImportMode.ALL, TODAY)

    def sync_meanwhile(dialog):
        window.calendar_sync._save(calendar_id, [event()])
        QTest.qWait(50)
        assert coaching.list_all() == []

    during_dialog(sync_meanwhile)
    window.create_task()
    wait_until(coaching.list_all)


def test_choosing_the_setting_syncs_and_imports(window, calendars, coaching, monkeypatch):
    calendars.add_calendar("Private", "https://example.com/p.ics", None)
    calendars.add_calendar("Work", "https://example.com/a.ics", None)
    monkeypatch.setattr(
        calendar_sync, "fetch_events", lambda url, today: [event()] if "a.ics" in url else []
    )

    def choose(dialog):
        dialog.list.setCurrentRow(1)
        assert dialog.imports.currentData() == ImportMode.NONE
        dialog.imports.setCurrentIndex(2)
        dialog.imports.activated.emit(2)
        wait_until(lambda: not window.calendar_sync.is_syncing)
        assert dialog.list.currentRow() == 1
        assert dialog.imports.currentData() == ImportMode.ALL
        dialog.list.setCurrentRow(0)
        assert dialog.imports.currentData() == ImportMode.NONE

    during_dialog(choose)
    window.manage_calendars()
    wait_until(coaching.list_all)
    assert [c.imports for c in calendars.list_calendars()] == [ImportMode.NONE, ImportMode.ALL]


def test_decisions_are_made_in_one_window(window, mixed, coaching, tasks, monkeypatch):
    other = event("Coaching: Zoe", 2, "b")
    unclear = event("Webinar on coaching", 3, "w")
    mixed.sync(event(), other, unclear)
    for _ in range(2):
        mixed.sync(other, unclear)
    window.refresh()
    page = window.coaching_page
    assert page.review_text.text() == "2 calendar events need your decision"
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)

    def decide(dialog):
        def click(text):
            next(
                b
                for b in dialog._rows.findChildren(QPushButton)
                if b.accessibleName().startswith(text)
            ).click()

        click("Remove card")
        click("Ignore")
        assert not dialog.isVisible()

    during_dialog(decide)
    page.review()
    assert page.review_bar.isHidden()
    assert cards(coaching) == [("Coaching: Zoe", day(2))]


def test_session_is_handed_to_outlook_and_recognized_when_it_returns(
    window, outlook, coaching, tasks, monkeypatch
):
    task = tasks.add("Coaching: Ana", "Coaching", due_date=day(1), notes="Private")
    window.refresh()
    page = window.coaching_page
    assert not page.outlook_button.isEnabled()
    page.session_table.selectRow(0)
    assert page.outlook_button.isEnabled()
    opened = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded())) or True
    )
    during_dialog(lambda d: d.start.setTime(QTime(14, 0)) or d.open_button.click())
    page.outlook_button.click()
    start = datetime.combine(day(1), time(14))
    assert opened == [
        new_event_link("Coaching: Ana", start, start + timedelta(minutes=30)).encode()
    ]
    assert b"Private" not in opened[0]

    outlook.sync(event(hour=14))
    window.refresh()
    assert [s.task_id for s in coaching.list_all()] == [task.id]
    assert not page.outlook_button.isEnabled()
    assert page.outlook_button.isHidden()  # it is in the calendar already
