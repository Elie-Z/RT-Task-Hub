"""Reading and writing tasks."""

import sqlite3
from datetime import UTC, date, datetime
from typing import Any

from taskhub.core.models import Completion, Priority, Repeat, Status, Task, TrackedWork
from taskhub.core.recurrence import current_occurrence, next_occurrence
from taskhub.core.session_import import MISSES_UNTIL_MISSING
from taskhub.database.transaction import transaction

_SELECT_TASKS = f"""
    SELECT tasks.*, categories.name AS category, escalation_details.client,
           coalesce(escalation_details.waiting, 0) AS waiting,
           EXISTS (
               SELECT 1 FROM event_links
               WHERE event_links.task_id = tasks.id AND (
                   new_title IS NOT NULL OR new_day IS NOT NULL
                   OR (misses >= {MISSES_UNTIL_MISSING} AND NOT kept AND day >= date('now', 'localtime'))
               )
           ) AS calendar_changed
    FROM tasks
    JOIN categories ON categories.id = tasks.category_id
    LEFT JOIN escalation_details
        ON escalation_details.task_id = tasks.id AND categories.section = 'escalations'
"""


class TaskRepository:
    """Task storage.

    `add` and `update` raise sqlite3.IntegrityError if the title is blank, or
    the category, priority, status or repeat value does not exist.

    Every change to Completed is added to the task's completion history. Moving
    a task out of Completed by hand removes that entry again, since the task was
    not finished after all; a repeating task returning by itself keeps it.

    Methods that depend on the current day accept `today` so it can be tested.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_tasks(self) -> list[Task]:
        rows = self._connection.execute(f"{_SELECT_TASKS} ORDER BY tasks.id")
        return [_to_task(row) for row in rows]

    def get(self, task_id: int) -> Task | None:
        row = self._connection.execute(
            f"{_SELECT_TASKS} WHERE tasks.id = ?", (task_id,)
        ).fetchone()
        return _to_task(row) if row else None

    def add(
        self,
        title: str,
        category: str,
        priority: Priority = Priority.MEDIUM,
        status: Status = Status.TO_DO,
        due_date: date | None = None,
        notes: str | None = None,
        repeat: Repeat = Repeat.NEVER,
        today: date | None = None,
    ) -> Task:
        """Store a new task and return it."""
        next_repeat = None
        if status == Status.COMPLETED and repeat != Repeat.NEVER:
            next_repeat = _date_to_return(repeat, due_date, due_date, today or date.today())

        now = _now()
        with transaction(self._connection):
            cursor = self._connection.execute(
                """
                INSERT INTO tasks (title, category_id, priority, status, due_date, notes,
                                   repeat, repeat_start, next_repeat, created_at, updated_at)
                VALUES (?, (SELECT id FROM categories WHERE name = ?), ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    title.strip(),
                    category,
                    priority,
                    status,
                    _to_text(due_date),
                    notes,
                    repeat,
                    _to_text(due_date),
                    _to_text(next_repeat),
                    now,
                    now,
                ),
            )
            if status == Status.COMPLETED:
                self._record_completion(cursor.lastrowid, now, due_date)
        return self.get(cursor.lastrowid)

    def update(
        self,
        task_id: int,
        *,
        title: str,
        category: str,
        priority: Priority,
        status: Status,
        due_date: date | None,
        notes: str | None,
        repeat: Repeat,
        today: date | None = None,
    ) -> None:
        """Replace a task's details. Does nothing if the task no longer exists."""
        current = self.get(task_id)
        if current is None:
            return

        schedule_changed = (repeat, due_date) != (current.repeat, current.due_date)
        repeat_start = due_date if schedule_changed else current.repeat_start

        if status != Status.COMPLETED or repeat == Repeat.NEVER:
            next_repeat = None
        elif schedule_changed or current.status != Status.COMPLETED:
            next_repeat = _date_to_return(repeat, repeat_start, due_date, today or date.today())
        else:
            next_repeat = current.next_repeat

        now = _now()
        with transaction(self._connection):
            self._connection.execute(
                """
                UPDATE tasks
                SET title = ?, category_id = (SELECT id FROM categories WHERE name = ?),
                    priority = ?, status = ?, due_date = ?, notes = ?, repeat = ?,
                    repeat_start = ?, next_repeat = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    title.strip(),
                    category,
                    priority,
                    status,
                    _to_text(due_date),
                    notes,
                    repeat,
                    _to_text(repeat_start),
                    _to_text(next_repeat),
                    now,
                    task_id,
                ),
            )
            if status != current.status:
                # Moving the card means that the wait is over.
                self._connection.execute(
                    "UPDATE escalation_details SET waiting = 0 WHERE task_id = ?", (task_id,)
                )
            if status == Status.COMPLETED and current.status != Status.COMPLETED:
                self._record_completion(task_id, now, due_date)
            elif status != Status.COMPLETED and current.status == Status.COMPLETED:
                self._remove_latest_completion(task_id)

    def set_status(self, task_id: int, status: Status, today: date | None = None) -> None:
        """Move a task to another status, leaving everything else as it is."""
        task = self.get(task_id)
        if task and task.status != status:
            self.change(task_id, status=status, today=today)

    def change(self, task_id: int, *, today: date | None = None, **details: Any) -> None:
        """Replace only the given details. Does nothing if the task no longer exists."""
        if task := self.get(task_id):
            fields = ("title", "category", "priority", "status", "due_date", "notes", "repeat")
            current = {name: getattr(task, name) for name in fields}
            self.update(task_id, **(current | details), today=today)

    def list_completions(self, task_id: int) -> list[Completion]:
        """Return when the task was completed, most recent first."""
        rows = self._connection.execute(
            "SELECT completed_at, due_date FROM completions WHERE task_id = ? ORDER BY id DESC",
            (task_id,),
        )
        return [
            Completion(datetime.fromisoformat(row["completed_at"]), _to_date(row["due_date"]))
            for row in rows
        ]

    def _record_completion(self, task_id: int, completed_at: str, due_date: date | None) -> None:
        self._connection.execute(
            "INSERT INTO completions (task_id, completed_at, due_date) VALUES (?, ?, ?)",
            (task_id, completed_at, _to_text(due_date)),
        )

    def _remove_latest_completion(self, task_id: int) -> None:
        self._connection.execute(
            "DELETE FROM completions WHERE id = (SELECT max(id) FROM completions WHERE task_id = ?)",
            (task_id,),
        )

    def delete(self, task_id: int) -> None:
        """Delete a task together with its completion history and details.

        Coaching sessions held on earlier dates of a repeating task are kept.
        """
        with transaction(self._connection):
            self._connection.execute(
                "UPDATE coaching_sessions SET task_id = NULL WHERE task_id = ? AND day IS NOT NULL",
                (task_id,),
            )
            self._connection.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    def reopen_repeating_tasks(self, today: date | None = None) -> int:
        """Return completed repeating tasks to To Do once their next date arrives.

        Returns how many tasks were reopened.
        """
        today = today or date.today()
        ready = [t for t in self.list_tasks() if t.next_repeat and t.next_repeat <= today]
        for task in ready:
            due_date = None
            if task.due_date:
                start = task.repeat_start or task.due_date
                due_date = current_occurrence(task.repeat, start, task.next_repeat, today)
            with transaction(self._connection):
                self._start_new_session(task)
                self._connection.execute(
                    """
                    UPDATE tasks
                    SET status = ?, due_date = ?, next_repeat = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (Status.TO_DO, _to_text(due_date), _now(), task.id),
                )
        return len(ready)

    def _start_new_session(self, task: Task) -> None:
        """Keep the coaching session of the date that passed, and begin an empty one."""
        completions = self.list_completions(task.id)
        completed_on = completions[0].completed_at if completions else task.updated_at
        cursor = self._connection.execute(
            """
            UPDATE coaching_sessions SET day = ?, preparation = ?
            WHERE task_id = ? AND day IS NULL
            """,
            (
                _to_text(task.due_date or completed_on.astimezone().date()),
                task.notes,
                task.id,
            ),
        )
        if cursor.rowcount:
            self._connection.execute(
                """
                INSERT INTO coaching_sessions (task_id, member_id, type)
                SELECT task_id, member_id, type FROM coaching_sessions
                WHERE task_id = ? ORDER BY id DESC LIMIT 1
                """,
                (task.id,),
            )


def _date_to_return(
    repeat: Repeat, start: date | None, due_date: date | None, today: date
) -> date:
    """When a task completed today should come back.

    A task finished before its due date skips that date, as it is already done.
    """
    return next_occurrence(repeat, start or today, after=max(today, due_date or today))


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _to_text(day: date | None) -> str | None:
    return day.isoformat() if day else None


def _to_date(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def _to_task(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        title=row["title"],
        category=row["category"],
        priority=Priority(row["priority"]),
        status=Status(row["status"]),
        due_date=_to_date(row["due_date"]),
        notes=row["notes"],
        repeat=Repeat(row["repeat"]),
        repeat_start=_to_date(row["repeat_start"]),
        next_repeat=_to_date(row["next_repeat"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        tracks=TrackedWork(row["tracks"]) if row["tracks"] else None,
        client=row["client"],
        calendar_changed=(
            bool(row["calendar_changed"]) and row["status"] != Status.COMPLETED
        ),
        waiting=bool(row["waiting"]) and row["status"] == Status.IN_PROGRESS,
    )
