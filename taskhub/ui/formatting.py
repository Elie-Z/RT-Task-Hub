"""Text shared by several screens."""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta

from taskhub.core.events import CalendarEvent, ExternalCalendar
from taskhub.core.models import Completion, Repeat, TrackedWork
from taskhub.core.team import Decision, PtoRequest

REPEAT_LABELS = {
    Repeat.NEVER: "Does not repeat",
    Repeat.DAILY: "Every day",
    Repeat.WEEKDAYS: "Every weekday (Mon–Fri)",
    Repeat.WEEKLY: "Every week",
    Repeat.MONTHLY: "Every month",
}


_OPEN_WORK_LABELS = {
    TrackedWork.PTO_REVIEW: "to review",
    TrackedWork.PTO_PLOTTING: "to plot",
    TrackedWork.TIME_CORRECTIONS: "to validate",
    TrackedWork.ESCALATIONS: "unresolved",
    TrackedWork.COACHING_SESSIONS: "upcoming",
    TrackedWork.COACHING_NOTES: "without notes",
    TrackedWork.COACHING_LOGS: "to complete",
    TrackedWork.ENGAGEMENT: "to follow up",
}


def format_completion(completion: Completion, today: date) -> str:
    """Describe a completion in local time, such as "5 Jan at 14:30 (due 4 Jan, late)"."""
    completed = completion.completed_at.astimezone()
    text = f"{format_date(completed.date(), today)} at {completed:%H:%M}"
    if completion.due_date is None:
        return text
    late = ", late" if completed.date() > completion.due_date else ""
    return f"{text} (due {format_date(completion.due_date, today)}{late})"


def format_date(day: date, today: date) -> str:
    """Format a date as "5 Jan", adding the year when it is not this year."""
    text = f"{day.day} {day:%b}"
    return text if day.year == today.year else f"{text} {day.year}"


def event_time_on(event: CalendarEvent, day: date) -> str:
    """Describe when an event takes place on one of its days."""
    starts_today = event.start.date() == day
    ends_today = event.last_day == day
    if event.all_day or not (starts_today or ends_today):
        return "All day"
    if starts_today and ends_today and event.end > event.start:
        return f"{event.start:%H:%M}–{event.end:%H:%M}"
    return f"{event.start:%H:%M}" if starts_today else f"Until {event.end:%H:%M}"


def describe_start(event: CalendarEvent, now: datetime) -> str:
    """Describe an event's start for a reminder, such as "tomorrow at 09:00"."""
    day = event.start.date()
    if day == now.date():
        text = "today"
    elif day == now.date() + timedelta(days=1):
        text = "tomorrow"
    else:
        text = format_date(day, now.date())
    return text if event.all_day else f"{text} at {event.start:%H:%M}"


def describe_sync(calendar: ExternalCalendar, today: date) -> str:
    synced = calendar.last_synced_at
    if synced:
        day = "today" if synced.date() == today else format_date(synced.date(), today)
        text = f"synced {day} at {synced:%H:%M}"
    else:
        text = "not synced yet"
    return f"{text}. {calendar.last_error}" if calendar.last_error else text


def format_period(first_day: date, last_day: date, today: date) -> str:
    if first_day == last_day:
        return format_date(first_day, today)
    # The year, if needed, is only shown once when both days are in the same one.
    first = format_date(first_day, last_day if first_day.year == last_day.year else today)
    return f"{first} – {format_date(last_day, today)}"


def format_times(start: time | None, end: time | None) -> str:
    """Describe clock-in and clock-out times, either of which can be missing."""
    if start is None and end is None:
        return "Nothing recorded"
    if start is None:
        return f"No clock-in, out {end:%H:%M}"
    if end is None:
        return f"In {start:%H:%M}, no clock-out"
    return f"{start:%H:%M}–{end:%H:%M}"


def describe_open_work(work: TrackedWork, count: int) -> str:
    return f"{count} {_OPEN_WORK_LABELS[work]}"


def describe_overlaps(
    request: PtoRequest, all_requests: Iterable[PtoRequest], today: date
) -> str:
    """Name approved time off on the same days as `request`, or return ""."""
    overlaps = [
        f"{other.member.name} ({format_period(other.first_day, other.last_day, today)})"
        for other in all_requests
        if other.id != request.id
        and other.decision == Decision.APPROVED
        and other.overlaps(request)
    ]
    return f"Already approved for these days: {', '.join(overlaps)}." if overlaps else ""
