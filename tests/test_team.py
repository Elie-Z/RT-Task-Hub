import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, time, timedelta

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QInputDialog, QLabel, QMessageBox

from taskhub.core.models import TrackedWork
from taskhub.core.team import (
    CorrectionResult,
    Decision,
    PtoRequest,
    PtoType,
    TimeCorrection,
)
from taskhub.database import migrations
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.names import InvalidNameError
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui.formatting import describe_overlaps, format_period, format_times
from taskhub.ui.team_dialogs import CorrectionDialog, PtoDialog
from tests.test_ui import app, card_for, create_window, during_dialog  # noqa: F401 (app is a fixture)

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
def window(app, connection, team):  # noqa: F811
    window = create_window(connection)
    window.show()
    window.page_buttons.button(3).click()
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def pto(member, first=0, last=0, **details):
    return PtoRequest(member, TODAY + timedelta(first), TODAY + timedelta(last), **details)


def correction(member, **details):
    return TimeCorrection(member, TODAY, time(9), None, time(9), time(17), **details)


def rows(table):
    return [
        [table.item(row, column).text() for column in range(table.columnCount() - 1)]
        for row in range(table.rowCount())
    ]


# Storage


def test_members_are_listed_by_name_and_names_are_unique(team, members):
    team.add_member("  alex ")
    assert [m.name for m in team.list_members()] == ["alex", "Ana", "Ben"]
    for name in ("", "ANA"):
        with pytest.raises(InvalidNameError):
            team.add_member(name)
    with pytest.raises(InvalidNameError):
        team.rename_member(members[0].id, "ben")
    team.rename_member(members[0].id, "ANA")
    assert "ANA" in [m.name for m in team.list_members()]


def test_removed_member_keeps_records_and_can_return(team, members):
    ana, ben = members
    team.save_pto(pto(ana))
    team.remove_member(ana.id)
    assert team.list_members() == [ben]
    assert team.list_pto()[0].member == ana
    with pytest.raises(InvalidNameError):
        team.rename_member(ben.id, "Ana")

    team.add_member("ana")
    assert [(m.id, m.name) for m in team.list_members()] == [(ana.id, "ana"), (ben.id, "Ben")]


def test_pto_is_stored_changed_and_deleted(team, members):
    request = pto(members[0], 1, 3, type=PtoType.SICK, notes="Doctor")
    team.save_pto(request)
    (stored,) = team.list_pto()
    assert stored == replace(request, id=stored.id)

    changed = replace(stored, member=members[1], decision=Decision.APPROVED, plotted=True)
    team.save_pto(changed)
    assert team.list_pto() == [changed]
    team.delete_pto(stored.id)
    assert team.list_pto() == []


def test_only_approved_pto_can_be_plotted(team, members):
    team.save_pto(pto(members[0], decision=Decision.APPROVED, plotted=True))
    team.save_pto(replace(team.list_pto()[0], decision=Decision.DECLINED))
    assert not team.list_pto()[0].plotted


def test_pto_cannot_end_before_it_starts(team, members):
    with pytest.raises(sqlite3.IntegrityError):
        team.save_pto(pto(members[0], 2, 1))


def test_correction_is_stored_changed_and_deleted(team, members):
    team.save_correction(correction(members[0], reason="Forgot to clock out"))
    (stored,) = team.list_corrections()
    assert stored == correction(members[0], reason="Forgot to clock out", id=stored.id)

    changed = replace(stored, recorded_start=None, result=CorrectionResult.VALIDATED)
    team.save_correction(changed)
    assert team.list_corrections() == [changed]
    team.delete_correction(stored.id)
    assert team.list_corrections() == []


def test_midnight_is_not_mistaken_for_a_missing_time(team, members):
    team.save_correction(replace(correction(members[0]), recorded_end=time(0)))
    assert team.list_corrections()[0].recorded_end == time(0)
    assert format_times(time(16), time(0)) == "16:00–00:00"


def test_counting_open_work(team, members):
    for request in (
        pto(members[0]),
        pto(members[0], decision=Decision.APPROVED),
        pto(members[1], decision=Decision.APPROVED, plotted=True),
        pto(members[1], decision=Decision.DECLINED),
    ):
        team.save_pto(request)
    team.save_correction(correction(members[0]))
    team.save_correction(correction(members[0], result=CorrectionResult.REJECTED))
    assert team.count_open_work() == {
        TrackedWork.PTO_REVIEW: 1,
        TrackedWork.PTO_PLOTTING: 1,
        TrackedWork.TIME_CORRECTIONS: 1,
    }


def test_overlaps_name_only_approved_time_off_on_shared_days(members):
    ana, ben = members
    stored = [
        pto(ben, 0, 2, decision=Decision.APPROVED, id=1),
        pto(ben, 3, 5, decision=Decision.APPROVED, id=2),
        pto(ben, 2, 2, id=3),
    ]
    text = describe_overlaps(pto(ana, 2, 2), stored, TODAY)
    assert text.count("Ben") == 1
    assert describe_overlaps(pto(ana, 6, 7), stored, TODAY) == ""
    assert describe_overlaps(stored[0], stored, TODAY) == ""


def test_upgrading_the_previous_version_links_the_starter_tasks(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:5])
        with closing(open_database(db_path)) as connection:
            connection.execute("UPDATE tasks SET title = 'Renamed' WHERE id = 1")
            connection.execute("DELETE FROM tasks WHERE id = 2")

    with closing(open_database(db_path)) as connection:
        tracked = {t.title: t.tracks for t in TaskRepository(connection).list_tasks() if t.tracks}
    assert tracked == {
        "Renamed": TrackedWork.PTO_REVIEW,
        "Validate time corrections": TrackedWork.TIME_CORRECTIONS,
        "Performance Check-In & Coaching": TrackedWork.COACHING_SESSIONS,
        "Prepare coaching discussion notes": TrackedWork.COACHING_NOTES,
        "Complete coaching logs and action plans": TrackedWork.COACHING_LOGS,
        "Address client escalations": TrackedWork.ESCALATIONS,
        "Coordinate RT engagement initiatives": TrackedWork.ENGAGEMENT,
    }
    assert len(list(db_path.parent.glob("taskhub-backup-v5-*.db"))) == 1


def test_period_shows_the_year_only_where_needed():
    today = date(2026, 12, 23)
    assert format_period(today, today, today) == "23 Dec"
    assert format_period(date(2027, 1, 4), date(2027, 1, 6), today) == "4 Jan – 6 Jan 2027"
    assert format_period(date(2026, 12, 30), date(2027, 1, 2), today) == "30 Dec – 2 Jan 2027"


# Interface


def test_adding_first_asks_for_rts_when_there_are_none(window, team, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("Ana", True))

    def add_member_then_request(dialog):
        assert not dialog.rename_button.isEnabled()
        dialog.add_button.click()
        assert dialog.rename_button.isEnabled()
        during_dialog(lambda form: form.save_button.click())

    during_dialog(add_member_then_request)
    window.team_page.add_pto_button.click()
    assert [m.name for m in team.list_members()] == ["Ana"]
    assert len(team.list_pto()) == 1


def test_pto_from_request_to_plotted(window, team, members):
    page = window.team_page
    team.save_pto(pto(members[0], notes="Family\ntrip"))
    window.refresh()
    assert page.pto_summary.text() == "1 to review, 0 to plot"
    assert not page.approve_button.isEnabled()

    page.pto_table.selectRow(0)
    page.approve_button.click()
    assert page.pto_summary.text() == "0 to review, 1 to plot"
    assert rows(page.pto_table)[0][3:] == ["Approved", "Not yet", "Family trip"]

    page.plot_button.click()  # the row stays selected
    assert team.list_pto()[0].plotted
    assert rows(page.pto_table)[0][4] == "Yes"
    assert not page.plot_button.isEnabled()


def test_approving_overlapping_pto_asks_first(window, team, members, monkeypatch):
    team.save_pto(pto(members[0], 0, 2, decision=Decision.APPROVED, plotted=True))
    team.save_pto(pto(members[1], 1, 1))
    window.refresh()
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes]
    questions = []

    def question(*args):
        questions.append(args[2])
        return answers[len(questions) - 1]

    monkeypatch.setattr(QMessageBox, "question", question)
    window.team_page.pto_table.selectRow(1)
    window.team_page.approve_button.click()
    assert "Ana" in questions[0]
    assert team.list_pto()[1].decision == Decision.PENDING
    window.team_page.approve_button.click()
    assert team.list_pto()[1].decision == Decision.APPROVED


def test_finished_records_are_hidden_until_asked_for(window, team, members):
    page = window.team_page
    team.save_pto(pto(members[0], -3, -2, decision=Decision.APPROVED, plotted=True))
    team.save_pto(pto(members[0], -3, -2, decision=Decision.APPROVED))
    team.save_pto(pto(members[0], decision=Decision.DECLINED))
    team.save_pto(pto(members[0], 0, 0, decision=Decision.APPROVED, plotted=True))
    team.save_correction(correction(members[0]))
    window.refresh()
    assert page.pto_table.rowCount() == 2
    page.show_all_pto.click()
    assert page.pto_table.rowCount() == 4

    page.correction_table.selectRow(0)
    page.validate_button.click()
    assert page.correction_table.rowCount() == 0
    page.show_all_corrections.click()
    assert rows(page.correction_table)[0][2:5] == [
        "In 09:00, no clock-out",
        "09:00–17:00",
        "Validated",
    ]


def test_double_click_edits_a_record(window, team, members):
    team.save_correction(correction(members[0]))
    window.refresh()
    table = window.team_page.correction_table

    def change(dialog):
        dialog.member.setCurrentText("Ben")
        dialog.save_button.click()

    during_dialog(change)
    table.selectRow(0)
    table.doubleClicked.emit(table.model().index(0, 0))
    assert rows(table)[0][0] == "Ben"


def test_deleting_a_request(window, team, members, monkeypatch):
    team.save_pto(pto(members[0]))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    during_dialog(lambda dialog: dialog._confirm_delete())
    window.team_page.open_pto(team.list_pto()[0])
    assert team.list_pto() == []


def test_approved_pto_appears_on_the_calendar_and_opens(window, team, members):
    team.save_pto(pto(members[0], decision=Decision.APPROVED))
    team.save_pto(pto(members[1]))
    window.refresh()
    window.page_buttons.button(0).click()
    items = window.dashboard.week._days.findChildren(QFrame, "item")
    assert [(item.title, item.detail) for item in items] == [("Ana", "On PTO")]

    during_dialog(lambda dialog: dialog.notes.setPlainText("x") or dialog.save_button.click())
    QTest.mouseClick(items[0], Qt.MouseButton.LeftButton)
    QTest.qWait(200)
    assert team.list_pto()[0].notes == "x"


def test_cards_show_open_work(window, team, members):
    def open_work(task_id):
        label = card_for(window, task_id).findChild(QLabel, "openWork")
        return label.text() if label else None

    assert [open_work(1), open_work(2), open_work(3), open_work(4)] == [None] * 4
    team.save_pto(pto(members[0]))
    team.save_pto(pto(members[1]))
    team.save_correction(correction(members[0]))
    window.refresh()
    assert [open_work(1), open_work(2), open_work(3)] == ["2 to review", None, "1 to validate"]


def test_forms_keep_every_field(window, members):
    gone = replace(members[0], id=99, name="Left the team")
    request = pto(gone, 1, 4, type=PtoType.OTHER, decision=Decision.APPROVED, plotted=True, notes="a\nb", id=5)
    assert PtoDialog(window, members, [], TODAY, request).value() == request
    entry = correction(gone, result=CorrectionResult.REJECTED, reason="c", id=6)
    assert CorrectionDialog(window, members, TODAY, entry).value() == entry


def test_changing_plotted_dates_needs_plotting_again(window, members):
    request = pto(members[0], 1, 2, decision=Decision.APPROVED, plotted=True, id=5)
    dialog = PtoDialog(window, members, [], TODAY, request)
    dialog.first_day.setDate(QDate(TODAY + timedelta(5)))
    assert dialog.value().last_day == TODAY + timedelta(5)
    assert not dialog.value().plotted

    dialog.last_day.setDate(QDate(TODAY))
    assert not dialog.save_button.isEnabled()
