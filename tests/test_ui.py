from contextlib import closing
from datetime import date, timedelta

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QDrag, QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QToolButton

from taskhub.core.models import Priority, Repeat, Status
from taskhub.database.calendar_repository import CalendarRepository
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.connection import open_database
from taskhub.database.escalation_repository import EscalationRepository
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.ui import main_window as main_window_module
from taskhub.ui.formatting import format_date
from taskhub.ui.main_window import MainWindow
from taskhub.ui.task_dialog import TaskDialog
from taskhub.ui.theme import STYLESHEET


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    return app


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def tasks(connection):
    return TaskRepository(connection)


def create_window(connection):
    return MainWindow(
        TaskRepository(connection),
        CategoryRepository(connection),
        CalendarRepository(connection),
        TeamRepository(connection),
        EscalationRepository(connection),
    )


@pytest.fixture
def window(app, tasks, connection):
    window = create_window(connection)
    window.show()
    window.page_buttons.button(1).click()
    QTest.qWait(20)
    yield window
    window.close()
    window.deleteLater()
    QTest.qWait(0)


def titles(window, status):
    return [card.task.title for card in window.board.columns[status].cards]


def card_for(window, task_id):
    for column in window.board.columns.values():
        for card in column.cards:
            if card.task.id == task_id:
                return card
    raise AssertionError(f"No card for task {task_id}")


def figures(window):
    page = window.dashboard
    return tuple(
        int(label.text()) for label in (page.total, page.in_progress, page.completed, page.overdue)
    )


def during_dialog(action):
    """Run `action(dialog)` once the next modal dialog is open."""

    def act():
        dialog = QApplication.activeModalWidget()
        try:
            action(dialog)
        finally:
            if dialog.isVisible():
                dialog.close()

    QTimer.singleShot(50, act)


def test_starter_tasks_appear_in_the_right_columns(window):
    assert figures(window) == (11, 2, 0, 0)
    assert len(titles(window, Status.TO_DO)) == 9
    assert titles(window, Status.IN_PROGRESS) == [
        "Plot approved PTO",
        "Prepare coaching discussion notes",
    ]
    assert titles(window, Status.COMPLETED) == []


def test_dragging_a_card_to_another_column_moves_the_task(window, tasks, monkeypatch):
    target = window.board.columns[Status.COMPLETED]

    # Dragging needs a real desktop, so only that part is replaced: the card
    # starts the drag itself and the column receives genuine drop events.
    def drop_on_target(drag, action):
        details = (drag.mimeData(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target, QDragEnterEvent(QPoint(60, 200), action, *details))
        assert target.property("dropTarget") is True
        QApplication.sendEvent(target, QDropEvent(QPointF(60, 200), action, *details))
        assert target.property("dropTarget") is False
        return action

    monkeypatch.setattr(QDrag, "exec", drop_on_target)
    card = card_for(window, 1)
    QTest.mousePress(card, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    QTest.mouseMove(card, QPoint(60, 60))
    QTest.qWait(50)

    assert tasks.get(1).status == Status.COMPLETED
    assert titles(window, Status.COMPLETED) == ["Review pending PTO requests"]
    assert figures(window) == (11, 2, 1, 0)
    assert window.dashboard.progress_bar.value() == 9


def test_card_menu_moves_the_task(window, tasks):
    menu = card_for(window, 1).create_menu()
    next(a for a in menu.actions() if a.text() == "Move to In Progress").trigger()
    QTest.qWait(20)

    assert tasks.get(1).status == Status.IN_PROGRESS
    assert "Review pending PTO requests" in titles(window, Status.IN_PROGRESS)


def test_creating_a_repeating_task(window, tasks):
    due = date.today() + timedelta(days=3)

    def fill_in(dialog):
        assert not dialog.save_button.isEnabled()
        dialog.title.setText("  Send weekly summary  ")
        dialog.category.setCurrentText("Engagement")
        dialog.priority.setCurrentText("Low")
        dialog.has_due_date.setChecked(True)
        dialog.due_date.setDate(due)
        dialog.repeat.setCurrentText("Every week")
        dialog.notes.setPlainText("Include PTO")
        dialog.save_button.click()

    during_dialog(fill_in)
    window.create_task()

    task = tasks.list_tasks()[-1]
    assert (task.title, task.category, task.priority) == (
        "Send weekly summary",
        "Engagement",
        Priority.LOW,
    )
    assert (task.due_date, task.repeat, task.notes) == (due, Repeat.WEEKLY, "Include PTO")
    assert figures(window)[0] == 12


def test_clicking_a_card_opens_it_and_saving_updates_it(window, tasks):
    def rename(dialog):
        assert dialog.title.text() == "Review pending PTO requests"
        dialog.title.setText("Review PTO")
        dialog.save_button.click()

    during_dialog(rename)
    QTest.mouseClick(card_for(window, 1), Qt.MouseButton.LeftButton)
    QTest.qWait(200)

    assert tasks.get(1).title == "Review PTO"
    assert "Review PTO" in titles(window, Status.TO_DO)


def test_cancelling_changes_nothing(window, tasks):
    before = tasks.list_tasks()

    def cancel(dialog):
        dialog.title.setText("Changed")
        dialog.reject()

    during_dialog(cancel)
    window.edit_task(1)
    assert tasks.list_tasks() == before


@pytest.mark.parametrize(
    ("answer", "remaining"),
    [(QMessageBox.StandardButton.Yes, 10), (QMessageBox.StandardButton.Cancel, 11)],
)
def test_deleting_needs_confirmation(window, tasks, monkeypatch, answer, remaining):
    monkeypatch.setattr(QMessageBox, "question", lambda *args: answer)
    during_dialog(lambda dialog: dialog._confirm_delete())
    window.edit_task(1)

    assert len(tasks.list_tasks()) == remaining
    assert figures(window)[0] == remaining


def test_opening_and_saving_a_task_keeps_every_field(window, tasks):
    task = tasks.add(
        "Everything set",
        "Escalations",
        Priority.LOW,
        Status.IN_PROGRESS,
        due_date=date(2027, 1, 31),
        notes="Line one\nLine two",
        repeat=Repeat.MONTHLY,
    )
    values = TaskDialog(window, ["Coaching", "Escalations"], task).values()
    assert values == {name: getattr(task, name) for name in values}


def test_task_form_shows_completion_history(window, tasks):
    yesterday = date.today() - timedelta(days=1)
    task = tasks.add("Log", "Coaching", due_date=yesterday, repeat=Repeat.DAILY)
    window.move_task(task.id, Status.COMPLETED)

    entries = []
    during_dialog(lambda d: entries.extend(d.history.item(i).text() for i in range(d.history.count())))
    window.edit_task(task.id)
    assert len(entries) == 1
    assert entries[0].endswith(f"(due {format_date(yesterday, date.today())}, late)")


def test_renaming_a_category_updates_its_tasks(window, tasks, monkeypatch):
    answers = iter([("coaching", True), ("  ", True), ("1:1 Coaching", True)])
    warnings = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: next(answers))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))

    def rename(dialog):
        dialog.list.setCurrentRow(0)
        dialog.rename_selected()

    during_dialog(rename)
    window.manage_categories()

    # A name already in use and a blank name are refused before the valid one.
    assert len(warnings) == 2
    assert tasks.get(1).category == "1:1 Coaching"
    assert card_for(window, 1).task.category == "1:1 Coaching"


def test_overdue_tasks_are_counted_until_completed(window, tasks):
    task = tasks.add("Late", "Coaching", due_date=date.today() - timedelta(days=1))
    tasks.add("Due today", "Coaching", due_date=date.today())
    window.refresh()
    assert figures(window)[3] == 1

    window.move_task(task.id, Status.COMPLETED)
    assert figures(window)[3] == 0


def test_repeating_task_returns_when_the_day_changes_while_open(window, tasks, monkeypatch):
    task = tasks.add("Daily check", "Coaching", repeat=Repeat.DAILY)
    window.move_task(task.id, Status.COMPLETED)
    window._check_for_new_day()
    assert "Daily check" in titles(window, Status.COMPLETED)

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return date.today() + timedelta(days=1)

    monkeypatch.setattr(main_window_module, "date", Tomorrow)
    window._check_for_new_day()
    assert "Daily check" in titles(window, Status.TO_DO)


def test_board_orders_by_priority_then_due_date(window, tasks):
    for task in tasks.list_tasks():
        tasks.delete(task.id)
    tasks.add("Low", "Coaching", Priority.LOW, due_date=date(2027, 1, 1))
    tasks.add("High, no date", "Coaching", Priority.HIGH)
    tasks.add("High, later", "Coaching", Priority.HIGH, due_date=date(2027, 2, 1))
    tasks.add("High, sooner", "Coaching", Priority.HIGH, due_date=date(2027, 1, 1))
    window.refresh()

    assert titles(window, Status.TO_DO) == ["High, sooner", "High, later", "High, no date", "Low"]


def test_empty_database_shows_zero_progress(window, tasks):
    for task in tasks.list_tasks():
        tasks.delete(task.id)
    window.refresh()
    assert figures(window) == (0, 0, 0, 0)
    assert window.dashboard.progress_bar.value() == 0


def test_searching_and_filtering_the_board(window):
    filters = window.board.filters
    to_do = window.board.columns[Status.TO_DO]
    assert not filters.clear_button.isEnabled()

    QTest.keyClicks(filters.search, "coaching")
    assert titles(window, Status.TO_DO) == [
        "Complete coaching logs and action plans",
        "Performance Check-In & Coaching",
    ]
    assert to_do.count.text() == "2 of 9"

    filters.priority.setCurrentText("High priority")
    assert titles(window, Status.TO_DO) == ["Complete coaching logs and action plans"]
    assert titles(window, Status.IN_PROGRESS) == []
    assert figures(window) == (11, 2, 0, 0)  # the dashboard is not filtered

    filters.clear_button.click()
    assert to_do.count.text() == "9"
    assert filters.search.text() == ""
    QTest.qWait(400)  # the search box fades out its own clear icon
    assert not any(b.isVisible() and b.property("opacity") for b in filters.search.findChildren(QToolButton))
    assert not filters.clear_button.isEnabled()


def test_filter_stays_on_when_a_task_moves(window, tasks):
    window.board.filters.category.setCurrentText("Coaching")
    window.move_task(4, Status.COMPLETED)

    assert window.board.filters.category.currentText() == "Coaching"
    assert titles(window, Status.COMPLETED) == ["Performance Check-In & Coaching"]
    assert titles(window, Status.TO_DO) == ["Complete coaching logs and action plans"]


def test_renaming_the_filtered_category_shows_all_tasks(window, connection):
    window.board.filters.category.setCurrentText("Coaching")
    CategoryRepository(connection).rename("Coaching", "Training")
    window.refresh()

    assert window.board.filters.category.currentText() == "All categories"
    assert window.board.filters.category.findText("Training") > 0
    assert len(titles(window, Status.TO_DO)) == 9
    assert not window.board.filters.clear_button.isEnabled()


def test_find_shortcut_opens_the_search_box(window):
    window.page_buttons.button(0).click()
    window.activateWindow()
    QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)

    assert window.pages.currentWidget() is window.board
    assert window.focusWidget() is window.board.filters.search
