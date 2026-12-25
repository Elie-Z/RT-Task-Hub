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
from taskhub.core.models import Priority, Repeat, Status, TrackedWork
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
def tasks(connection):
    return TaskRepository(connection)


@pytest.fixture
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(4).click()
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
    assert stored.title == "Coaching: Ana"
    assert replace(stored, id=None, task_id=None, title="", actions=actions) == new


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

    coaching.delete(changed)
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
    assert rows(page.session_table, 1, 4) == [["Ana", "Logged"]]
    assert page.member_filter.findText("Ana") > 0


def test_upgrading_the_published_version_keeps_every_record(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:7])
        with closing(open_database(db_path)) as connection:
            TeamRepository(connection).add_member("Ana")
            connection.execute("UPDATE tasks SET title = 'Renamed', notes = 'Mine' WHERE id = 4")
            connection.execute("DELETE FROM tasks WHERE id = 6")
            rows = connection.execute("SELECT * FROM tasks WHERE id <> 5")
            before = [tuple(row) for row in rows]

    with closing(open_database(db_path)) as connection:
        after = TaskRepository(connection).list_tasks()
        rows_after = [tuple(row) for row in connection.execute("SELECT * FROM tasks")]
        assert [m.name for m in TeamRepository(connection).list_members()] == ["Ana"]
    assert {t.id: t.tracks for t in after if t.id in (4, 6, 7)} == {
        4: TrackedWork.COACHING_SESSIONS,
        7: TrackedWork.COACHING_LOGS,
    }
    assert [row[:-1] for row in rows_after] == [row[:-1] for row in before]  # last is `tracks`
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
    assert rows(page.session_table, 0, 1, 4, 5) == [
        ["Coaching: Ben", "Ben", "Planned", "Late starts"]
    ]

    def log(dialog):
        dialog.day.setDate(QDate(day(-1)))
        assert dialog.status.text() == "Log to complete"
        dialog.log.setPlainText("Agreed on a routine")
        assert dialog.status.text() == "Logged"
        assert dialog.task_status.currentText() == "Completed"
        dialog.add_action_button.click()
        dialog.actions.rows[0].text.setText("Follow up")
        dialog.add_action_button.click()  # left empty, so it is not saved
        dialog.save_button.click()

    during_dialog(log)
    page.session_table.selectRow(0)
    QTest.keyClick(page.session_table, Qt.Key.Key_Return)
    assert rows(page.session_table, 4) == [["Logged"]]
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
    status = [row[0] for row in rows(page.session_table, 4)]
    assert status == ["Log to complete", "Planned", "Planned", "Logged", "Logged"]
    assert [row[0] for row in rows(page.session_table, 5)][-2:] == ["new", "old"]

    page.member_filter.setCurrentText("Ben")
    assert {row[0] for row in rows(page.session_table, 1)} == {"Ben"}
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
    assert "its action plan and its card on the board" in questions[0]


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
        gone, 4, type=SessionType.COACHING, preparation="a\nb", log="c", actions=actions, id=5,
        title="Mine", priority=Priority.LOW, task_status=Status.IN_PROGRESS, task_id=7,
    )
    dialog = CoachingDialog(page, members, TODAY, entry)
    assert dialog.value() == entry
    dialog.actions.rows[0].remove_button.click()
    assert dialog.value().actions == actions[1:]
    dialog.deleteLater()


def test_scrolling_over_a_due_date_does_not_change_it(page, members):
    entry = session(
        members[0], title="T", actions=tuple(Action(str(n), day(n)) for n in range(6))
    )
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
    assert window.page_buttons.button(4).accessibleName() == "Coaching, 2 open"
    assert window.page_buttons.button(3).accessibleName() == "Team"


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


# One record, shown on the board and on this page


def test_board_task_appears_on_the_page_and_gets_details(window, page, coaching, tasks, members):
    task = tasks.add("Talk about goals", "Coaching", Priority.LOW, notes="Ask Ana")
    window.refresh()
    assert rows(page.session_table, 0, 1, 2, 3, 4, 5) == [
        ["Talk about goals", "", "", "Low", "Planned", "Ask Ana"]
    ]

    def fill(dialog):
        assert not dialog.day.isEnabled()
        assert dialog.member.currentText() == "Not chosen yet"
        dialog.member.setCurrentText("Ben")
        assert dialog.title.text() == "Talk about goals"
        dialog.save_button.click()

    during_dialog(fill)
    page.open_task(task.id)
    (stored,) = coaching.list_all()
    assert (stored.member.name, stored.day, stored.task_id) == ("Ben", None, task.id)
    assert replace(tasks.get(task.id), updated_at=task.updated_at) == task

    tasks.change(task.id, category="Engagement")
    window.refresh()
    assert page.session_table.rowCount() == 0
    tasks.change(task.id, category="Coaching")
    assert coaching.list_all() == [stored]


def test_page_and_board_change_the_same_task(coaching, tasks, members):
    count = len(tasks.list_tasks())
    coaching.save(session(members[0], 2, preparation="Before"))
    assert len(tasks.list_tasks()) == count + 1
    task = tasks.list_tasks()[-1]
    assert (task.title, task.category) == ("Performance check-in: Ana", "Coaching")
    assert (task.due_date, task.notes) == (day(2), "Before")

    tasks.change(task.id, due_date=day(4), notes="Changed", status=Status.IN_PROGRESS)
    (stored,) = coaching.list_all()
    assert (stored.day, stored.preparation) == (day(4), "Changed")
    coaching.save(replace(stored, task_status=Status.COMPLETED, log="Done"))
    assert tasks.get(task.id).status == Status.COMPLETED
    assert len(tasks.list_completions(task.id)) == 1


def test_completed_without_a_log_still_asks_for_one(coaching, tasks, members):
    coaching.save(session(members[0], 3, task_status=Status.COMPLETED))
    tasks.add("General", "Coaching", status=Status.COMPLETED)
    statuses = {s.title: s.status(TODAY) for s in coaching.list_all()}
    assert statuses == {
        "Performance check-in: Ana": SessionStatus.TO_LOG,
        "General": SessionStatus.COMPLETED,
    }


def test_repeating_task_keeps_each_past_session(coaching, tasks, members):
    task = tasks.add("Weekly", "Coaching", due_date=day(-7), notes="Zoom", repeat=Repeat.WEEKLY)
    (blank,) = coaching.list_all()
    coaching.save(
        replace(blank, member=members[0], log="First", actions=(Action("A", day(1)),))
    )
    tasks.set_status(task.id, Status.COMPLETED, today=day(-6))
    assert tasks.reopen_repeating_tasks(TODAY) == 1

    past, current = coaching.list_all()
    assert (past.day, past.log, past.preparation) == (day(-7), "First", "Zoom")
    assert (past.is_past, len(past.actions)) == (True, 1)
    assert (current.day, current.log, current.actions) == (TODAY, None, ())
    assert current.member == members[0]

    before = tasks.get(task.id)
    coaching.save(replace(past, log="Corrected", day=day(-8)))
    assert tasks.get(task.id) == before
    assert coaching.list_all()[0].log == "Corrected"

    tasks.delete(task.id)  # the log of a session that took place is not lost with it
    (kept,) = coaching.list_all()
    assert (kept.log, kept.task_id, len(kept.actions)) == ("Corrected", None, 1)
    coaching.save(replace(kept, log="Again"))
    coaching.delete(coaching.list_all()[0])
    assert coaching.list_all() == []


def test_past_session_form_only_changes_the_session(page, members):
    entry = session(members[0], -7, title="Weekly", is_past=True, id=3, task_id=5)
    dialog = CoachingDialog(page, members, TODAY, entry)
    assert not any(f.isEnabled() for f in (dialog.title, dialog.priority, dialog.task_status))
    dialog.log.setPlainText("x")
    assert dialog.value() == replace(entry, log="x")
    dialog.deleteLater()


def test_title_follows_the_rt_until_the_user_writes_one(page, members):
    dialog = CoachingDialog(page, members, TODAY)
    dialog.member.setCurrentText("Ben")
    dialog.type.setCurrentText("Coaching")
    assert dialog.title.text() == "Coaching: Ben"
    dialog.title.setText("Mine")
    dialog.member.setCurrentText("Ana")
    assert dialog.title.text() == "Mine"
    dialog.deleteLater()


def test_removing_the_new_log_restores_the_status(page, members):
    dialog = CoachingDialog(page, members, TODAY)
    dialog.log.setPlainText("x")
    assert dialog.task_status.currentText() == "Completed"
    dialog.log.setPlainText("")
    assert dialog.task_status.currentText() == "To Do"
    dialog.log.setPlainText("x")
    dialog.task_status.setCurrentText("In Progress")
    dialog.log.setPlainText("xy")
    assert dialog.value().task_status == Status.IN_PROGRESS
    dialog.deleteLater()


def test_deleting_a_task_says_that_its_log_goes_too(window, coaching, tasks, members, monkeypatch):
    coaching.save(session(members[0], log="x"))
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args[2]) or QMessageBox.StandardButton.Yes,
    )
    during_dialog(lambda dialog: dialog._confirm_delete())
    window.edit_task(tasks.list_tasks()[-1].id)
    assert "coaching log and action plan" in questions[0]
    assert coaching.list_all() == []


def test_upgrade_turns_each_session_into_one_card(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:9])
        with closing(open_database(db_path)) as connection:
            connection.executescript(
                """
                INSERT INTO team_members (name, active) VALUES ('Ana', 0), ('Ben', 1);
                INSERT INTO coaching_sessions (id, member_id, day, type, preparation, log) VALUES
                    (3, 1, '2026-01-05', 'Coaching', 'p', 'l'),
                    (7, 2, '2026-02-05', 'Performance check-in', NULL, NULL);
                INSERT INTO coaching_actions (id, session_id, text, due_date, done) VALUES
                    (4, 3, 'First', '2026-01-10', 1), (9, 3, 'Second', '2026-01-11', 0);
                UPDATE categories SET name = 'Talks' WHERE name = 'Coaching';
                """
            )

    for _ in range(2):  # opening again must not add anything
        with closing(open_database(db_path)) as connection:
            logged, planned = CoachingRepository(connection).list_all()
            task = TaskRepository(connection).get(logged.task_id)
            assert len(TaskRepository(connection).list_tasks()) == 12
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert (logged.id, logged.member.name, logged.day) == (3, "Ana", date(2026, 1, 5))
        assert (logged.type, logged.preparation, logged.log) == ("Coaching", "p", "l")
        assert logged.actions == (
            Action("First", date(2026, 1, 10), True, 4),
            Action("Second", date(2026, 1, 11), False, 9),
        )
        assert (planned.id, planned.title) == (7, "Performance check-in: Ben")
        assert planned.task_status == Status.TO_DO
        assert (task.category, task.status, task.notes) == ("Talks", "Completed", "p")
    assert len(list(db_path.parent.glob("taskhub-backup-v9-*.db"))) == 1


def test_failed_upgrade_leaves_the_records_as_they_were(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:9])
        with closing(open_database(db_path)) as connection:
            connection.execute("INSERT INTO team_members (name) VALUES ('Ana')")
            connection.execute(
                "INSERT INTO coaching_sessions (member_id, day, type, log)"
                " VALUES (1, '2026-01-05', 'Coaching', 'l')"
            )

    def move_then_crash(connection):
        MIGRATIONS[9](connection)
        raise RuntimeError("simulated crash")

    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", (*MIGRATIONS[:9], move_then_crash))
        with pytest.raises(RuntimeError):
            open_database(db_path)
    with closing(sqlite3.connect(db_path)) as connection:
        assert connection.execute("SELECT day, log FROM coaching_sessions").fetchall() == [
            ("2026-01-05", "l")
        ]
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 11
    with closing(open_database(db_path)) as connection:
        assert CoachingRepository(connection).list_all()[0].log == "l"
