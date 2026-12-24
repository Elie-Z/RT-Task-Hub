"""Reading and writing client escalations, which are tasks with extra details."""

import sqlite3
from datetime import date

from taskhub.core.escalations import Escalation, EscalationStatus
from taskhub.core.models import Section, Status, Task
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.task_repository import TaskRepository
from taskhub.database.transaction import transaction


class EscalationRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._tasks = TaskRepository(connection)
        self._categories = CategoryRepository(connection)

    def list_all(self) -> list[Escalation]:
        """Return unresolved escalations by due date, then resolved ones, latest first.

        These are all tasks of the escalations category, wherever they were created.
        The starter task that only counts the escalations is not one itself.
        """
        details = {
            row["task_id"]: row
            for row in self._connection.execute("SELECT * FROM escalation_details")
        }
        category = self._categories.name_for(Section.ESCALATIONS)
        escalations = [
            self._to_escalation(task, details.get(task.id))
            for task in self._tasks.list_tasks()
            if task.category == category and not task.tracks
        ]
        unresolved = [e for e in escalations if not e.is_resolved]
        unresolved.sort(key=lambda e: (e.due_date or date.max, e.opened_on, e.id))
        resolved = [e for e in escalations if e.is_resolved]
        resolved.sort(key=lambda e: (e.resolved_on or date.min, e.id), reverse=True)
        return unresolved + resolved

    def save(self, escalation: Escalation) -> None:
        """Store a new escalation, or replace the stored one with the same ID."""
        task_details = {
            "title": escalation.issue,
            "priority": escalation.priority,
            "status": escalation.status.task_status,
            "due_date": escalation.due_date,
            "notes": escalation.notes,
        }
        with transaction(self._connection):
            task_id = escalation.id
            if task_id is None:
                category = self._categories.name_for(Section.ESCALATIONS)
                task_id = self._tasks.add(category=category, **task_details).id
            else:
                self._tasks.change(task_id, **task_details)
            self._connection.execute(
                """
                INSERT OR REPLACE INTO escalation_details
                    (task_id, client, opened_on, next_step, waiting)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    (escalation.client or "").strip() or None,
                    escalation.opened_on.isoformat(),
                    escalation.next_step,
                    escalation.status == EscalationStatus.WAITING,
                ),
            )

    def has_details(self, task_id: int) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM escalation_details WHERE task_id = ?", (task_id,)
        ).fetchone()
        return row is not None

    def delete(self, task_id: int) -> None:
        self._tasks.delete(task_id)

    def _to_escalation(self, task: Task, details: sqlite3.Row | None) -> Escalation:
        status = {
            Status.TO_DO: EscalationStatus.OPEN,
            Status.IN_PROGRESS: EscalationStatus.IN_PROGRESS,
            Status.COMPLETED: EscalationStatus.RESOLVED,
        }[task.status]
        resolved_on = None
        if status == EscalationStatus.RESOLVED:
            if completions := self._tasks.list_completions(task.id):
                resolved_on = completions[0].completed_at.astimezone().date()
        return Escalation(
            client=task.client,
            issue=task.title,
            opened_on=(
                date.fromisoformat(details["opened_on"])
                if details
                else task.created_at.astimezone().date()
            ),
            next_step=details["next_step"] if details else None,
            due_date=task.due_date,
            status=EscalationStatus.WAITING if task.waiting else status,
            notes=task.notes,
            priority=task.priority,
            resolved_on=resolved_on,
            id=task.id,
        )
