"""The RTs on the team, their time off and their time corrections."""

from dataclasses import dataclass
from datetime import date, time
from enum import StrEnum


class PtoType(StrEnum):
    VACATION = "Vacation"
    SICK = "Sick"
    PERSONAL = "Personal"
    OTHER = "Other"


class Decision(StrEnum):
    PENDING = "Pending"
    APPROVED = "Approved"
    DECLINED = "Declined"


class CorrectionResult(StrEnum):
    TO_VALIDATE = "To validate"
    VALIDATED = "Validated"
    REJECTED = "Rejected"


@dataclass(frozen=True)
class TeamMember:
    id: int
    name: str


@dataclass(frozen=True)
class PtoRequest:
    member: TeamMember
    first_day: date
    last_day: date  # included in the time off
    type: PtoType = PtoType.VACATION
    decision: Decision = Decision.PENDING
    plotted: bool = False  # entered in the official schedule
    notes: str | None = None
    id: int | None = None  # None until stored

    @property
    def needs_plotting(self) -> bool:
        return self.decision == Decision.APPROVED and not self.plotted

    def is_current(self, today: date) -> bool:
        """Whether it still needs attention, or is approved time off yet to end."""
        if self.decision == Decision.APPROVED:
            return not self.plotted or self.last_day >= today
        return self.decision == Decision.PENDING

    def occurs_on(self, day: date) -> bool:
        return self.first_day <= day <= self.last_day

    def overlaps(self, other: "PtoRequest") -> bool:
        return self.first_day <= other.last_day and other.first_day <= self.last_day


@dataclass(frozen=True)
class TimeCorrection:
    member: TeamMember
    day: date
    recorded_start: time | None  # None if the RT did not clock in
    recorded_end: time | None  # None if the RT did not clock out
    requested_start: time
    requested_end: time
    result: CorrectionResult = CorrectionResult.TO_VALIDATE
    reason: str | None = None
    id: int | None = None  # None until stored
