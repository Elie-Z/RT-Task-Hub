"""Client escalations: tasks of the escalations category, with details of their own."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from taskhub.core.models import Priority, Status


class EscalationStatus(StrEnum):
    """The status of the task, which also tells whose turn it is."""

    OPEN = "Open"
    IN_PROGRESS = "In progress"
    WAITING = "Waiting"  # in progress, but waiting for someone else
    RESOLVED = "Resolved"

    @property
    def task_status(self) -> Status:
        return {
            EscalationStatus.OPEN: Status.TO_DO,
            EscalationStatus.RESOLVED: Status.COMPLETED,
        }.get(self, Status.IN_PROGRESS)


@dataclass(frozen=True)
class Escalation:
    client: str | None  # None if the task was created on the board without one
    issue: str  # the title of the task
    opened_on: date
    next_step: str | None = None
    due_date: date | None = None  # when the next step is due
    status: EscalationStatus = EscalationStatus.OPEN
    notes: str | None = None
    priority: Priority = Priority.HIGH
    resolved_on: date | None = None  # when the task was completed; not stored from here
    id: int | None = None  # the ID of the task; None until stored

    @property
    def is_resolved(self) -> bool:
        return self.status == EscalationStatus.RESOLVED

    def is_overdue(self, today: date) -> bool:
        return not self.is_resolved and self.due_date is not None and self.due_date < today
