import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime

import pytest

from taskhub.core.models import Priority, Status
from taskhub.database import migrations
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.connection import open_database
from taskhub.database.migrations import MIGRATIONS, DatabaseVersionError, schema_version
from taskhub.database.names import InvalidNameError
from taskhub.database.task_repository import TaskRepository

# Written out from the project brief, independently of starter_catalog.py, so
# that an accidental change to the catalog is caught.
EXPECTED_CATEGORIES = [
    "PTO & Timekeeping",
    "Coaching",
    "RT Monitoring",
    "Escalations",
    "Engagement",
    "Administration",
    "HubSpot Ticket Management",
]
EXPECTED_TASKS = [
    ("Review pending PTO requests", "PTO & Timekeeping", "High", "To Do"),
    ("Plot approved PTO", "PTO & Timekeeping", "High", "In Progress"),
    ("Validate time corrections", "PTO & Timekeeping", "High", "To Do"),
    ("Performance Check-In & Coaching", "Coaching", "Medium", "To Do"),
    ("Prepare coaching discussion notes", "Coaching", "Medium", "In Progress"),
    ("Complete coaching logs and action plans", "Coaching", "High", "To Do"),
    ("Address client escalations", "Escalations", "High", "To Do"),
    ("Coordinate RT engagement initiatives", "Engagement", "Medium", "To Do"),
    ("Ad Hoc Tasks", "Administration", "Medium", "To Do"),
    ("HubSpot Tickets", "HubSpot Ticket Management", "High", "To Do"),
]


def stored_tasks(path):
    with closing(open_database(path)) as connection:
        return TaskRepository(connection).list_tasks()


def test_new_database_has_the_starter_catalog(db_path):
    with closing(open_database(db_path)) as connection:
        tasks = TaskRepository(connection).list_tasks()

        assert CategoryRepository(connection).list_names() == EXPECTED_CATEGORIES
        assert [(t.title, t.category, t.priority, t.status) for t in tasks] == EXPECTED_TASKS
        assert all(t.due_date is None and t.notes is None for t in tasks)


def test_reopening_changes_nothing(db_path):
    first = stored_tasks(db_path)
    for _ in range(3):
        assert stored_tasks(db_path) == first


def test_reopening_keeps_user_changes(db_path):
    with closing(open_database(db_path)) as connection:
        connection.execute(
            "UPDATE tasks SET title = 'Renamed', status = 'Completed', notes = 'Mine' WHERE id = 1"
        )
        connection.execute("DELETE FROM tasks WHERE id = 2")
        added = TaskRepository(connection).add("My own task", "Coaching")

    tasks = {task.id: task for task in stored_tasks(db_path)}
    assert (tasks[1].title, tasks[1].status, tasks[1].notes) == ("Renamed", "Completed", "Mine")
    assert 2 not in tasks
    assert tasks[added.id] == added
    assert len(tasks) == 10


def test_deleting_every_task_does_not_bring_starters_back(db_path):
    with closing(open_database(db_path)) as connection:
        connection.execute("DELETE FROM tasks")

    assert stored_tasks(db_path) == []


def test_simultaneous_first_launches_seed_once(db_path):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(stored_tasks, [db_path] * 8))

    assert all(len(tasks) == 10 for tasks in results)


def test_interrupted_seeding_rolls_back_and_recovers(db_path, monkeypatch):
    def seed_then_crash(connection):
        MIGRATIONS[1](connection)
        raise RuntimeError("simulated crash")

    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", (MIGRATIONS[0], seed_then_crash))
        with pytest.raises(RuntimeError):
            open_database(db_path)

    with closing(sqlite3.connect(db_path)) as connection:
        assert schema_version(connection) == 1
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0

    assert len(stored_tasks(db_path)) == 10


def test_database_from_newer_version_is_refused_untouched(db_path):
    with closing(open_database(db_path)) as connection:
        connection.execute("PRAGMA user_version = 999")
    before = db_path.read_bytes()

    with pytest.raises(DatabaseVersionError):
        open_database(db_path)
    assert db_path.read_bytes() == before


def test_unreadable_file_is_refused_untouched(db_path):
    db_path.parent.mkdir()
    content = b"this is not a database " * 100
    db_path.write_bytes(content)

    with pytest.raises(sqlite3.DatabaseError):
        open_database(db_path)
    assert db_path.read_bytes() == content


@pytest.mark.parametrize(
    "invalid",
    [
        {"title": "   "},
        {"category": "No such category"},
        {"priority": "Urgent"},
        {"status": "Paused"},
        {"repeat": "Hourly"},
    ],
)
def test_invalid_tasks_are_rejected(db_path, invalid):
    with closing(open_database(db_path)) as connection:
        repository = TaskRepository(connection)
        values = {"title": "Valid", "category": "Coaching"} | invalid
        with pytest.raises(sqlite3.IntegrityError):
            repository.add(**values)
        assert len(repository.list_tasks()) == 10


def test_category_in_use_cannot_be_deleted(db_path):
    with closing(open_database(db_path)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM categories WHERE name = 'Coaching'")


def test_all_fields_survive_a_restart(db_path):
    before = datetime.now(UTC)
    with closing(open_database(db_path)) as connection:
        added = TaskRepository(connection).add(
            "Prüfung – 1:1 coaching",
            "Coaching",
            Priority.LOW,
            Status.IN_PROGRESS,
            due_date=date(2027, 1, 15),
            notes="Line one\nLine two",
        )

    with closing(open_database(db_path)) as connection:
        repository = TaskRepository(connection)
        task = repository.get(added.id)
        assert repository.get(9999) is None

    assert task == added
    assert task.title == "Prüfung – 1:1 coaching"
    assert (task.category, task.priority, task.status) == ("Coaching", "Low", "In Progress")
    assert task.due_date == date(2027, 1, 15)
    assert task.notes == "Line one\nLine two"
    assert before <= task.created_at == task.updated_at <= datetime.now(UTC)


def test_upgrading_the_first_release_keeps_data_and_saves_a_backup(db_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:2])
        with closing(open_database(db_path)) as connection:
            connection.execute("UPDATE tasks SET title = 'Renamed', notes = 'Mine' WHERE id = 1")
            connection.execute("DELETE FROM tasks WHERE id = 2")

    tasks = stored_tasks(db_path)
    assert len(tasks) == 9
    assert (tasks[0].title, tasks[0].notes, tasks[0].repeat) == ("Renamed", "Mine", "Never")

    stored_tasks(db_path)  # opening again must not create another backup
    (backup_path,) = db_path.parent.glob("taskhub-backup-v2-*.db")
    with closing(sqlite3.connect(backup_path)) as backup:
        assert schema_version(backup) == 2
        assert backup.execute("SELECT count(*) FROM tasks").fetchone()[0] == 10


@pytest.mark.parametrize(("title", "kept"), [(None, False), ("My weekly check", True)])
def test_upgrade_removes_the_attendance_task_unless_it_was_renamed(
    db_path, monkeypatch, title, kept
):
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", MIGRATIONS[:12])
        with closing(open_database(db_path)) as connection:
            tasks = TaskRepository(connection)
            tasks.set_status(5, Status.COMPLETED)
            if title:
                connection.execute("UPDATE tasks SET title = ? WHERE id = 5", (title,))
            others = {task.id for task in tasks.list_tasks()} - {5}

    with closing(open_database(db_path)) as connection:
        tasks = TaskRepository(connection)
        assert {task.id for task in tasks.list_tasks()} == others | ({5} if kept else set())
        assert len(tasks.list_completions(5)) == kept
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    (backup_path,) = db_path.parent.glob("taskhub-backup-v12-*.db")
    with closing(sqlite3.connect(backup_path)) as backup:
        assert backup.execute("SELECT count(*) FROM tasks WHERE id = 5").fetchone()[0] == 1


def test_new_database_makes_no_backup(db_path):
    stored_tasks(db_path)
    assert [file.name for file in db_path.parent.iterdir()] == ["taskhub.db"]


def test_adding_and_renaming_categories(db_path):
    with closing(open_database(db_path)) as connection:
        categories = CategoryRepository(connection)
        categories.add("  Training ")
        categories.rename("Coaching", "coaching")
        for name in ("", "   ", "TRAINING"):
            with pytest.raises(InvalidNameError):
                categories.add(name)
        with pytest.raises(InvalidNameError):
            categories.rename("Training", "Escalations")

        expected = [n.replace("Coaching", "coaching") for n in EXPECTED_CATEGORIES] + ["Training"]
        assert categories.list_names() == expected
        assert TaskRepository(connection).get(4).category == "coaching"
