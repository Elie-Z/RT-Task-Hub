"""Client escalations."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class EscalationStatus(StrEnum):
    OPEN = "Open"  # the next step is ours
    WAITING = "Waiting"  # waiting for someone else
    RESOLVED = "Resolved"


@dataclass(frozen=True)
class Escalation:
    client: str
    issue: str
    opened_on: date
    next_step: str | None = None
    due_date: date | None = None  # when the next step is due
    status: EscalationStatus = EscalationStatus.OPEN
    notes: str | None = None
    resolved_on: date | None = None  # filled in when it is saved as resolved
    id: int | None = None  # None until stored

    @property
    def is_resolved(self) -> bool:
        return self.status == EscalationStatus.RESOLVED

    def is_overdue(self, today: date) -> bool:
        return not self.is_resolved and self.due_date is not None and self.due_date < today
