"""Versioned database schema.

SQLite's built-in `user_version` records how many migrations a database has
had. Each migration runs once, in its own transaction, so a failure or crash
rolls that step back completely.

To change the schema, append a function to MIGRATIONS. Never edit, reorder or
remove one that has been released: existing databases have already run it.
"""

import sqlite3
from datetime import UTC, date, datetime, time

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


def _link_records_to_tasks(connection: sqlite3.Connection) -> None:
    """Make every escalation and coaching session the details of a task.

    What both had (title, status, due date, notes) moves to the task, so that it is
    stored only once. Details refer to their task and are deleted with it.
    """
    connection.execute("ALTER TABLE categories ADD COLUMN section TEXT")
    # The starter categories always have these IDs, whatever they are called now.
    connection.executemany(
        "UPDATE categories SET section = ? WHERE id = ?", [("coaching", 2), ("escalations", 4)]
    )
    escalations = _move_escalations(connection)
    sessions = _move_coaching_sessions(connection)

    connection.execute("CREATE TABLE startup_notice (text TEXT NOT NULL)")
    if escalations or sessions:
        connection.execute(
            "INSERT INTO startup_notice (text) VALUES (?)",
            (
                "Coaching sessions and escalations are now cards on the board too, so you "
                "only enter them once.\n\n"
                f"Cards added: {escalations} for escalations and {sessions} for coaching "
                "sessions. If you had already made a card for one of them yourself, you can "
                "delete the card you made.",
            ),
        )


def _move_escalations(connection: sqlite3.Connection) -> int:
    connection.execute(
        """
        CREATE TABLE escalation_details (
            task_id   INTEGER PRIMARY KEY REFERENCES tasks (id) ON DELETE CASCADE,
            client    TEXT,
            opened_on TEXT    NOT NULL,
            next_step TEXT,
            waiting   INTEGER NOT NULL
        )
        """
    )
    rows = connection.execute("SELECT * FROM escalations ORDER BY id").fetchall()
    statuses = {"Open": "To Do", "Waiting": "In Progress", "Resolved": "Completed"}
    for row in rows:
        task_id = _insert_task(
            connection, 4, row["issue"], "High", statuses[row["status"]], row["due_date"],
            row["notes"], completed_on=row["resolved_on"],
        )
        connection.execute(
            "INSERT INTO escalation_details VALUES (?, ?, ?, ?, ?)",
            (task_id, row["client"], row["opened_on"], row["next_step"],
             row["status"] == "Waiting"),
        )
    connection.execute("DROP TABLE escalations")
    return len(rows)


def _move_coaching_sessions(connection: sqlite3.Connection) -> int:
    # New tables, because SQLite cannot make the existing member_id and day optional.
    # Renaming the old sessions also redirects the old actions to them.
    connection.execute("ALTER TABLE coaching_sessions RENAME TO old_sessions")
    connection.execute("ALTER TABLE coaching_actions RENAME TO old_actions")
    # `day` and `preparation` are only filled in once a repeating task has moved on to
    # its next date. Until then they are the due date and the notes of the task.
    connection.execute(
        """
        CREATE TABLE coaching_sessions (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id     INTEGER REFERENCES tasks (id) ON DELETE CASCADE,
            member_id   INTEGER REFERENCES team_members (id),
            day         TEXT,
            type        TEXT NOT NULL CHECK (type IN ('Performance check-in', 'Coaching')),
            preparation TEXT,
            log         TEXT,
            CHECK (task_id IS NOT NULL OR day IS NOT NULL)
        )
        """
    )
    connection.execute(
        "CREATE UNIQUE INDEX current_session_of_task ON coaching_sessions (task_id) "
        "WHERE day IS NULL"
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
    rows = connection.execute(
        """
        SELECT old_sessions.*, team_members.name AS member
        FROM old_sessions JOIN team_members ON team_members.id = member_id
        ORDER BY old_sessions.id
        """
    ).fetchall()
    for row in rows:
        task_id = _insert_task(
            connection, 2, f"{row['type']}: {row['member']}", "Medium",
            "Completed" if row["log"] else "To Do", row["day"], row["preparation"],
            completed_on=row["day"] if row["log"] else None,
        )
        connection.execute(
            """
            INSERT INTO coaching_sessions (id, task_id, member_id, type, log)
            VALUES (?, ?, ?, ?, ?)
            """,
            (row["id"], task_id, row["member_id"], row["type"], row["log"]),
        )
    connection.execute("INSERT INTO coaching_actions SELECT * FROM old_actions")
    connection.execute("DROP TABLE old_actions")
    connection.execute("DROP TABLE old_sessions")
    connection.execute(
        "CREATE INDEX coaching_actions_by_session ON coaching_actions (session_id)"
    )
    return len(rows)


def _insert_task(
    connection: sqlite3.Connection,
    category_id: int,
    title: str,
    priority: str,
    status: str,
    due_date: str | None,
    notes: str | None,
    completed_on: str | None,
) -> int:
    now = datetime.now(UTC).isoformat()
    task_id = connection.execute(
        """
        INSERT INTO tasks (title, category_id, priority, status, due_date, notes,
                           repeat_start, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (title, category_id, priority, status, due_date, notes, due_date, now, now),
    ).lastrowid
    if completed_on:
        # Only the day was stored. Noon stays on that day if the time zone changes a little.
        noon = datetime.combine(date.fromisoformat(completed_on), time(12)).astimezone(UTC)
        connection.execute(
            "INSERT INTO completions (task_id, completed_at, due_date) VALUES (?, ?, ?)",
            (task_id, noon.isoformat(), due_date),
        )
    return task_id


def _add_session_import(connection: sqlite3.Connection) -> None:
    # Off for calendars that are already connected, until the user chooses otherwise.
    connection.execute(
        """
        ALTER TABLE calendars ADD COLUMN imports TEXT NOT NULL DEFAULT 'none'
            CHECK (imports IN ('none', 'matching', 'all'))
        """
    )
    connection.execute("ALTER TABLE calendars ADD COLUMN imports_from TEXT")
    # Which date of a repeating event it is. Empty for other events, and NULL for events
    # stored before this was known.
    connection.execute("ALTER TABLE external_events ADD COLUMN occurrence TEXT")
    connection.execute(
        """
        CREATE TABLE event_links (
            uid         TEXT    NOT NULL,
            occurrence  TEXT    NOT NULL,
            calendar_id INTEGER REFERENCES calendars (id) ON DELETE SET NULL,
            task_id     INTEGER REFERENCES tasks (id) ON DELETE SET NULL,
            title       TEXT    NOT NULL,
            day         TEXT    NOT NULL,
            new_title   TEXT,
            new_day     TEXT,
            misses      INTEGER NOT NULL DEFAULT 0,
            kept        INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (uid, occurrence)
        )
        """
    )
    connection.execute("CREATE INDEX event_links_by_task ON event_links (task_id)")
    connection.execute(
        "CREATE TABLE event_choices (uid TEXT PRIMARY KEY, wanted INTEGER NOT NULL)"
    )


def _add_meeting_completion(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE events ADD COLUMN done INTEGER NOT NULL DEFAULT 0")


def _add_engagement(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE activities (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT    NOT NULL CHECK (trim(name) <> ''),
            day          TEXT    NOT NULL,
            instructions TEXT,
            link         TEXT,
            follow_up_on TEXT,
            finished     INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE activity_participants (
            activity_id INTEGER NOT NULL REFERENCES activities (id) ON DELETE CASCADE,
            member_id   INTEGER NOT NULL REFERENCES team_members (id),
            status      TEXT    NOT NULL CHECK (status IN (
                'Not contacted', 'Instructions sent', 'Confirmed', 'Took part', 'Declined',
                'Not included'
            )),
            PRIMARY KEY (activity_id, member_id)
        )
        """
    )
    # As in _add_team: the starter task "Coordinate RT engagement initiatives" is always 9.
    connection.execute("UPDATE tasks SET tracks = 'engagement' WHERE id = 9")


def _remove_attendance_task(connection: sqlite3.Connection) -> None:
    # The starter task was not needed after all. Under another title it is the user's own.
    connection.execute(
        "DELETE FROM tasks WHERE id = 5 AND title = 'Review RT attendance and productivity'"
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
    _link_records_to_tasks,
    _add_session_import,
    _add_meeting_completion,
    _add_engagement,
    _remove_attendance_task,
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
