import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QLabel, QMessageBox

from taskhub.core.escalations import Escalation, EscalationStatus
from taskhub.core.models import TrackedWork
from taskhub.database import migrations
from taskhub.database.connection import open_database
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.database.migrations import MIGRATIONS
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
def window(app, connection):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(3).click()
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
    escalations.save(new, TODAY)
    (stored,) = escalations.list_all()
    assert stored == replace(new, id=stored.id)

    changed = replace(stored, client="Other", due_date=None, status=EscalationStatus.WAITING)
    escalations.save(changed, TODAY)
    assert escalations.list_all() == [changed]
    escalations.delete(stored.id)
    assert escalations.list_all() == []


def test_client_and_issue_are_required(escalations):
    with pytest.raises(sqlite3.IntegrityError):
        escalations.save(escalation(client=" "), TODAY)


def test_resolved_day_is_recorded_once_and_cleared_on_reopening(escalations):
    escalations.save(escalation(status=EscalationStatus.RESOLVED), YESTERDAY)
    (stored,) = escalations.list_all()
    assert stored.resolved_on == YESTERDAY
    escalations.save(replace(stored, notes="More"), TODAY)
    assert escalations.list_all()[0].resolved_on == YESTERDAY
    escalations.save(replace(stored, status=EscalationStatus.OPEN), TODAY)
    assert escalations.list_all()[0].resolved_on is None


def test_order_is_by_due_date_with_resolved_last(escalations):
    escalations.save(escalation("Resolved", status=EscalationStatus.RESOLVED), TODAY)
    escalations.save(escalation("No date"), TODAY)
    escalations.save(escalation("Later", due_date=TODAY + timedelta(3)), TODAY)
    escalations.save(escalation("Sooner", due_date=TODAY), TODAY)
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
    escalations.save(escalation(due_date=YESTERDAY), TODAY)
    window.refresh()
    assert page.summary.text() == "1 unresolved, 1 overdue"
    assert column(window, 3)[0].endswith("overdue")
    assert not any(button.isEnabled() for button in page.status_buttons.values())

    page.table.selectRow(0)
    page.status_buttons[EscalationStatus.WAITING].click()
    assert column(window, 4) == ["Waiting"]
    page.status_buttons[EscalationStatus.RESOLVED].click()
    assert column(window, 4) == []
    page.show_resolved.click()
    assert column(window, 4)[0].startswith("Resolved ")
    page.table.selectRow(0)
    page.status_buttons[EscalationStatus.OPEN].click()
    assert escalations.list_all()[0].status == EscalationStatus.OPEN


def test_deleting_an_escalation(window, escalations, monkeypatch):
    escalations.save(escalation(), TODAY)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    during_dialog(lambda dialog: dialog._confirm_delete())
    window.escalations_page.open(escalations.list_all()[0])
    assert escalations.list_all() == []


def test_unresolved_escalations_show_on_the_calendar_and_open(window, escalations):
    escalations.save(escalation(next_step="Call them", due_date=TODAY), TODAY)
    escalations.save(escalation("Done", due_date=TODAY, status=EscalationStatus.RESOLVED), TODAY)
    window.refresh()
    window.page_buttons.button(0).click()
    items = window.dashboard.week._days.findChildren(QFrame, "item")
    assert [(i.title, i.detail) for i in items] == [("Acme: Call them", "Escalation due")]

    during_dialog(lambda dialog: dialog.notes.setPlainText("x") or dialog.save_button.click())
    QTest.mouseClick(items[0], Qt.MouseButton.LeftButton)
    QTest.qWait(200)
    assert escalations.list_all()[0].notes == "x"


def test_card_shows_unresolved_escalations(window, escalations):
    escalations.save(escalation(), TODAY)
    escalations.save(escalation(status=EscalationStatus.WAITING), TODAY)
    escalations.save(escalation(status=EscalationStatus.RESOLVED), TODAY)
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
