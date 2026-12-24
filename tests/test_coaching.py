import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, timedelta

import pytest
from PySide6.QtCore import QDate, QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QInputDialog, QLabel, QMessageBox

from taskhub.core.coaching import (
    Action,
    CoachingSession,
    SessionStatus,
    SessionType,
    count_open_coaching,
)
from taskhub.core.models import TrackedWork
from taskhub.database import migrations
from taskhub.database.coaching_repository import CoachingRepository
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.coaching_dialog import CoachingDialog
from tests.test_ui import app, card_for, create_window, during_dialog  # noqa: F401

TODAY = date.today()


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def team(connection):
    return TeamRepository(connection)


@pytest.fixture
def members(team):
    team.add_member("Ana")
    team.add_member("Ben")
    return team.list_members()


@pytest.fixture
def coaching(connection):
    return CoachingRepository(connection)


@pytest.fixture
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(3).click()
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


@pytest.fixture
def page(window):
    return window.coaching_page


def day(offset):
    return TODAY + timedelta(offset)


def session(member, offset=0, **details):
    return CoachingSession(member, day(offset), **details)


def rows(table, *columns):
    return [[table.item(row, c).text() for c in columns] for row in range(table.rowCount())]


# Rules


def test_status_follows_from_the_date_and_the_log(members):
    ana = members[0]
    assert session(ana, 1).status(TODAY) == SessionStatus.PLANNED
    assert session(ana, 0).status(TODAY) == SessionStatus.TO_LOG
    assert session(ana, -9).status(TODAY) == SessionStatus.TO_LOG
    assert session(ana, -9, log="Done").status(TODAY) == SessionStatus.LOGGED
    assert session(ana, 1, log="Done").status(TODAY) == SessionStatus.LOGGED


def test_counting_open_coaching(members):
    ana = members[0]
    sessions = [
        session(ana, 1),
        session(ana, 2, preparation="Ready"),
        session(ana, 0),
        session(ana, -1),
        session(ana, -5, log="x", actions=(Action("a", day(1)), Action("b", day(0), done=True))),
    ]
    assert count_open_coaching(sessions, TODAY) == {
        TrackedWork.COACHING_SESSIONS: 2,
        TrackedWork.COACHING_NOTES: 2,  # tomorrow's and today's
        TrackedWork.COACHING_LOGS: 3,  # two sessions and one action
    }


# Storage


def test_session_survives_a_restart_with_its_actions(db_path):
    with closing(open_database(db_path)) as connection:
        TeamRepository(connection).add_member("Ana")
        (ana,) = TeamRepository(connection).list_members()
        new = session(
            ana,
            type=SessionType.COACHING,
            preparation="Ü\nb",
            log="Agreed",
            actions=(Action("First", day(1)), Action("Second", day(2), done=True)),
        )
        CoachingRepository(connection).save(new)

    with closing(open_database(db_path)) as connection:
        (stored,) = CoachingRepository(connection).list_all()
    actions = tuple(replace(action, id=None) for action in stored.actions)
    assert replace(stored, id=None, actions=actions) == new


def test_changing_a_session_updates_adds_and_removes_actions(coaching, members):
    ana, ben = members
    coaching.save(session(ana, actions=(Action("Keep", day(1)), Action("Drop", day(2)))))
    coaching.save(session(ben, actions=(Action("Other session", day(3)),)))
    stored, other = coaching.list_all()
    keep = replace(stored.actions[0], text="Kept", done=True)
    coaching.save(replace(stored, member=ben, actions=(keep, Action("New", day(5)))))

    changed, untouched = coaching.list_all()
    assert changed.member == ben
    assert changed.actions[0] == keep
    assert [action.text for action in changed.actions] == ["Kept", "New"]
    assert untouched == other

    coaching.delete(changed.id)
    assert coaching.list_all() == [other]


def test_failed_save_changes_nothing(coaching, members):
    coaching.save(session(members[0], log="Original", actions=(Action("A", day(1)),)))
    before = coaching.list_all()
    with pytest.raises(sqlite3.IntegrityError):
        coaching.save(replace(before[0], log="Changed", actions=(Action(" ", day(1)),)))
    assert coaching.list_all() == before


def test_history_is_kept_when_an_rt_leaves(coaching, team, members, window, page):
    coaching.save(session(members[0], log="Went well"))
    team.remove_member(members[0].id)
    window.refresh()
    assert rows(page.session_table, 0, 3) == [["Ana", "Logged"]]
    assert page.member_filter.findText("Ana") > 0


def test_upgrading_the_published_version_keeps_every_record(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:7])
        with closing(open_database(db_path)) as connection:
            TeamRepository(connection).add_member("Ana")
            connection.execute("UPDATE tasks SET title = 'Renamed', notes = 'Mine' WHERE id = 4")
            connection.execute("DELETE FROM tasks WHERE id = 6")
            before = TaskRepository(connection).list_tasks()

    with closing(open_database(db_path)) as connection:
        after = TaskRepository(connection).list_tasks()
        assert [m.name for m in TeamRepository(connection).list_members()] == ["Ana"]
    assert {t.id: t.tracks for t in after if t.id in (4, 6, 7)} == {
        4: TrackedWork.COACHING_SESSIONS,
        7: TrackedWork.COACHING_LOGS,
    }
    assert [replace(t, tracks=None) for t in after] == [replace(t, tracks=None) for t in before]
    assert len(list(db_path.parent.glob("taskhub-backup-v7-*.db"))) == 1


# Page


def test_planning_first_asks_for_rts_when_there_are_none(page, team, coaching, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Ana", True))

    def add_member_then_session(dialog):
        dialog.add_button.click()
        during_dialog(lambda form: form.save_button.click())

    during_dialog(add_member_then_session)
    page.add_button.click()
    assert [s.member.name for s in coaching.list_all()] == ["Ana"]


def test_a_session_from_plan_to_log_and_action_plan(window, page, coaching, members):
    def plan(dialog):
        dialog.member.setCurrentText("Ben")
        dialog.type.setCurrentText("Coaching")
        dialog.day.setDate(QDate(day(3)))
        assert dialog.status.text() == "Planned"
        dialog.preparation.setPlainText("Late\nstarts")
        dialog.save_button.click()

    during_dialog(plan)
    page.add_button.click()
    assert page.session_summary.text() == "1 upcoming, 0 to log"
    assert rows(page.session_table, 0, 1, 3, 4) == [["Ben", "Coaching", "Planned", "Late starts"]]

    def log(dialog):
        dialog.day.setDate(QDate(day(-1)))
        assert dialog.status.text() == "Log to complete"
        dialog.log.setPlainText("Agreed on a routine")
        assert dialog.status.text() == "Logged"
        dialog.add_action_button.click()
        dialog.actions.rows[0].text.setText("Follow up")
        dialog.add_action_button.click()  # left empty, so it is not saved
        dialog.save_button.click()

    during_dialog(log)
    page.session_table.selectRow(0)
    QTest.keyClick(page.session_table, Qt.Key.Key_Return)
    assert rows(page.session_table, 3) == [["Logged"]]
    (stored,) = coaching.list_all()
    assert [(a.text, a.due_date, a.done) for a in stored.actions] == [("Follow up", day(7), False)]
    assert page.action_summary.text() == "1 open, 0 overdue"


def test_marking_actions_as_done_and_open(window, page, coaching, members):
    coaching.save(
        session(members[0], -9, log="x", actions=(Action("Late", day(-1)), Action("Next", day(1))))
    )
    window.refresh()
    assert page.action_summary.text() == "2 open, 1 overdue"
    assert rows(page.action_table, 1) == [["Late"], ["Next"]]
    assert rows(page.action_table, 2)[0][0].endswith("overdue")
    assert not page.done_button.isEnabled()

    page.action_table.selectRow(0)
    page.done_button.click()
    assert rows(page.action_table, 1) == [["Next"]]
    page.show_done.click()
    assert rows(page.action_table, 1) == [["Next"], ["Late"]]
    page.action_table.selectRow(1)
    page.reopen_button.click()
    assert page.action_summary.text() == "2 open, 1 overdue"


def test_order_and_rt_filter(window, page, coaching, members):
    ana, ben = members
    for each in (
        session(ana, -9, log="old"),
        session(ana, -2, log="new", actions=(Action("Ana's", day(1)),)),
        session(ben, 4),
        session(ben, -1),
        session(ana, 2),
    ):
        coaching.save(each)
    window.refresh()
    status = [row[0] for row in rows(page.session_table, 3)]
    assert status == ["Log to complete", "Planned", "Planned", "Logged", "Logged"]
    assert [row[0] for row in rows(page.session_table, 4)][-2:] == ["new", "old"]

    page.member_filter.setCurrentText("Ben")
    assert {row[0] for row in rows(page.session_table, 0)} == {"Ben"}
    assert page.action_table.rowCount() == 0
    window.refresh()
    assert page.member_filter.currentText() == "Ben"

    def plan(dialog):
        assert dialog.member.currentText() == "Ben"
        dialog.member.setCurrentText("Ana")
        dialog.save_button.click()

    during_dialog(plan)
    page.add_button.click()
    assert page.member_filter.currentText() == "All RTs"
    assert page.session_table.rowCount() == 6


def test_deleting_a_session_deletes_its_actions(page, coaching, members, monkeypatch, connection):
    coaching.save(session(members[0], actions=(Action("A", day(1)),)))
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args[2]) or QMessageBox.StandardButton.Yes,
    )
    during_dialog(lambda dialog: dialog._confirm_delete())
    page.open(coaching.list_all()[0])
    assert coaching.list_all() == []
    assert connection.execute("SELECT count(*) FROM coaching_actions").fetchone()[0] == 0
    assert len(questions) == 1
    assert "and its action plan" in questions[0]


def test_closing_the_form_only_asks_when_something_changed(page, members, monkeypatch):
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Discard]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answers.pop(0))
    dialog = CoachingDialog(page, members, TODAY)
    dialog.show()
    dialog.reject()
    assert not dialog.isVisible()
    assert len(answers) == 2

    dialog.show()
    dialog.log.setPlainText("Long notes")
    dialog.reject()
    assert dialog.isVisible()
    dialog.reject()
    assert not dialog.isVisible()
    dialog.deleteLater()


def test_form_keeps_every_field_and_can_remove_an_action(page, members):
    gone = replace(members[0], id=99, name="Left the team")
    actions = (Action("A", day(1), done=True, id=1), Action("B", day(2), id=2))
    entry = session(
        gone, 4, type=SessionType.COACHING, preparation="a\nb", log="c", actions=actions, id=5
    )
    dialog = CoachingDialog(page, members, TODAY, entry)
    assert dialog.value() == entry
    dialog.actions.rows[0].remove_button.click()
    assert dialog.value().actions == actions[1:]
    dialog.deleteLater()


def test_scrolling_over_a_due_date_does_not_change_it(page, members):
    entry = session(members[0], actions=tuple(Action(str(n), day(n)) for n in range(6)))
    dialog = CoachingDialog(page, members, TODAY, entry)
    dialog.show()
    QTest.qWait(20)
    scroll_bar = dialog.actions.verticalScrollBar()
    scroll_bar.setValue(0)
    field = dialog.actions.rows[0].due_date
    position = field.mapTo(dialog, field.rect().center())
    QTest.wheelEvent(dialog.windowHandle(), QPointF(position), QPoint(0, -120))
    QTest.qWait(20)
    assert dialog.value() == entry
    assert scroll_bar.value() > 0
    dialog.reject()
    dialog.deleteLater()


def test_board_cards_and_sidebar_show_open_coaching(window, coaching, members):
    coaching.save(session(members[0], 1))
    coaching.save(session(members[0], -1, actions=(Action("A", day(1)),)))
    window.refresh()
    texts = [card_for(window, i).findChild(QLabel, "openWork").text() for i in (4, 6, 7)]
    assert texts == ["1 upcoming", "1 without notes", "2 to complete"]
    assert window.page_buttons.button(3).accessibleName() == "Coaching, 2 open"
    assert window.page_buttons.button(2).accessibleName() == "Team"


def test_sessions_and_open_actions_show_on_the_calendar_and_open(window, coaching, members):
    actions = (Action("Call", TODAY), Action("Finished", TODAY, done=True))
    coaching.save(session(members[0], actions=actions))
    window.refresh()
    window.page_buttons.button(0).click()
    items = window.dashboard.week._days.findChildren(QFrame, "item")
    assert [(item.title, item.detail) for item in items] == [
        ("Ana", "Performance check-in"),
        ("Ana: Call", "Action due"),
    ]
    during_dialog(lambda dialog: dialog.log.setPlainText("x") or dialog.save_button.click())
    QTest.mouseClick(items[1], Qt.MouseButton.LeftButton)
    QTest.qWait(200)
    assert coaching.list_all()[0].log == "x"
