"""Versioned database schema.

SQLite's built-in `user_version` records how many migrations a database has
had. Each migration runs once, in its own transaction, so a failure or crash
rolls that step back completely.

To change the schema, append a function to MIGRATIONS. Never edit, reorder or
remove one that has been released: existing databases have already run it.
"""

import sqlite3
from datetime import UTC, datetime

from taskhub.core.links import LINK_CATEGORIES
from taskhub.core.starter_catalog import STARTER_CATEGORIES, STARTER_TASKS
from taskhub.database.transaction import transaction


class DatabaseVersionError(Exception):
    """The database was created by a newer version of the application."""


def _create_initial_schema(connection: sqlite3.Connection) -> None:
    # Deliberately not "IF NOT EXISTS": if unexpected tables are already
    # there, stopping is safer than building on top of them.
    connection.execute(
        """
        CREATE TABLE categories (
            id         INTEGER PRIMARY KEY,
            name       TEXT    NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL
        )
        """
    )
    # AUTOINCREMENT guarantees the ID of a deleted task is never reused.
    connection.execute(
        """
        CREATE TABLE tasks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT    NOT NULL CHECK (trim(title) <> ''),
            category_id INTEGER NOT NULL REFERENCES categories (id),
            priority    TEXT    NOT NULL CHECK (priority IN ('High', 'Medium', 'Low')),
            status      TEXT    NOT NULL CHECK (status IN ('To Do', 'In Progress', 'Completed')),
            due_date    TEXT,
            notes       TEXT,
            created_at  TEXT    NOT NULL,
            updated_at  TEXT    NOT NULL
        )
        """
    )


def _insert_starter_data(connection: sqlite3.Connection) -> None:
    # Being a migration is what makes this safe to restart: it never runs
    # again, even if the user later renames or deletes every starter task.
    connection.executemany(
        "INSERT INTO categories (name, sort_order) VALUES (?, ?)",
        [(name, position) for position, name in enumerate(STARTER_CATEGORIES, start=1)],
    )
    now = datetime.now(UTC).isoformat()
    connection.executemany(
        """
        INSERT INTO tasks (title, category_id, priority, status, created_at, updated_at)
        VALUES (?, (SELECT id FROM categories WHERE name = ?), ?, ?, ?, ?)
        """,
        [(*task, now, now) for task in STARTER_TASKS],
    )


def _add_repeating_tasks(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        ALTER TABLE tasks ADD COLUMN repeat TEXT NOT NULL DEFAULT 'Never'
            CHECK (repeat IN ('Never', 'Daily', 'Weekdays', 'Weekly', 'Monthly'))
        """
    )
    connection.execute("ALTER TABLE tasks ADD COLUMN repeat_start TEXT")
    connection.execute("ALTER TABLE tasks ADD COLUMN next_repeat TEXT")


def _add_completion_history(connection: sqlite3.Connection) -> None:
    # Tasks that are already completed get no entry, because the time they were
    # completed was never stored.
    connection.execute(
        """
        CREATE TABLE completions (
            id           INTEGER PRIMARY KEY,
            task_id      INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
            completed_at TEXT    NOT NULL,
            due_date     TEXT
        )
        """
    )
    connection.execute("CREATE INDEX completions_by_task ON completions (task_id)")


def _add_calendar(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE events (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            title            TEXT    NOT NULL CHECK (trim(title) <> ''),
            starts_at        TEXT    NOT NULL,
            ends_at          TEXT    NOT NULL CHECK (ends_at >= starts_at),
            all_day          INTEGER NOT NULL,
            notes            TEXT,
            reminder_minutes INTEGER
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE calendars (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            name             TEXT    NOT NULL CHECK (trim(name) <> ''),
            url              TEXT    NOT NULL,
            reminder_minutes INTEGER,
            last_synced_at   TEXT,
            last_error       TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE external_events (
            id          INTEGER PRIMARY KEY,
            calendar_id INTEGER NOT NULL REFERENCES calendars (id) ON DELETE CASCADE,
            uid         TEXT    NOT NULL,
            title       TEXT    NOT NULL,
            starts_at   TEXT    NOT NULL,
            ends_at     TEXT    NOT NULL,
            all_day     INTEGER NOT NULL,
            location    TEXT
        )
        """
    )
    connection.execute(
        "CREATE INDEX external_events_by_calendar ON external_events (calendar_id)"
    )
    connection.execute(
        "CREATE TABLE shown_reminders (reminder TEXT PRIMARY KEY, shown_at TEXT NOT NULL)"
    )


def _add_team(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE team_members (
            id     INTEGER PRIMARY KEY AUTOINCREMENT,
            name   TEXT    NOT NULL CHECK (trim(name) <> ''),
            active INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE pto_requests (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL REFERENCES team_members (id),
            first_day TEXT    NOT NULL,
            last_day  TEXT    NOT NULL CHECK (last_day >= first_day),
            type      TEXT    NOT NULL CHECK (type IN ('Vacation', 'Sick', 'Personal', 'Other')),
            decision  TEXT    NOT NULL CHECK (decision IN ('Pending', 'Approved', 'Declined')),
            plotted   INTEGER NOT NULL,
            notes     TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE time_corrections (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id       INTEGER NOT NULL REFERENCES team_members (id),
            day             TEXT    NOT NULL,
            recorded_start  TEXT,
            recorded_end    TEXT,
            requested_start TEXT    NOT NULL,
            requested_end   TEXT    NOT NULL,
            result          TEXT    NOT NULL
                            CHECK (result IN ('To validate', 'Validated', 'Rejected')),
            reason          TEXT
        )
        """
    )
    # Links three starter tasks to the work they stand for, so their cards can
    # show how much is open. The starter tasks always have these IDs, and the
    # link survives renaming a task.
    connection.execute("ALTER TABLE tasks ADD COLUMN tracks TEXT")
    connection.executemany(
        "UPDATE tasks SET tracks = ? WHERE id = ?",
        [("pto_review", 1), ("pto_plotting", 2), ("time_corrections", 3)],
    )


def _add_escalations(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE escalations (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            client      TEXT NOT NULL CHECK (trim(client) <> ''),
            issue       TEXT NOT NULL CHECK (trim(issue) <> ''),
            opened_on   TEXT NOT NULL,
            next_step   TEXT,
            due_date    TEXT,
            status      TEXT NOT NULL CHECK (status IN ('Open', 'Waiting', 'Resolved')),
            notes       TEXT,
            resolved_on TEXT
        )
        """
    )
    # As in _add_team: the starter task "Address client escalations" is always 8.
    connection.execute("UPDATE tasks SET tracks = 'escalations' WHERE id = 8")


def _add_links(connection: sqlite3.Connection) -> None:
    # Separate from the task categories, which the user can rename and extend.
    connection.execute(
        """
        CREATE TABLE link_categories (
            id         INTEGER PRIMARY KEY,
            name       TEXT    NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL
        )
        """
    )
    connection.executemany(
        "INSERT INTO link_categories (name, sort_order) VALUES (?, ?)",
        [(name, position) for position, name in enumerate(LINK_CATEGORIES, start=1)],
    )
    connection.execute(
        """
        CREATE TABLE links (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT    NOT NULL CHECK (trim(title) <> ''),
            url         TEXT    NOT NULL CHECK (trim(url) <> ''),
            category_id INTEGER NOT NULL REFERENCES link_categories (id),
            notes       TEXT,
            created_at  TEXT    NOT NULL,
            updated_at  TEXT    NOT NULL
        )
        """
    )


def _add_coaching(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE coaching_sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id   INTEGER NOT NULL REFERENCES team_members (id),
            day         TEXT    NOT NULL,
            type        TEXT    NOT NULL CHECK (type IN ('Performance check-in', 'Coaching')),
            preparation TEXT,
            log         TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE coaching_actions (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL REFERENCES coaching_sessions (id) ON DELETE CASCADE,
            text       TEXT    NOT NULL CHECK (trim(text) <> ''),
            due_date   TEXT    NOT NULL,
            done       INTEGER NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX coaching_actions_by_session ON coaching_actions (session_id)"
    )
    # As in _add_team: these starter tasks always have these IDs.
    connection.executemany(
        "UPDATE tasks SET tracks = ? WHERE id = ?",
        [("coaching_sessions", 4), ("coaching_notes", 6), ("coaching_logs", 7)],
    )


MIGRATIONS = (
    _create_initial_schema,
    _insert_starter_data,
    _add_repeating_tasks,
    _add_completion_history,
    _add_calendar,
    _add_team,
    _add_escalations,
    _add_links,
    _add_coaching,
)


def schema_version(connection: sqlite3.Connection) -> int:
    return connection.execute("PRAGMA user_version").fetchone()[0]


def migrate(connection: sqlite3.Connection) -> None:
    """Apply every migration this database has not had yet."""
    if schema_version(connection) > len(MIGRATIONS):
        raise DatabaseVersionError(
            "This database was created by a newer version of the application. "
            "Please update the application to open it."
        )

    for version, migration in enumerate(MIGRATIONS, start=1):
        if schema_version(connection) >= version:
            continue
        with transaction(connection):
            # Check again now that we hold the write lock: another copy of the
            # application may have applied this step while we were waiting.
            if schema_version(connection) < version:
                migration(connection)
                connection.execute(f"PRAGMA user_version = {version}")
