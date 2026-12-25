import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from taskhub.core.engagement import (
    Activity,
    Attendance,
    Participant,
    Participation,
    count_attendance,
)
from taskhub.core.team import TeamMember
from taskhub.database import migrations
from taskhub.database.connection import open_database
from taskhub.database.engagement_repository import EngagementRepository
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.engagement_page import ActivityDialog
from taskhub.ui.members_dialog import MembersDialog
from tests.test_ui import app, card_for, create_window, during_dialog  # noqa: F401

TODAY = date.today()
YESTERDAY = TODAY - timedelta(1)
P = Participation


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def engagement(connection):
    return EngagementRepository(connection)


@pytest.fixture
def team(connection):
    team = TeamRepository(connection)
    for name in ("Cleo", "ana", "Ben"):
        team.add_member(name)
    return team


@pytest.fixture
def window(app, connection, team):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(6).click()
    QTest.qWait(20)
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def statuses(engagement, activity_id):
    activity = next(a for a in engagement.list_all() if a.id == activity_id)
    return {p.member.name: p.status for p in activity.participants}


def member_id(team, name):
    return next(m.id for m in team.list_members() if m.name == name)


def people(page):
    table = page.people_table
    return [
        tuple(table.item(row, column).text() for column in range(3))
        for row in range(table.rowCount())
    ]


# Rules


def test_follow_up_is_needed_only_while_someone_has_not_answered():
    waiting = Participant(TeamMember(1, "Ana"), P.SENT)
    answered = Participant(TeamMember(2, "Ben"), P.DECLINED)
    left_out = Participant(TeamMember(3, "Cleo"), P.NOT_INCLUDED)
    activity = Activity("Quiz", TODAY, follow_up_on=TODAY, participants=(waiting, answered))
    assert activity.needs_follow_up(TODAY)
    assert not activity.needs_follow_up(YESTERDAY)
    assert not replace(activity, finished=True).needs_follow_up(TODAY)
    assert not replace(activity, follow_up_on=None).needs_follow_up(TODAY)
    assert not replace(activity, participants=(answered, left_out)).needs_follow_up(TODAY)


def test_message_has_only_what_was_filled_in():
    activity = Activity("Quiz", date(2027, 1, 8), "Join by noon.", "https://example.com/f")
    assert activity.message() == (
        "Quiz\nFriday 8 January 2027\n\nJoin by noon.\n\nhttps://example.com/f"
    )
    assert Activity("Quiz", date(2027, 1, 8)).message() == "Quiz\nFriday 8 January 2027"


def test_attendance_counts_finished_activities_meant_for_the_rt():
    ana = TeamMember(1, "Ana")

    def activity(status, finished=True):
        return Activity("x", TODAY, finished=finished, participants=(Participant(ana, status),))

    activities = [
        activity(P.TOOK_PART),
        activity(P.DECLINED),
        activity(P.SENT),
        activity(P.NOT_INCLUDED),
        activity(P.TOOK_PART, finished=False),
    ]
    assert count_attendance(activities) == {1: Attendance(1, 3)}
    assert Attendance(1, 3).is_rare
    assert not Attendance(0, 2).is_rare  # too early to say
    assert not Attendance(2, 4).is_rare


# Storage


def test_activity_survives_a_restart_and_is_changed_and_deleted(db_path):
    new = Activity("Prüfung", TODAY, "a\nb", "https://example.com", YESTERDAY)
    with closing(open_database(db_path)) as connection:
        TeamRepository(connection).add_member("Ana")
        activity_id = EngagementRepository(connection).save(new)
        EngagementRepository(connection).set_status(activity_id, 1, P.CONFIRMED)

    with closing(open_database(db_path)) as connection:
        engagement = EngagementRepository(connection)
        (stored,) = engagement.list_all()
        person = Participant(TeamMember(1, "Ana"), P.CONFIRMED)
        assert stored == replace(new, id=activity_id, participants=(person,))
        changed = replace(stored, name="Quiz", instructions=None, link=None, follow_up_on=None)
        engagement.save(changed)
        assert engagement.list_all() == [changed]
        engagement.delete(activity_id)
        assert engagement.list_all() == []
        rows = connection.execute("SELECT count(*) FROM activity_participants").fetchone()
        assert rows[0] == 0


def test_open_activity_follows_the_team(engagement, team):
    activity_id = engagement.save(Activity("Quiz", TODAY))
    assert list(statuses(engagement, activity_id)) == ["ana", "Ben", "Cleo"]
    engagement.set_status(activity_id, member_id(team, "ana"), P.SENT)
    engagement.set_status(activity_id, member_id(team, "Ben"), P.CONFIRMED)
    team.remove_member(member_id(team, "ana"))
    team.remove_member(member_id(team, "Ben"))
    team.add_member("Dan")
    assert statuses(engagement, activity_id) == {
        "Ben": P.CONFIRMED,
        "Cleo": P.NOT_CONTACTED,
        "Dan": P.NOT_CONTACTED,
    }


def test_finished_activity_keeps_the_team_of_that_time(engagement, team):
    activity_id = engagement.save(Activity("Quiz", TODAY))
    engagement.set_status(activity_id, member_id(team, "ana"), P.TOOK_PART)
    (activity,) = engagement.list_all()
    engagement.save(replace(activity, finished=True))
    before = statuses(engagement, activity_id)
    team.remove_member(member_id(team, "Cleo"))
    team.add_member("Dan")
    assert statuses(engagement, activity_id) == before
    assert list(before) == ["ana", "Ben", "Cleo"]

    (activity,) = engagement.list_all()
    engagement.save(replace(activity, name="Renamed"))  # editing it does not change them
    assert statuses(engagement, activity_id) == before
    engagement.save(replace(activity, finished=False))
    assert list(statuses(engagement, activity_id)) == ["ana", "Ben", "Dan"]


def test_marking_all_as_sent_keeps_answers(engagement, team):
    activity_id = engagement.save(Activity("Quiz", TODAY))
    engagement.set_status(activity_id, member_id(team, "Ben"), P.DECLINED)
    engagement.mark_all_sent(activity_id)
    assert statuses(engagement, activity_id) == {
        "ana": P.SENT,
        "Ben": P.DECLINED,
        "Cleo": P.SENT,
    }


def test_invalid_records_are_rejected(engagement, connection, team):
    with pytest.raises(sqlite3.IntegrityError):
        engagement.save(Activity("  ", TODAY))
    activity_id = engagement.save(Activity("Quiz", TODAY))
    with pytest.raises(sqlite3.IntegrityError):
        engagement.set_status(activity_id, 999, P.SENT)
    with pytest.raises(sqlite3.IntegrityError):
        engagement.set_status(activity_id, 1, "Maybe")


def test_upgrading_from_1_5_keeps_data_and_saves_a_backup(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:12])
        with closing(open_database(db_path)) as connection:
            TeamRepository(connection).add_member("Ana")
            connection.execute("UPDATE tasks SET title = 'Mine', notes = 'n' WHERE id = 9")
            connection.execute("DELETE FROM tasks WHERE id = 8")
            before = [tuple(r) for r in connection.execute("SELECT * FROM tasks WHERE id NOT IN (5, 9)")]

    with closing(open_database(db_path)) as connection:
        after = [tuple(r) for r in connection.execute("SELECT * FROM tasks WHERE id NOT IN (5, 9)")]
        assert after == before
        task = TaskRepository(connection).get(9)
        assert (task.title, task.notes, task.tracks) == ("Mine", "n", "engagement")
        assert [m.name for m in TeamRepository(connection).list_members()] == ["Ana"]
        assert EngagementRepository(connection).list_all() == []
    assert len(list(db_path.parent.glob("taskhub-backup-v12-*.db"))) == 1


# Page


def test_adding_an_activity_shows_it_with_the_whole_team(window, engagement):
    page = window.engagement_page

    def fill(dialog):
        assert not dialog.save_button.isEnabled()
        dialog.name.setText(" Photo contest ")
        dialog.instructions.setPlainText("Send one photo")
        dialog.link.setText("example.com/form")
        dialog.save_button.click()

    during_dialog(fill)
    page.add_button.click()
    (activity,) = engagement.list_all()
    assert (activity.name, activity.link) == ("Photo contest", "https://example.com/form")
    assert page.table.selected_record() == activity
    assert people(page) == [
        ("ana", "Not contacted", ""),
        ("Ben", "Not contacted", ""),
        ("Cleo", "Not contacted", ""),
    ]


def test_a_new_activity_is_selected_even_if_another_was(window, engagement):
    engagement.save(Activity("First", TODAY))
    window.refresh()

    def fill(dialog):
        dialog.name.setText("Second")
        dialog.save_button.click()

    during_dialog(fill)
    window.engagement_page.add_button.click()
    assert window.engagement_page.table.selected_record().name == "Second"


def test_an_invalid_link_is_explained(window, engagement):
    def fill(dialog):
        dialog.name.setText("Quiz")
        dialog.link.setText("the form")
        dialog.save_button.click()
        assert dialog.isVisible() and dialog.error.isVisible()
        dialog.link.clear()
        assert not dialog.error.isVisible()
        dialog.has_follow_up.setChecked(False)
        dialog.save_button.click()

    during_dialog(fill)
    window.engagement_page.add_button.click()
    (activity,) = engagement.list_all()
    assert activity.link is None and activity.follow_up_on is None


def test_without_a_team_it_asks_for_the_rts_first(app, db_path):  # noqa: F811
    with closing(open_database(db_path)) as connection:
        window = create_window(connection)
        seen = []
        during_dialog(lambda dialog: seen.append(type(dialog)))
        window.engagement_page.add_button.click()
        assert seen == [MembersDialog]
        assert EngagementRepository(connection).list_all() == []
        window.close()
        window.deleteLater()
        QTest.qWait(0)


def test_steps_of_an_rt(window, engagement, team):
    activity_id = engagement.save(Activity("Quiz", TODAY))
    window.refresh()
    page = window.engagement_page
    page.sent_button.click()
    assert not page.sent_button.isEnabled()
    assert set(statuses(engagement, activity_id).values()) == {P.SENT}

    page.people_table.selectRow(0)
    for expected in (P.CONFIRMED, P.TOOK_PART):
        page.next_button.click()
        assert statuses(engagement, activity_id)["ana"] == expected
        assert page.people_table.selected_record().member.name == "ana"
    assert not page.next_button.isEnabled()
    for status in (P.DECLINED, P.NOT_INCLUDED, P.NOT_CONTACTED):
        page.status_buttons[status].click()
        assert statuses(engagement, activity_id)["ana"] == status


def test_rts_without_an_answer_come_first(window, engagement, team):
    activity_id = engagement.save(Activity("Quiz", TODAY))
    engagement.set_status(activity_id, member_id(team, "ana"), P.NOT_INCLUDED)
    engagement.set_status(activity_id, member_id(team, "Ben"), P.CONFIRMED)
    window.refresh()
    page = window.engagement_page
    assert [row[0] for row in people(page)] == ["Cleo", "Ben", "ana"]
    groups = [page.people_table.group_above(row) for row in range(3)]
    assert groups == ["Waiting for an answer", "Answered", "Not included"]
    assert page.people_summary.text() == "1 without an answer, 1 confirmed, 0 took part"


def test_selecting_another_activity_shows_its_rts(window, engagement, team):
    engagement.save(Activity("Quiz", TODAY))
    other = engagement.save(Activity("Party", TODAY + timedelta(1)))
    engagement.mark_all_sent(other)
    window.refresh()
    page = window.engagement_page
    assert people(page)[0][1] == "Not contacted"
    page.table.selectRow(1)
    assert people(page)[0][1] == "Instructions sent"
    window.refresh()
    assert page.table.selected_record().name == "Party"


def test_due_follow_ups_are_counted(window, engagement, team):
    activity_id = engagement.save(Activity("Quiz", TODAY, follow_up_on=YESTERDAY))
    engagement.save(Activity("Party", TODAY, follow_up_on=TODAY + timedelta(1)))
    window.refresh()
    page = window.engagement_page
    assert page.summary.text() == "2 open, 1 to follow up"
    assert window.page_buttons.button(6).accessibleName() == "Engagement, 1 open"
    assert card_for(window, 9).findChild(QLabel, "openWork").text() == "1 to follow up"
    for member in team.list_members():
        engagement.set_status(activity_id, member.id, P.DECLINED)
    window.refresh()
    assert window.page_buttons.button(6).accessibleName() == "Engagement"


def test_finishing_and_reopening(window, engagement):
    engagement.save(Activity("Quiz", TODAY))
    window.refresh()
    page = window.engagement_page
    page.table.selectRow(0)
    page.finish_button.click()
    assert engagement.list_all()[0].finished
    assert page.table.rowCount() == page.people_table.rowCount() == 0
    assert not page.sent_button.isEnabled()
    page.show_finished.click()
    assert people(page)[0][2] == "0 of 1"
    page.reopen_button.click()
    assert not engagement.list_all()[0].finished


def test_copying_the_message_and_opening_the_link(window, engagement, monkeypatch):
    opened = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True
    )
    engagement.save(Activity("Quiz", TODAY, "Join <b>us</b>", "https://example.com/f"))
    engagement.save(Activity("Party", TODAY + timedelta(1)))
    window.refresh()
    page = window.engagement_page
    page.copy_button.click()
    assert QApplication.clipboard().text() == engagement.list_all()[0].message()
    assert "copied" in page.summary.text()
    page.link_button.click()
    assert opened == ["https://example.com/f"]
    page.table.selectRow(1)
    assert not page.link_button.isEnabled()
    QTest.qWait(1700)
    assert page.summary.text() == "2 open, 0 to follow up"


def test_editing_and_deleting_from_the_form(window, engagement, monkeypatch):
    engagement.save(Activity("Quiz", TODAY, "Text", "https://example.com/f"))
    window.refresh()
    page = window.engagement_page
    before = engagement.list_all()

    def unchanged(dialog):
        assert isinstance(dialog, ActivityDialog)
        dialog.save_button.click()

    during_dialog(unchanged)
    page.table.setFocus()
    QTest.keyClick(page.table, Qt.Key.Key_Return)
    assert engagement.list_all() == before

    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answers.pop(0))
    during_dialog(lambda dialog: dialog._confirm_delete())
    page.open(before[0])
    assert engagement.list_all() == before
    during_dialog(lambda dialog: dialog._confirm_delete())
    page.open(before[0])
    assert engagement.list_all() == []
    assert people(page) == []
