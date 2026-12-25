import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QLabel, QMessageBox

from taskhub.core.escalations import Escalation, EscalationStatus
from taskhub.core.models import Priority, Repeat, Status, TrackedWork
from taskhub.database import migrations
from taskhub.database.connection import open_database
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.notices import clear_notice, read_notice
from taskhub.database.task_repository import TaskRepository
from taskhub.ui.escalations_page import EscalationDialog
from tests.test_ui import app, card_for, create_window, during_dialog  # noqa: F401

TODAY = date.today()
YESTERDAY = TODAY - timedelta(1)


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def escalations(connection):
    return EscalationRepository(connection)


@pytest.fixture
def tasks(connection):
    return TaskRepository(connection)


@pytest.fixture
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(5).click()
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def escalation(client="Acme", **details):
    return Escalation(client, "Late report", TODAY, **details)


def column(window, index):
    table = window.escalations_page.table
    return [table.item(row, index).text() for row in range(table.rowCount())]


def test_escalation_is_stored_changed_and_deleted(escalations):
    new = escalation(next_step="Call", due_date=TODAY, notes="a\nb")
    escalations.save(new)
    (stored,) = escalations.list_all()
    assert stored == replace(new, id=stored.id)

    changed = replace(stored, client="Other", due_date=None, status=EscalationStatus.WAITING)
    escalations.save(changed)
    assert escalations.list_all() == [changed]
    escalations.delete(stored.id)
    assert escalations.list_all() == []


def test_failed_save_changes_nothing(escalations, tasks):
    before = tasks.list_tasks()
    with pytest.raises(sqlite3.IntegrityError):
        escalations.save(Escalation("Acme", " ", TODAY))
    assert tasks.list_tasks() == before


def test_resolved_day_is_recorded_once_and_cleared_on_reopening(escalations, connection):
    escalations.save(escalation(status=EscalationStatus.RESOLVED))
    assert escalations.list_all()[0].resolved_on == TODAY
    yesterday = datetime.combine(YESTERDAY, time(12)).astimezone(UTC).isoformat()
    connection.execute("UPDATE completions SET completed_at = ?", (yesterday,))
    (stored,) = escalations.list_all()
    assert stored.resolved_on == YESTERDAY
    escalations.save(replace(stored, notes="More"))
    assert escalations.list_all()[0].resolved_on == YESTERDAY
    escalations.save(replace(stored, status=EscalationStatus.OPEN))
    assert escalations.list_all()[0].resolved_on is None


def test_order_is_by_due_date_with_resolved_last(escalations):
    escalations.save(escalation("Resolved", status=EscalationStatus.RESOLVED))
    escalations.save(escalation("No date"))
    escalations.save(escalation("Later", due_date=TODAY + timedelta(3)))
    escalations.save(escalation("Sooner", due_date=TODAY))
    assert [e.client for e in escalations.list_all()] == [
        "Sooner",
        "Later",
        "No date",
        "Resolved",
    ]


def test_overdue_means_unresolved_and_past_the_due_date():
    late = escalation(due_date=YESTERDAY)
    assert late.is_overdue(TODAY)
    assert replace(late, status=EscalationStatus.WAITING).is_overdue(TODAY)
    assert not replace(late, status=EscalationStatus.RESOLVED).is_overdue(TODAY)
    assert not replace(late, due_date=TODAY).is_overdue(TODAY)
    assert not replace(late, due_date=None).is_overdue(TODAY)


def test_upgrading_the_previous_version_links_the_starter_task(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:6])
        with closing(open_database(db_path)) as connection:
            connection.execute("INSERT INTO team_members (name) VALUES ('Ana')")

    with closing(open_database(db_path)) as connection:
        linked = [
            t.title
            for t in TaskRepository(connection).list_tasks()
            if t.tracks == TrackedWork.ESCALATIONS
        ]
        assert connection.execute("SELECT name FROM team_members").fetchone()["name"] == "Ana"
    assert linked == ["Address client escalations"]
    assert len(list(db_path.parent.glob("taskhub-backup-v6-*.db"))) == 1


def test_adding_an_escalation_needs_client_and_issue(window, escalations):
    def fill(dialog):
        assert not dialog.save_button.isEnabled()
        dialog.client.setText("Acme")
        assert not dialog.save_button.isEnabled()
        dialog.issue.setText("Late report")
        dialog.has_due_date.setChecked(True)
        dialog.save_button.click()

    during_dialog(fill)
    window.escalations_page.add_button.click()
    (stored,) = escalations.list_all()
    assert (stored.client, stored.issue, stored.due_date) == ("Acme", "Late report", TODAY)
    assert window.escalations_page.summary.text() == "1 unresolved, 0 overdue"


def test_status_buttons_and_resolved_filter(window, escalations):
    page = window.escalations_page
    escalations.save(escalation(due_date=YESTERDAY))
    window.refresh()
    assert page.summary.text() == "1 unresolved, 1 overdue"
    assert column(window, 3)[0].endswith("overdue")
    assert not any(button.isEnabled() for button in page.status_buttons.values())

    page.table.selectRow(0)
    page.status_buttons[EscalationStatus.WAITING].click()
    assert column(window, 5) == ["Waiting"]
    page.status_buttons[EscalationStatus.RESOLVED].click()
    assert column(window, 5) == []
    page.show_resolved.click()
    assert column(window, 5)[0].startswith("Resolved ")
    page.table.selectRow(0)
    page.status_buttons[EscalationStatus.OPEN].click()
    assert escalations.list_all()[0].status == EscalationStatus.OPEN


def test_deleting_an_escalation(window, escalations, monkeypatch):
    escalations.save(escalation())
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    during_dialog(lambda dialog: dialog._confirm_delete())
    window.escalations_page.open(escalations.list_all()[0])
    assert escalations.list_all() == []


def test_unresolved_escalations_show_on_the_calendar_and_open(window, escalations):
    escalations.save(escalation(next_step="Call them", due_date=TODAY))
    escalations.save(escalation("Done", due_date=TODAY, status=EscalationStatus.RESOLVED))
    window.refresh()
    window.page_buttons.button(0).click()
    items = window.dashboard.week._days.findChildren(QFrame, "item")
    assert [(i.title, i.detail) for i in items] == [("Acme: Call them", "Escalation due")]

    during_dialog(lambda dialog: dialog.notes.setPlainText("x") or dialog.save_button.click())
    QTest.mouseClick(items[0], Qt.MouseButton.LeftButton)
    QTest.qWait(200)
    assert escalations.list_all()[0].notes == "x"


def test_card_shows_unresolved_escalations(window, escalations):
    escalations.save(escalation())
    escalations.save(escalation(status=EscalationStatus.WAITING))
    escalations.save(escalation(status=EscalationStatus.RESOLVED))
    window.refresh()
    assert card_for(window, 8).findChild(QLabel, "openWork").text() == "2 unresolved"


def test_form_keeps_every_field(window):
    entry = escalation(
        next_step="Call",
        due_date=YESTERDAY,
        status=EscalationStatus.RESOLVED,
        notes="n",
        resolved_on=YESTERDAY,
        id=4,
    )
    assert EscalationDialog(window, ["Acme"], TODAY, entry).value() == entry


# One record, shown on the board and on this page


def test_board_task_appears_on_the_page_and_leaves_with_its_category(window, tasks):
    task = tasks.add("Late report", "Escalations", Priority.LOW, due_date=TODAY, notes="n")
    window.refresh()
    assert [column(window, i) for i in (0, 1, 4, 5)] == [[""], ["Late report"], ["Low"], ["Open"]]
    tasks.change(task.id, category="Engagement")
    window.refresh()
    assert column(window, 1) == []


def test_page_and_board_change_the_same_task(window, tasks, escalations):
    count = len(tasks.list_tasks())
    escalations.save(escalation(next_step="Call", due_date=TODAY, notes="n"))
    assert len(tasks.list_tasks()) == count + 1
    task = tasks.list_tasks()[-1]
    assert (task.title, task.category, task.priority) == ("Late report", "Escalations", "High")
    assert (task.due_date, task.notes, task.full_title) == (TODAY, "n", "Acme: Late report")

    tasks.change(task.id, title="Later report", priority=Priority.LOW, notes="more")
    (stored,) = escalations.list_all()
    assert (stored.issue, stored.priority, stored.notes) == ("Later report", "Low", "more")
    assert (stored.client, stored.next_step) == ("Acme", "Call")

    tasks.change(task.id, repeat=Repeat.WEEKLY)
    escalations.save(replace(stored, notes="again"))
    assert tasks.get(task.id).repeat == Repeat.WEEKLY


@pytest.mark.parametrize("status", EscalationStatus)
def test_every_status_matches_a_column_of_the_board(status, escalations, tasks):
    escalations.save(escalation(status=status))
    (stored,) = escalations.list_all()
    assert stored.status == status
    assert tasks.get(stored.id).status == status.task_status


def test_moving_a_waiting_card_ends_the_wait(window, escalations, tasks):
    escalations.save(escalation(status=EscalationStatus.WAITING))
    window.refresh()
    (stored,) = escalations.list_all()
    texts = [label.text() for label in card_for(window, stored.id).findChildren(QLabel)]
    assert "Acme: Late report" in texts
    assert "Waiting for someone else" in texts

    tasks.change(stored.id, notes="still waiting")
    assert escalations.list_all()[0].status == EscalationStatus.WAITING
    window.move_task(stored.id, Status.TO_DO)
    window.move_task(stored.id, Status.IN_PROGRESS)
    assert escalations.list_all()[0].status == EscalationStatus.IN_PROGRESS


def test_details_come_back_with_the_category(escalations, tasks):
    escalations.save(escalation(next_step="Call"))
    (stored,) = escalations.list_all()
    tasks.change(stored.id, category="Administration")
    assert escalations.list_all() == []
    assert tasks.get(stored.id).client is None
    tasks.change(stored.id, category="Escalations")
    assert escalations.list_all() == [stored]


def test_page_follows_a_renamed_category(window, connection, escalations):
    window._categories.rename("Escalations", "Client issues")
    escalations.save(escalation())
    window.refresh()
    assert column(window, 0) == ["Acme"]


def test_task_form_leads_to_the_escalation_form(window, escalations):
    def fill_task(dialog):
        assert not dialog.details_button.isVisible()
        dialog.category.setCurrentText("Escalations")
        assert not dialog.details_button.isEnabled()
        dialog.title.setText("Late report")
        during_dialog(fill_escalation)
        dialog.details_button.click()

    def fill_escalation(dialog):
        assert isinstance(dialog, EscalationDialog)
        assert dialog.save_button.isEnabled()  # a client is welcome, but not required here
        dialog.next_step.setText("Call")
        dialog.save_button.click()

    during_dialog(fill_task)
    window.create_task()
    (stored,) = escalations.list_all()
    assert (stored.issue, stored.client, stored.next_step) == ("Late report", None, "Call")


def test_task_that_counts_escalations_has_no_escalation_form(window):
    during_dialog(lambda dialog: checked.append(dialog.details_button.isVisible()))
    checked = []
    window.edit_task(8)
    assert checked == [False]


def test_upgrade_turns_each_escalation_into_one_card(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:9])
        with closing(open_database(db_path)) as connection:
            connection.executemany(
                "INSERT INTO escalations (client, issue, opened_on, next_step, due_date, status,"
                " notes, resolved_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    ("A", "One", "2026-01-02", "Call", "2026-01-09", "Open", "n", None),
                    ("B", "Two", "2026-01-03", None, None, "Waiting", None, None),
                    ("C", "Three", "2026-01-04", None, "2026-01-05", "Resolved", "", "2026-01-06"),
                ],
            )
            rows = connection.execute("SELECT * FROM tasks WHERE id <> 5")
            before = [tuple(r) for r in rows]

    notices = []
    for _ in range(2):  # opening again must not add anything
        with closing(open_database(db_path)) as connection:
            stored = EscalationRepository(connection).list_all()
            after = [tuple(r) for r in connection.execute("SELECT * FROM tasks")]
            notices.append(read_notice(connection))
            clear_notice(connection)
            assert read_notice(connection) is None
        # The last column links a starter task to a page, which a later upgrade adds for one.
        assert [r[:-1] for r in after[:10]] == [r[:-1] for r in before]
        assert len(after) == 13
        assert [replace(e, id=None) for e in stored] == [
            Escalation("A", "One", date(2026, 1, 2), "Call", date(2026, 1, 9), notes="n"),
            Escalation("B", "Two", date(2026, 1, 3), status=EscalationStatus.WAITING),
            Escalation(
                "C",
                "Three",
                date(2026, 1, 4),
                due_date=date(2026, 1, 5),
                status=EscalationStatus.RESOLVED,
                notes="",
                resolved_on=date(2026, 1, 6),
            ),
        ]
    assert "3 for escalations and 0 for coaching" in notices[0]
    assert notices[1] is None


def test_new_database_has_no_notice(connection):
    assert read_notice(connection) is None
