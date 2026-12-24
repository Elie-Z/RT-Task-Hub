"""Coaching sessions with RTs and the actions agreed in them."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from taskhub.core.models import TrackedWork
from taskhub.core.team import TeamMember


class SessionType(StrEnum):
    CHECK_IN = "Performance check-in"
    COACHING = "Coaching"


class SessionStatus(StrEnum):
    """Follows from the date and the log, so nobody has to keep it up to date."""

    TO_LOG = "Log to complete"
    PLANNED = "Planned"
    LOGGED = "Logged"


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
    member: TeamMember
    day: date
    type: SessionType = SessionType.CHECK_IN
    preparation: str | None = None  # discussion notes, written before the session
    log: str | None = None  # what was discussed and agreed, written after it
    actions: tuple[Action, ...] = ()
    id: int | None = None  # None until stored

    def status(self, today: date) -> SessionStatus:
        if self.log:
            return SessionStatus.LOGGED
        return SessionStatus.PLANNED if self.day > today else SessionStatus.TO_LOG

    def needs_preparation(self, today: date) -> bool:
        return not self.log and not self.preparation and self.day >= today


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
