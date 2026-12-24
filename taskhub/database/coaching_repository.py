"""Reading and writing coaching sessions and their actions."""

import sqlite3
from collections import defaultdict
from datetime import date

from taskhub.core.coaching import Action, CoachingSession, SessionType
from taskhub.core.team import TeamMember
from taskhub.database.transaction import transaction


class CoachingRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_all(self) -> list[CoachingSession]:
        """Return every session by date, including those of RTs who left the team."""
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
            JOIN team_members ON team_members.id = coaching_sessions.member_id
            ORDER BY day, coaching_sessions.id
            """
        )
        return [
            CoachingSession(
                member=TeamMember(row["member_id"], row["member_name"]),
                day=date.fromisoformat(row["day"]),
                type=SessionType(row["type"]),
                preparation=row["preparation"],
                log=row["log"],
                actions=tuple(actions[row["id"]]),
                id=row["id"],
            )
            for row in rows
        ]

    def save(self, session: CoachingSession) -> None:
        """Store a new session, or replace the stored one with the same ID.

        Its actions are saved with it. Stored actions it no longer has are deleted.
        """
        values = (
            session.member.id,
            session.day.isoformat(),
            session.type,
            session.preparation,
            session.log,
        )
        with transaction(self._connection):
            session_id = session.id
            if session_id is None:
                session_id = self._connection.execute(
                    """
                    INSERT INTO coaching_sessions (member_id, day, type, preparation, log)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    values,
                ).lastrowid
            else:
                self._connection.execute(
                    """
                    UPDATE coaching_sessions
                    SET member_id = ?, day = ?, type = ?, preparation = ?, log = ?
                    WHERE id = ?
                    """,
                    (*values, session_id),
                )
            self._save_actions(session_id, session.actions)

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

    def delete(self, session_id: int) -> None:
        """Delete a session together with its actions."""
        self._connection.execute("DELETE FROM coaching_sessions WHERE id = ?", (session_id,))
