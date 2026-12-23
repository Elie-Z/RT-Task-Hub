from contextlib import closing

import pytest

from taskhub.core.models import Priority
from taskhub.core.task_filter import TaskFilter
from taskhub.database.connection import open_database
from taskhub.database.task_repository import TaskRepository


@pytest.fixture
def tasks(db_path):
    with closing(open_database(db_path)) as connection:
        repository = TaskRepository(connection)
        repository.add("Call André", "Escalations", Priority.LOW, notes="About the 50% SLA miss")
        return repository.list_tasks()


@pytest.mark.parametrize(
    ("task_filter", "expected"),
    [
        (TaskFilter(text="hubspot"), ["HubSpot Tickets"]),
        (TaskFilter(text="  LOGS   coaching "), ["Complete coaching logs and action plans"]),
        (TaskFilter(text="sla"), ["Call André"]),
        (TaskFilter(text="50%"), ["Call André"]),
        (TaskFilter(text="ANDRÉ"), ["Call André"]),
        (TaskFilter(text="nothing like this"), []),
        (
            TaskFilter(category="Coaching", priority=Priority.MEDIUM),
            ["Performance Check-In & Coaching", "Prepare coaching discussion notes"],
        ),
        (
            TaskFilter("notes", "Coaching", Priority.MEDIUM),
            ["Prepare coaching discussion notes"],
        ),
    ],
)
def test_filter(tasks, task_filter, expected):
    assert task_filter.is_active
    assert [task.title for task in tasks if task_filter.matches(task)] == expected


@pytest.mark.parametrize("task_filter", [TaskFilter(), TaskFilter(text="   ")])
def test_empty_filter_matches_everything(tasks, task_filter):
    assert not task_filter.is_active
    assert all(task_filter.matches(task) for task in tasks)
