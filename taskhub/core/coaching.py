"""Coaching sessions: tasks of the coaching category, with notes and agreed actions."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from taskhub.core.models import Priority, Status, TrackedWork
from taskhub.core.team import TeamMember


class SessionType(StrEnum):
    CHECK_IN = "Performance check-in"
    COACHING = "Coaching"


class SessionStatus(StrEnum):
    """Follows from the task and the log, so nobody has to keep it up to date."""

    TO_LOG = "Log to complete"
    PLANNED = "Planned"
    LOGGED = "Logged"
    COMPLETED = "Completed"  # a coaching task without an RT, so there is nothing to log


@dataclass(frozen=True)
class Action:
    text: str
    due_date: date
    done: bool = False
    id: int | None = None  # None until stored

    def is_overdue(self, today: date) -> bool:
        return not self.done and self.due_date < today


@dataclass(frozen=True)
class CoachingSession:
    """What the task and the session share, such as the date, is stored with the task.

    When a repeating task returns, its session stays as a past one with its own date.
    """

    member: TeamMember | None  # None if the task was created on the board
    day: date | None  # the due date of the task
    type: SessionType = SessionType.CHECK_IN
    preparation: str | None = None  # discussion notes, which are the notes of the task
    log: str | None = None  # what was discussed and agreed, written after it
    actions: tuple[Action, ...] = ()
    title: str = ""  # of the task; blank means the default one
    priority: Priority = Priority.MEDIUM
    task_status: Status = Status.TO_DO
    task_id: int | None = None  # None until stored, or if a past session's task is gone
    is_past: bool = False
    id: int | None = None  # None until details are stored

    @property
    def key(self) -> tuple[int | None, int | None]:
        """Tells sessions apart, also while a task has no session details yet."""
        return self.task_id, self.id

    @property
    def default_title(self) -> str:
        return f"{self.type}: {self.member.name}" if self.member else self.type.value

    def status(self, today: date) -> SessionStatus:
        if self.log:
            return SessionStatus.LOGGED
        is_over = self.is_past or self.task_status == Status.COMPLETED
        if is_over:
            return SessionStatus.TO_LOG if self.member else SessionStatus.COMPLETED
        if self.day is None or self.day > today:
            return SessionStatus.PLANNED
        return SessionStatus.TO_LOG

    def needs_preparation(self, today: date) -> bool:
        return (
            not self.log
            and not self.preparation
            and self.task_status != Status.COMPLETED
            and self.day is not None
            and self.day >= today
        )


def count_open_coaching(
    sessions: Iterable[CoachingSession], today: date
) -> dict[TrackedWork, int]:
    sessions = list(sessions)
    statuses = [session.status(today) for session in sessions]
    open_actions = sum(not action.done for session in sessions for action in session.actions)
    return {
        TrackedWork.COACHING_SESSIONS: statuses.count(SessionStatus.PLANNED),
        TrackedWork.COACHING_NOTES: sum(s.needs_preparation(today) for s in sessions),
        TrackedWork.COACHING_LOGS: statuses.count(SessionStatus.TO_LOG) + open_actions,
    }
