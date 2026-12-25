"""Engagement activities, and how each RT takes part in them."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from taskhub.core.team import TeamMember

# With fewer finished activities than this, it is too early to say who rarely joins.
_ENOUGH_ACTIVITIES = 3


class Participation(StrEnum):
    NOT_CONTACTED = "Not contacted"
    SENT = "Instructions sent"
    CONFIRMED = "Confirmed"
    TOOK_PART = "Took part"
    DECLINED = "Declined"
    NOT_INCLUDED = "Not included"  # the activity is not meant for this RT


_WAITING = (Participation.NOT_CONTACTED, Participation.SENT)


@dataclass(frozen=True)
class Participant:
    member: TeamMember
    status: Participation = Participation.NOT_CONTACTED

    @property
    def id(self) -> int:
        return self.member.id

    @property
    def is_waiting(self) -> bool:
        """Whether there is no answer from this RT yet."""
        return self.status in _WAITING


@dataclass(frozen=True)
class Activity:
    name: str
    day: date
    instructions: str | None = None
    link: str | None = None
    follow_up_on: date | None = None
    finished: bool = False
    participants: tuple[Participant, ...] = ()  # filled in from the team when read
    id: int | None = None  # None until stored

    @property
    def invited(self) -> list[Participant]:
        return [p for p in self.participants if p.status != Participation.NOT_INCLUDED]

    def count(self, status: Participation) -> int:
        return sum(p.status == status for p in self.participants)

    @property
    def waiting(self) -> int:
        return sum(p.is_waiting for p in self.participants)

    def needs_follow_up(self, today: date) -> bool:
        return (
            not self.finished
            and self.follow_up_on is not None
            and self.follow_up_on <= today
            and self.waiting > 0
        )

    def message(self) -> str:
        """The text to paste into a chat or email."""
        heading = f"{self.name}\n{self.day:%A} {self.day.day} {self.day:%B %Y}"
        return "\n\n".join(filter(None, (heading, self.instructions, self.link)))


@dataclass(frozen=True)
class Attendance:
    """How many of the finished activities meant for an RT they took part in."""

    joined: int = 0
    invited: int = 0

    @property
    def is_rare(self) -> bool:
        return self.invited >= _ENOUGH_ACTIVITIES and self.joined * 2 < self.invited


def count_attendance(activities: Iterable[Activity]) -> dict[int, Attendance]:
    """Return the attendance of each RT by their ID."""
    result: dict[int, Attendance] = {}
    for activity in activities:
        if activity.finished:
            for participant in activity.invited:
                before = result.get(participant.id, Attendance())
                joined = participant.status == Participation.TOOK_PART
                result[participant.id] = Attendance(before.joined + joined, before.invited + 1)
    return result
