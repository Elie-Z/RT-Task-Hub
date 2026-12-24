"""Deciding which calendar events become coaching sessions, and what to ask the user."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import Enum, StrEnum, auto

from taskhub.core.team import TeamMember

# Events further ahead stay in the calendar, or a weekly session would fill the board.
DAYS_AHEAD = 14
# How far back sessions are still added that took place while the application was closed.
DAYS_BACK = 14
# A calendar can be incomplete for a moment, so one download without an event is not enough.
MISSES_UNTIL_MISSING = 2

_STARTS_WITH_COACHING = re.compile(r"coaching\b", re.IGNORECASE)
_MENTIONS_COACHING = re.compile(r"\bcoaching\b", re.IGNORECASE)
_CANCELLED = re.compile(r"cancell?ed\s*:", re.IGNORECASE)
# What a calendar shows instead of the title if it only shares availability.
_NOT_TITLES = {"(no title)", "busy", "free", "tentative", "away", "working elsewhere"}


class ImportMode(StrEnum):
    """Which events of a calendar become coaching sessions."""

    NONE = "none"
    MATCHING = "matching"  # by title, asking about the unclear ones
    ALL = "all"


class Match(Enum):
    YES = auto()
    NO = auto()
    ASK = auto()


class ReviewKind(Enum):
    UNCLEAR = auto()  # the event may or may not be a coaching session
    CHANGED = auto()  # both the event and its card were changed
    MISSING = auto()  # the event was cancelled or deleted


@dataclass(frozen=True)
class Review:
    """Something only the user can decide."""

    kind: ReviewKind
    title: str  # of the event, or of the card if there is one
    day: date | None
    uid: str
    occurrence: str = ""
    task_id: int | None = None
    calendar_id: int | None = None
    new_title: str | None = None  # what the calendar says, where it differs
    new_day: date | None = None


def match(title: str, mode: ImportMode) -> Match:
    if mode == ImportMode.NONE or title.casefold() in _NOT_TITLES or is_cancelled(title):
        return Match.NO
    if mode == ImportMode.ALL or _STARTS_WITH_COACHING.match(title):
        return Match.YES
    return Match.ASK if _MENTIONS_COACHING.search(title) else Match.NO


def is_cancelled(title: str) -> bool:
    """Outlook keeps a cancelled meeting in the calendar of those invited, renamed."""
    return bool(_CANCELLED.match(title))


def member_named_in(title: str, members: Iterable[TeamMember]) -> TeamMember | None:
    """Return the one RT whose full name is in the title, or None if that is not clear."""
    named = [
        member
        for member in members
        if re.search(rf"(?<!\w){re.escape(member.name)}(?!\w)", title, re.IGNORECASE)
    ]
    return named[0] if len(named) == 1 else None
