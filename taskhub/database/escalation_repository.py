"""Reading and writing client escalations."""

import sqlite3
from datetime import date

from taskhub.core.escalations import Escalation, EscalationStatus


class EscalationRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_all(self) -> list[Escalation]:
        """Return unresolved escalations by due date, then resolved ones, latest first."""
        rows = self._connection.execute(
            """
            SELECT * FROM escalations
            ORDER BY resolved_on IS NOT NULL, resolved_on DESC,
                     due_date IS NULL, due_date, opened_on, id
            """
        )
        return [
            Escalation(
                client=row["client"],
                issue=row["issue"],
                opened_on=date.fromisoformat(row["opened_on"]),
                next_step=row["next_step"],
                due_date=_to_date(row["due_date"]),
                status=EscalationStatus(row["status"]),
                notes=row["notes"],
                resolved_on=_to_date(row["resolved_on"]),
                id=row["id"],
            )
            for row in rows
        ]

    def save(self, escalation: Escalation, today: date) -> None:
        """Store a new escalation, or replace the stored one with the same ID.

        The day it was resolved is recorded once, and cleared if it is reopened.
        """
        resolved_on = (escalation.resolved_on or today) if escalation.is_resolved else None
        values = (
            escalation.client.strip(),
            escalation.issue.strip(),
            escalation.opened_on.isoformat(),
            escalation.next_step,
            escalation.due_date.isoformat() if escalation.due_date else None,
            escalation.status,
            escalation.notes,
            resolved_on.isoformat() if resolved_on else None,
        )
        if escalation.id is None:
            self._connection.execute(
                """
                INSERT INTO escalations
                    (client, issue, opened_on, next_step, due_date, status, notes, resolved_on)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
        else:
            self._connection.execute(
                """
                UPDATE escalations
                SET client = ?, issue = ?, opened_on = ?, next_step = ?, due_date = ?,
                    status = ?, notes = ?, resolved_on = ?
                WHERE id = ?
                """,
                (*values, escalation.id),
            )

    def delete(self, escalation_id: int) -> None:
        self._connection.execute("DELETE FROM escalations WHERE id = ?", (escalation_id,))


def _to_date(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None
