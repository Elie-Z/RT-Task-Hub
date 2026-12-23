import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime

import pytest

from taskhub.core.models import Repeat, Status
from taskhub.database import migrations
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS
from taskhub.database.task_repository import TaskRepository

DAY_1, DAY_2, DAY_3 = (date(2027, 1, day) for day in (4, 5, 6))


@pytest.fixture
def connection(db_path):
    with closing(open_database(db_path)) as connection:
        yield connection


@pytest.fixture
def tasks(connection):
    return TaskRepository(connection)


def test_repeating_task_keeps_every_completion(tasks):
    task = tasks.add("Coaching logs", "Coaching", due_date=DAY_1, repeat=Repeat.DAILY)
    before = datetime.now(UTC)
    for day in (DAY_1, DAY_2, DAY_3):
        tasks.reopen_repeating_tasks(day)
        tasks.set_status(task.id, Status.COMPLETED, today=day)

    history = tasks.list_completions(task.id)
    assert [entry.due_date for entry in history] == [DAY_3, DAY_2, DAY_1]
    assert all(before <= entry.completed_at <= datetime.now(UTC) for entry in history)
    assert tasks.list_completions(1) == []


def test_undoing_a_completion_removes_only_that_entry(tasks):
    task = tasks.add("Coaching logs", "Coaching", due_date=DAY_1, repeat=Repeat.DAILY)
    tasks.set_status(task.id, Status.COMPLETED, today=DAY_1)
    tasks.reopen_repeating_tasks(DAY_2)
    tasks.set_status(task.id, Status.IN_PROGRESS, today=DAY_2)
    assert len(tasks.list_completions(task.id)) == 1

    tasks.set_status(task.id, Status.COMPLETED, today=DAY_2)
    tasks.set_status(task.id, Status.TO_DO, today=DAY_2)
    assert [entry.due_date for entry in tasks.list_completions(task.id)] == [DAY_1]


def test_editing_a_completed_task_adds_no_entry(tasks):
    task = tasks.add("Done already", "Coaching", status=Status.COMPLETED)
    tasks.update(
        task.id,
        title="Renamed",
        category=task.category,
        priority=task.priority,
        status=Status.COMPLETED,
        due_date=None,
        notes="More detail",
        repeat=Repeat.NEVER,
    )
    assert len(tasks.list_completions(task.id)) == 1


def test_deleting_a_task_deletes_its_history(tasks, connection):
    tasks.set_status(1, Status.COMPLETED)
    tasks.set_status(3, Status.COMPLETED)
    tasks.delete(1)

    assert tasks.list_completions(1) == []
    assert len(tasks.list_completions(3)) == 1
    assert connection.execute("SELECT count(*) FROM completions").fetchone()[0] == 1


def test_status_is_not_changed_if_history_cannot_be_saved(tasks, connection):
    connection.execute("DROP TABLE completions")
    with pytest.raises(sqlite3.OperationalError):
        tasks.set_status(1, Status.COMPLETED)
    assert tasks.get(1).status == Status.TO_DO


def test_upgrading_the_previous_version_keeps_tasks(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:3])
        with closing(open_database(db_path)) as connection:
            connection.execute(
                "UPDATE tasks SET status = 'Completed', repeat = 'Daily', "
                "next_repeat = '2027-01-05' WHERE id = 1"
            )

    with closing(open_database(db_path)) as connection:
        tasks = TaskRepository(connection)
        assert len(tasks.list_tasks()) == 11
        assert (tasks.get(1).status, tasks.get(1).repeat) == ("Completed", "Daily")
        assert tasks.list_completions(1) == []

        tasks.reopen_repeating_tasks(DAY_2)
        tasks.set_status(1, Status.COMPLETED, today=DAY_2)
        assert len(tasks.list_completions(1)) == 1
    assert len(list(db_path.parent.glob("taskhub-backup-v3-*.db"))) == 1
