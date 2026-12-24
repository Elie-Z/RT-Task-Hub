"""The Task model and its allowed values."""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum


class Priority(StrEnum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"


class Status(StrEnum):
    TO_DO = "To Do"
    IN_PROGRESS = "In Progress"
    COMPLETED = "Completed"


class TrackedWork(StrEnum):
    """Work whose open items are counted on the matching task card."""

    PTO_REVIEW = "pto_review"
    PTO_PLOTTING = "pto_plotting"
    TIME_CORRECTIONS = "time_corrections"
    ESCALATIONS = "escalations"
    COACHING_SESSIONS = "coaching_sessions"
    COACHING_NOTES = "coaching_notes"
    COACHING_LOGS = "coaching_logs"


class Repeat(StrEnum):
    NEVER = "Never"
    DAILY = "Daily"
    WEEKDAYS = "Weekdays"
    WEEKLY = "Weekly"
    MONTHLY = "Monthly"


@dataclass(frozen=True)
class Task:
    """A task as stored in the database. Timestamps are timezone-aware UTC."""

    id: int
    title: str
    category: str
    priority: Priority
    status: Status
    due_date: date | None
    notes: str | None
    repeat: Repeat
    repeat_start: date | None  # the due date the user chose; later dates count from it
    next_repeat: date | None  # when a completed repeating task returns to To Do
    created_at: datetime
    updated_at: datetime
    tracks: TrackedWork | None = None  # the records this task stands for

    def is_overdue(self, today: date) -> bool:
        return (
            self.status != Status.COMPLETED
            and self.due_date is not None
            and self.due_date < today
        )


@dataclass(frozen=True)
class Completion:
    """One occasion on which a task was completed."""

    completed_at: datetime  # timezone-aware UTC
    due_date: date | None  # the due date the task had at the time
