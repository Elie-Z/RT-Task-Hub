from contextlib import closing
from datetime import date

import pytest

from taskhub.core.models import Repeat, Status
from taskhub.core.recurrence import next_occurrence
from taskhub.database.connection import open_database
from taskhub.database.task_repository import TaskRepository

FRIDAY = date(2027, 1, 8)


@pytest.fixture
def tasks(db_path):
    with closing(open_database(db_path)) as connection:
        yield TaskRepository(connection)


@pytest.mark.parametrize(
    ("repeat", "start", "after", "expected"),
    [
        (Repeat.DAILY, FRIDAY, FRIDAY, date(2027, 1, 9)),
        (Repeat.WEEKDAYS, FRIDAY, FRIDAY, date(2027, 1, 11)),
        (Repeat.WEEKLY, FRIDAY, FRIDAY, date(2027, 1, 15)),
        (Repeat.WEEKLY, FRIDAY, date(2027, 1, 14), date(2027, 1, 15)),
        (Repeat.WEEKLY, FRIDAY, date(2027, 1, 27), date(2027, 1, 29)),
        (Repeat.WEEKLY, FRIDAY, date(2027, 1, 1), FRIDAY),
        (Repeat.MONTHLY, date(2027, 1, 31), date(2027, 1, 31), date(2027, 2, 28)),
        (Repeat.MONTHLY, date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)),
        (Repeat.MONTHLY, date(2027, 12, 15), date(2027, 12, 15), date(2028, 1, 15)),
        (Repeat.MONTHLY, date(2028, 1, 31), date(2028, 1, 31), date(2028, 2, 29)),
    ],
)
def test_next_occurrence(repeat, start, after, expected):
    assert next_occurrence(repeat, start, after) == expected


def test_completed_task_returns_on_its_next_date_and_not_before(tasks):
    task = tasks.add("Weekly report", "Coaching", due_date=FRIDAY, repeat=Repeat.WEEKLY)
    tasks.set_status(task.id, Status.COMPLETED, today=FRIDAY)
    assert tasks.get(task.id).next_repeat == date(2027, 1, 15)

    assert tasks.reopen_repeating_tasks(date(2027, 1, 14)) == 0
    assert tasks.get(task.id).status == Status.COMPLETED

    assert tasks.reopen_repeating_tasks(date(2027, 1, 15)) == 1
    reopened = tasks.get(task.id)
    assert (reopened.status, reopened.due_date) == (Status.TO_DO, date(2027, 1, 15))
    assert reopened.next_repeat is None
    assert tasks.reopen_repeating_tasks(date(2027, 1, 15)) == 0


def test_task_without_due_date_returns_without_one(tasks):
    task = tasks.add("Check queue", "Coaching", repeat=Repeat.DAILY)
    tasks.set_status(task.id, Status.COMPLETED, today=FRIDAY)
    tasks.reopen_repeating_tasks(date(2027, 1, 9))

    reopened = tasks.get(task.id)
    assert (reopened.status, reopened.due_date) == (Status.TO_DO, None)


def test_finishing_early_skips_the_date_already_done(tasks):
    task = tasks.add("Weekly report", "Coaching", due_date=FRIDAY, repeat=Repeat.WEEKLY)
    tasks.set_status(task.id, Status.COMPLETED, today=date(2027, 1, 6))
    assert tasks.get(task.id).next_repeat == date(2027, 1, 15)


def test_finishing_late_goes_to_the_next_future_date(tasks):
    task = tasks.add("Weekly report", "Coaching", due_date=FRIDAY, repeat=Repeat.WEEKLY)
    tasks.set_status(task.id, Status.COMPLETED, today=date(2027, 1, 20))
    assert tasks.get(task.id).next_repeat == date(2027, 1, 22)


def test_daily_task_is_not_overdue_after_app_was_closed_for_days(tasks):
    task = tasks.add("Check queue", "Coaching", due_date=FRIDAY, repeat=Repeat.DAILY)
    tasks.set_status(task.id, Status.COMPLETED, today=FRIDAY)
    tasks.reopen_repeating_tasks(date(2027, 1, 18))

    assert tasks.get(task.id).due_date == date(2027, 1, 18)


def test_month_end_task_returns_to_the_31st_after_february(tasks):
    task = tasks.add("Close month", "Coaching", due_date=date(2027, 1, 31), repeat=Repeat.MONTHLY)
    for due in (date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)):
        assert tasks.reopen_repeating_tasks(due) == (due.month > 1)
        assert tasks.get(task.id).due_date == due
        tasks.set_status(task.id, Status.COMPLETED, today=due)


def test_reopening_by_hand_or_stopping_repeat_cancels_the_return(tasks):
    task = tasks.add("Check queue", "Coaching", repeat=Repeat.DAILY)
    tasks.set_status(task.id, Status.COMPLETED, today=FRIDAY)
    tasks.set_status(task.id, Status.IN_PROGRESS, today=FRIDAY)
    assert tasks.get(task.id).next_repeat is None

    tasks.set_status(task.id, Status.COMPLETED, today=FRIDAY)
    tasks.update(
        task.id,
        title=task.title,
        category=task.category,
        priority=task.priority,
        status=Status.COMPLETED,
        due_date=None,
        notes=None,
        repeat=Repeat.NEVER,
        today=FRIDAY,
    )
    assert tasks.reopen_repeating_tasks(date(2028, 1, 1)) == 0
    assert tasks.get(task.id).status == Status.COMPLETED


def test_ordinary_completed_task_stays_completed(tasks):
    tasks.set_status(1, Status.COMPLETED, today=FRIDAY)
    assert tasks.reopen_repeating_tasks(date(2030, 1, 1)) == 0
    assert tasks.get(1).status == Status.COMPLETED
