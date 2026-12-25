"""Rows that show their own actions, the task strip and the line for the current time."""

from datetime import date, datetime, time, timedelta

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from taskhub.core.escalations import Escalation, EscalationStatus
from taskhub.core.events import CalendarEvent
from taskhub.core.models import Status
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.ui import week_view
from taskhub.ui.record_table import RecordTable
from tests.test_ui import app, connection, tasks, window  # noqa: F401

TODAY = date.today()


class Record:
    def __init__(self, id, done=False):
        self.id = id
        self.done = done


@pytest.fixture
def table(app):  # noqa: F811
    table = RecordTable(("Name", "State"), flexible=("Name",), empty_text="Nothing here")
    table.used = []
    table.finish = table.add_action(
        "Finish", "check", lambda r: table.used.append(("finish", r.id)), lambda r: not r.done
    )
    table.change = table.add_action("Edit", "edit", lambda r: table.used.append(("edit", r.id)))
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 50)  # somewhere to move the mouse to
    layout.addWidget(table)
    host.resize(900, 350)
    host.show()
    host.activateWindow()
    show(table, Record(1), Record(2, done=True), Record(3))
    QTest.qWait(20)
    yield table
    host.close()
    host.deleteLater()


def show(table, *records, groups=None):
    table.show_records(records, [[(str(r.id), None), ("x", "#FED140")] for r in records], groups)


def point_at(table, row):
    position = QPoint(20, table.rowViewportPosition(row) + table.rowHeight(row) - 5)
    QTest.mouseMove(table.viewport(), position)
    QTest.qWait(10)


def test_actions_belong_to_the_row_under_the_mouse(table):
    assert not table.finish.isEnabled()
    table.selectRow(0)
    assert table.finish.isVisible()

    point_at(table, 2)
    table.finish.click()
    assert table.used == [("finish", 3)]
    assert table.selected_record().id == 3


def test_mouse_can_move_from_a_row_to_its_action(table):
    window = table.window().windowHandle()

    def move(widget, position):
        QTest.mouseMove(window, widget.mapTo(table.window(), position))
        QTest.qWait(20)

    move(table.viewport(), QPoint(20, table.rowViewportPosition(2) + 20))
    assert table.hovered_row == 2
    middle = table.finish.rect().center()
    move(table.finish, middle)
    assert table.hovered_row == 2
    assert table.finish.isVisible()
    position = table.finish.mapTo(table.window(), middle)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, pos=position)
    assert table.used == [("finish", 3)]

    move(table.window(), QPoint(20, 330))
    assert table.hovered_row == -1


def test_only_available_actions_are_shown_and_the_first_has_a_text(table):
    table.selectRow(0)
    assert (table.finish.text().strip(), table.change.text()) == ("Finish", "")
    assert (table.change.accessibleName(), table.change.toolTip()) == ("Edit", "Edit")
    table.selectRow(1)
    assert table.finish.isHidden()
    assert table.change.text().strip() == "Edit"
    table.change.click()
    assert table.used == [("edit", 2)]


def test_actions_go_away_with_their_row(table):
    point_at(table, 2)
    show(table, Record(1))
    table._set_hovered_row(-1)
    assert table.hovered_row == -1
    assert not table.finish.isEnabled()
    assert not table._bar.isVisible()
    show(table)
    assert table._actions_width == 0
    table.grab()  # draws the text for an empty table


def test_actions_have_room_of_their_own_only_in_a_wide_table(table):
    last = table.columnCount() - 1
    assert table.columnWidth(last) >= table._bar.sizeHint().width() > 0
    table.window().resize(600, 350)
    QTest.qWait(10)
    assert table.columnWidth(last) == 0
    table.selectRow(0)
    assert table._bar.geometry().right() <= table.viewport().width()


def test_first_row_of_a_group_has_room_for_its_name(table):
    show(table, Record(1), Record(2), Record(3), groups=["A", "A", "B"])
    assert [table.group_above(row) for row in range(3)] == ["A", None, "B"]
    assert table.rowHeight(0) == table.rowHeight(2) > table.rowHeight(1)
    table.selectRow(2)
    bar = table._bar.geometry()
    assert bar.top() > table.rowViewportPosition(2)
    table.grab()


def test_actions_can_be_reached_with_the_keyboard(table):
    table.setFocus()
    table.selectRow(0)
    QTest.keyClick(table, Qt.Key.Key_Tab)
    assert table.finish.hasFocus()
    QTest.keyClick(table.finish, Qt.Key.Key_Space)
    assert table.used == [("finish", 1)]


def test_hovered_row_is_changed_not_the_selected_one(window, connection):  # noqa: F811
    escalations = EscalationRepository(connection)
    for client in ("Acme", "Beta"):
        escalations.save(Escalation(client, "Late report", TODAY))
    window.refresh()
    window.page_buttons.button(5).click()
    page = window.escalations_page
    page.table.selectRow(0)
    other = page.table.record(1)
    page.table._set_hovered_row(1)
    page.status_buttons[EscalationStatus.WAITING].click()
    changed = [e.id for e in escalations.list_all() if e.status == EscalationStatus.WAITING]
    assert changed == [other.id]


# The task strip


def test_every_task_has_one_mark(window, tasks):  # noqa: F811
    page = window.dashboard
    tasks.change(1, status=Status.IN_PROGRESS, due_date=TODAY - timedelta(days=1))
    window.refresh()
    assert page.overdue.count() == 1  # and not also in progress
    assert sum(group.count() for group in page._groups) == len(tasks.list_tasks())
    assert page.overdue.accessibleName() == "1 overdue"
    assert page.progress_text.text() == "0 of 10\ncompleted"


@pytest.mark.parametrize("count", [0, 1, 40, 5000])
def test_marks_fit_with_any_number_of_tasks(window, count):  # noqa: F811
    window.page_buttons.button(0).click()
    window.dashboard.to_do.show_count(count)
    QTest.qWait(30)
    window.dashboard.to_do.grab()


# The line for the current time


class Clock(datetime):
    moment = time(12)

    @classmethod
    def now(cls, tz=None):
        return datetime.combine(TODAY, cls.moment)


def today_column(window):  # noqa: F811
    """What is shown today, from top to bottom; the line is its time."""
    days = window.dashboard.week._days.findChildren(QFrame, "day")
    (column,) = [day for day in days if day.property("today")]
    shown = []
    for index in range(column.layout().count()):
        widget = column.layout().itemAt(index).widget()
        if isinstance(widget, week_view._NowLine):
            shown.append(widget._time)
        elif isinstance(widget, week_view._Item):
            shown.append(widget.title)
    return shown


def test_line_moves_through_the_day(window, connection, monkeypatch):  # noqa: F811
    monkeypatch.setattr(week_view, "datetime", Clock)
    calendars = CalendarRepository(connection)
    window.refresh()
    assert today_column(window) == []  # no line on a day without times

    for title, hour in (("Late", 15), ("Early", 9)):
        start = datetime.combine(TODAY, time(hour))
        calendars.add_event(CalendarEvent(title, start, start + timedelta(minutes=30)))
    midnight = datetime.combine(TODAY, time())
    calendars.add_event(
        CalendarEvent("All day", midnight, midnight + timedelta(days=1), all_day=True)
    )
    window.refresh()
    assert today_column(window) == ["Early", "12:00", "Late", "All day"]
    for moment, expected in (
        (time(8), ["08:00", "Early", "Late", "All day"]),
        (time(16), ["Early", "Late", "16:00", "All day"]),
    ):
        Clock.moment = moment
        window._check_for_new_day()
        assert today_column(window) == expected
    Clock.moment = time(12)

    window.dashboard.week._move(7)
    assert window.dashboard.week._now_line is None
    window.dashboard.week.update_now()
