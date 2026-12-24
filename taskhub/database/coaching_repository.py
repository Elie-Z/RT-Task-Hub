"""Reading and writing coaching sessions, which are tasks with notes and actions."""

import sqlite3
from collections import defaultdict
from datetime import date

from taskhub.core.coaching import Action, CoachingSession, SessionType
from taskhub.core.models import Priority, Section, Status, Task
from taskhub.core.team import TeamMember
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.task_repository import TaskRepository
from taskhub.database.transaction import transaction


class CoachingRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._tasks = TaskRepository(connection)
        self._categories = CategoryRepository(connection)

    def list_all(self) -> list[CoachingSession]:
        """Return every session by date, including those of RTs who left the team.

        These are all tasks of the coaching category, wherever they were created, and
        the past sessions of repeating ones. The starter tasks that only count the
        sessions are not sessions themselves.
        """
        actions = defaultdict(list)
        for row in self._connection.execute(
            "SELECT * FROM coaching_actions ORDER BY due_date, id"
        ):
            actions[row["session_id"]].append(
                Action(
                    text=row["text"],
                    due_date=date.fromisoformat(row["due_date"]),
                    done=bool(row["done"]),
                    id=row["id"],
                )
            )
        rows = self._connection.execute(
            """
            SELECT coaching_sessions.*, team_members.name AS member_name
            FROM coaching_sessions
            LEFT JOIN team_members ON team_members.id = coaching_sessions.member_id
            ORDER BY coaching_sessions.id
            """
        ).fetchall()
        tasks = {task.id: task for task in self._tasks.list_tasks()}
        category = self._categories.name_for(Section.COACHING)
        current = {row["task_id"]: row for row in rows if row["day"] is None}
        sessions = [
            _to_session(current.get(task.id), task, actions)
            for task in tasks.values()
            if task.category == category and not task.tracks
        ]
        sessions += [
            _to_session(row, tasks.get(row["task_id"]), actions) for row in rows if row["day"]
        ]
        return sorted(sessions, key=lambda s: (s.day or date.max, s.id or 0, s.task_id or 0))

    def save(self, session: CoachingSession) -> int | None:
        """Store a new session, or replace the stored one, and return the ID of its task.

        Its task and actions are saved with it. Stored actions it no longer has are deleted. A past
        session leaves the task alone, which is about its next date by now.
        """
        with transaction(self._connection):
            task_id = session.task_id if session.is_past else self._save_task(session)
            values = (
                task_id,
                session.member.id if session.member else None,
                session.day.isoformat() if session.is_past else None,
                session.type,
                session.preparation if session.is_past else None,
                session.log,
            )
            session_id = session.id
            if session_id is None:
                session_id = self._connection.execute(
                    """
                    INSERT INTO coaching_sessions
                        (task_id, member_id, day, type, preparation, log)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    values,
                ).lastrowid
            else:
                self._connection.execute(
                    """
                    UPDATE coaching_sessions
                    SET task_id = ?, member_id = ?, day = ?, type = ?, preparation = ?, log = ?
                    WHERE id = ?
                    """,
                    (*values, session_id),
                )
            self._save_actions(session_id, session.actions)
        return task_id

    def _save_task(self, session: CoachingSession) -> int:
        details = {
            "title": session.title.strip() or session.default_title,
            "priority": session.priority,
            "status": session.task_status,
            "due_date": session.day,
            "notes": session.preparation,
        }
        if session.task_id is None:
            category = self._categories.name_for(Section.COACHING)
            return self._tasks.add(category=category, **details).id
        self._tasks.change(session.task_id, **details)
        return session.task_id

    def _save_actions(self, session_id: int, actions: tuple[Action, ...]) -> None:
        kept = {action.id for action in actions}
        stored = self._connection.execute(
            "SELECT id FROM coaching_actions WHERE session_id = ?", (session_id,)
        ).fetchall()
        for row in stored:
            if row["id"] not in kept:
                self._connection.execute(
                    "DELETE FROM coaching_actions WHERE id = ?", (row["id"],)
                )
        for action in actions:
            values = (action.text.strip(), action.due_date.isoformat(), action.done, session_id)
            if action.id is None:
                self._connection.execute(
                    """
                    INSERT INTO coaching_actions (text, due_date, done, session_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    values,
                )
            else:
                self._connection.execute(
                    """
                    UPDATE coaching_actions SET text = ?, due_date = ?, done = ?
                    WHERE session_id = ? AND id = ?
                    """,
                    (*values, action.id),
                )

    def set_done(self, action_id: int, done: bool) -> None:
        self._connection.execute(
            "UPDATE coaching_actions SET done = ? WHERE id = ?", (done, action_id)
        )

    def has_details(self, task_id: int) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM coaching_sessions WHERE task_id = ? AND day IS NULL", (task_id,)
        ).fetchone()
        return row is not None

    def delete(self, session: CoachingSession) -> None:
        """Delete a session together with its actions and, unless it is a past one, its task."""
        if session.is_past:
            self._connection.execute("DELETE FROM coaching_sessions WHERE id = ?", (session.id,))
        else:
            self._tasks.delete(session.task_id)


def _to_session(
    row: sqlite3.Row | None, task: Task | None, actions: dict[int, list[Action]]
) -> CoachingSession:
    """Combine a task with its session details, either of which can be missing."""
    is_past = row is not None and row["day"] is not None
    member = None
    if row and row["member_id"]:
        member = TeamMember(row["member_id"], row["member_name"])
    return CoachingSession(
        member=member,
        day=date.fromisoformat(row["day"]) if is_past else task.due_date,
        type=SessionType(row["type"]) if row else SessionType.COACHING,
        preparation=row["preparation"] if is_past else task.notes,
        log=row["log"] if row else None,
        actions=tuple(actions[row["id"]]) if row else (),
        title=task.title if task else "",
        priority=task.priority if task else Priority.MEDIUM,
        task_status=task.status if task else Status.COMPLETED,
        task_id=task.id if task else None,
        is_past=is_past,
        id=row["id"] if row else None,
    )
