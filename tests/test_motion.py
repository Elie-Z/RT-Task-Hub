"""The animated parts of the interface: what they show, and that they always settle."""

import pytest
from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QPointF, Qt, QVariantAnimation
from PySide6.QtGui import QEnterEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from taskhub.core.models import Priority, Status
from taskhub.ui import motion
from taskhub.ui.board import _Gap
from taskhub.ui.motion import Glide, Overlay
from taskhub.ui.widgets import CountingLabel, Meter
from test_ui import app, card_for, connection, figures, tasks, titles, window  # noqa: F401

SETTLED_MS = 1200  # longer than the longest chain of animations


@pytest.fixture
def still(monkeypatch):
    monkeypatch.setattr(motion, "is_wanted", lambda: False)


def running(window):
    return [
        animation
        for animation in window.findChildren(QVariantAnimation)
        if animation.state() == QAbstractAnimation.State.Running
        and not type(animation).__name__.startswith("QStyle")
    ]


def enter(widget):
    middle = QPointF(widget.rect().center())
    QApplication.sendEvent(widget, QEnterEvent(middle, middle, middle))


def test_a_number_counts_up_but_its_text_is_right_at_once(window):
    label = CountingLabel("figure")
    label.setParent(window)
    label.show()
    label.show_number(40)
    assert label.text() == "40"
    QTest.qWait(120)
    assert 0 < label._shown.value < 40
    QTest.qWait(SETTLED_MS)
    assert label._shown.value == 40


def test_progress_waits_until_it_can_be_seen(window, tasks):
    ring = window.dashboard.progress_ring  # the board is in front
    window.move_task(1, Status.COMPLETED)
    QTest.qWait(300)
    assert ring.value() == 10
    assert ring._shown.value == 0
    window.page_buttons.button(0).click()
    QTest.qWait(SETTLED_MS)
    assert round(ring._shown.value) == 10


def test_meters_continue_from_what_they_showed(window):
    window.page_buttons.button(0).click()
    window.move_task(1, Status.COMPLETED)
    QTest.qWait(SETTLED_MS)
    before = window.dashboard._meters["PTO & Timekeeping"]
    assert before.shown() > 0
    window.refresh()
    after = window.dashboard._meters["PTO & Timekeeping"]
    assert after is not before
    assert after.shown() == before.shown()


def test_everything_appears_at_once_without_animations(still, window):
    window.page_buttons.button(0).click()
    window.move_task(1, Status.COMPLETED)
    QApplication.processEvents()
    page = window.dashboard
    assert page.progress_ring._shown.value == 10
    assert page.completed.figure.shown() == 1
    assert page._meters["PTO & Timekeeping"].shown() > 0
    window.page_buttons.button(1).click()
    window.move_task(1, Status.TO_DO)
    QApplication.processEvents()
    assert window.findChildren(Overlay) == []
    assert window.board._flying == []
    assert card_for(window, 1).isVisible()
    assert running(window) == []


def test_a_moved_card_flies_and_then_is_the_real_card(window):
    window.move_task(1, Status.COMPLETED)
    assert titles(window, Status.COMPLETED) == ["Review pending PTO requests"]  # already moved
    QTest.qWait(80)
    assert len(window.board._flying) == 1
    assert window.board.updatesEnabled()
    QTest.qWait(SETTLED_MS)
    card = card_for(window, 1)
    assert card.isVisible()
    assert not window.board._flying[0][1].isVisible()
    for column in window.board.columns.values():
        tops = [each.y() for each in column.cards]
        assert tops == sorted(tops)
        assert len(set(tops)) == len(tops)


def test_moving_cards_quickly_leaves_the_board_right(window, tasks):
    for status in (Status.IN_PROGRESS, Status.COMPLETED, Status.TO_DO, Status.COMPLETED):
        window.move_task(1, status)
        window.move_task(2, status)
        QTest.qWait(40)
    QTest.qWait(SETTLED_MS)
    assert window.board.updatesEnabled()
    shown = [card for column in window.board.columns.values() for card in column.cards]
    assert len(shown) == 10
    assert all(card.isVisible() for card in shown)
    assert {tasks.get(1).status, tasks.get(2).status} == {Status.COMPLETED}
    assert running(window) == []


def test_unchanged_cards_are_kept(window, tasks):
    unchanged = card_for(window, 2)
    moved = card_for(window, 1)
    window.move_task(1, Status.COMPLETED)
    assert card_for(window, 2) is unchanged
    assert card_for(window, 1) is not moved
    values = {
        name: getattr(tasks.get(2), name)
        for name in ("category", "status", "due_date", "notes", "repeat")
    }
    tasks.update(2, title="Renamed", priority=Priority.LOW, **values)
    window.refresh()
    assert card_for(window, 2).task.title == "Renamed"


def test_nothing_runs_while_idle(window):
    window.page_buttons.button(0).click()
    window.page_buttons.button(7).click()
    window.page_buttons.button(1).click()
    QTest.qWait(SETTLED_MS)
    assert running(window) == []
    assert window.findChildren(Overlay) == []


def test_card_actions_appear_and_do_not_cover_the_title(window, tasks):
    card = card_for(window, 1)
    enter(card)
    QTest.qWait(300)
    actions = card.actions.findChildren(QPushButton)
    assert [button.text() for button in actions] == ["Start", "Complete"]
    assert card.actions.isVisible()
    title = card.findChild(QLabel, "cardTitle")
    assert not card.actions.geometry().intersects(title.geometry())
    height = card.height()

    QApplication.sendEvent(card, QEvent(QEvent.Type.Leave))
    QTest.qWait(300)
    assert not card.actions.isVisible()
    assert card.height() == height

    enter(card)
    actions[1].click()
    QTest.qWait(50)
    assert tasks.get(1).status == Status.COMPLETED


def test_card_actions_work_with_the_keyboard(window, tasks):
    window.activateWindow()
    QTest.qWait(20)
    card = card_for(window, 1)
    card.setFocus()
    QTest.qWait(250)
    assert card.actions.isVisible()
    QTest.keyClick(card, Qt.Key.Key_Tab)
    focused = QApplication.focusWidget()
    assert focused.text() == "Start"
    QTest.qWait(250)
    assert card.actions.isVisible()
    QTest.keyClick(focused, Qt.Key.Key_Space)
    QTest.qWait(50)
    assert tasks.get(1).status == Status.IN_PROGRESS


def test_completed_cards_can_be_reopened(window, tasks):
    window.move_task(1, Status.COMPLETED)
    card = card_for(window, 1)
    QTest.qWait(400)
    enter(card)
    QTest.qWait(100)
    (action,) = card.actions.findChildren(QPushButton)
    assert action.text() == "Reopen"
    action.click()
    QTest.qWait(50)
    assert tasks.get(1).status == Status.TO_DO


def test_a_gap_opens_where_the_dragged_card_will_be(window):
    column = window.board.columns[Status.IN_PROGRESS]  # one high and one medium task
    high, medium = card_for(window, 1), card_for(window, 10)
    assert (high.task.priority, medium.task.priority) == (Priority.HIGH, Priority.MEDIUM)
    for card, index in ((high, 0), (medium, 2)):
        column._open_gap(card)
        QTest.qWait(300)
        assert column._card_layout.indexOf(column._gap) == index
        assert column._gap.height() == card.surface().height()
    column._close_gap()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert column.findChildren(_Gap) == []


def test_ticking_a_task_on_the_dashboard_completes_it_once(window, tasks):
    window.page_buttons.button(0).click()
    row = window.dashboard._up_next.findChildren(QPushButton, "tick")[0].parentWidget()
    task_id = row.task.id
    QTest.mouseDClick(row.complete_button, Qt.MouseButton.LeftButton)
    row.complete_button.click()
    row.complete_button.click()
    QTest.qWait(100)
    assert tasks.get(task_id).status == Status.COMPLETED
    assert len(tasks.list_completions(task_id)) == 1
    assert figures(window)[2] == 1
    QTest.qWait(SETTLED_MS)
    assert window.findChildren(Overlay) == []


def test_the_marker_follows_the_current_page(window):
    marker = window.sidebar._marker
    for index in (5, 0, 4):
        window.page_buttons.button(index).click()
        QTest.qWait(400)
        assert marker.geometry() == window.page_buttons.button(index).geometry()
    window.resize(900, 700)
    QTest.qWait(50)
    assert marker.geometry() == window.page_buttons.button(4).geometry()


def test_clicks_reach_the_new_page_while_it_appears(window):
    window.page_buttons.button(0).click()
    window.page_buttons.button(1).click()
    assert window.pages.findChildren(Overlay)
    card = card_for(window, 1)
    assert window.childAt(card.mapTo(window, QPoint(30, 40))) in (card, *card.findChildren(QLabel))


def test_a_priority_is_never_cut_off(window):
    for priority in Priority:
        window._tasks.add(f"{priority} task", "Coaching", priority)
    window.resize(840, 700)
    window.refresh()
    QTest.qWait(50)
    for column in window.board.columns.values():
        for card in column.cards:
            label = card._priority
            room = label.width() - 8 - (8 + label._BARS)
            assert label.fontMetrics().horizontalAdvance(label.text()) <= room


def test_a_meter_without_animations_is_full_at_once(still, app):
    assert Meter(50, "#FED140").shown() == 50
    assert Glide(CountingLabel("figure"), 100).value == 0
