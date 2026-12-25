"""Calendar events and the calendars they come from.

Event times are local wall-clock times without a time zone, so an event entered
for 9:00 is always shown at 9:00.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from taskhub.core.session_import import ImportMode

# All-day events have no start time, so their reminders count back from here.
ALL_DAY_REMINDER_TIME = time(9)

# Very short events can still be announced this long after they start.
REMINDER_GRACE = timedelta(minutes=10)

# How many meetings a day has room for. Further ones are shown too.
MEETING_SLOTS = 5


@dataclass(frozen=True)
class CalendarEvent:
    """An event on the calendar. `end` is exclusive: all-day events end at midnight."""

    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    notes: str | None = None
    location: str | None = None
    reminder_minutes: int | None = None  # how long before the start; None means no reminder
    id: int | None = None  # only for events created in this application
    calendar: str | None = None  # name of the outside calendar it was synced from
    uid: str | None = None  # the outside calendar's own identifier
    occurrence: str = ""  # which date of a repeating outside event it is
    task_id: int | None = None  # the task that was made from it
    done: bool = False  # only for events created in this application

    @property
    def is_editable(self) -> bool:
        return self.id is not None

    @property
    def last_day(self) -> date:
        """The last day on which the event takes place."""
        if self.end > self.start:
            return (self.end - timedelta(microseconds=1)).date()
        return self.start.date()

    def occurs_on(self, day: date) -> bool:
        return self.start.date() <= day <= self.last_day

    def is_meeting_on(self, day: date) -> bool:
        """Whether it takes up one of the day's meeting slots."""
        return not self.all_day and self.start.date() == day

    def reminder_time(self) -> datetime | None:
        if self.reminder_minutes is None:
            return None
        start = self.start
        if self.all_day:
            start = datetime.combine(start.date(), ALL_DAY_REMINDER_TIME)
        return start - timedelta(minutes=self.reminder_minutes)

    def needs_reminder(self, now: datetime) -> bool:
        """Whether the reminder time has come and the event is not over yet."""
        reminder_time = self.reminder_time()
        if reminder_time is None or now < reminder_time:
            return False
        return now < max(self.end, self.start + REMINDER_GRACE)


@dataclass(frozen=True)
class ExternalCalendar:
    """An outside calendar that is synced into this application."""

    id: int
    name: str
    url: str
    reminder_minutes: int | None
    last_synced_at: datetime | None  # local time of the last successful sync
    last_error: str | None  # why the latest sync failed, if it did
    imports: ImportMode = ImportMode.NONE  # which events become coaching sessions


def start_of_week(day: date, first_weekday: int) -> date:
    """Return the first day of the week containing `day`. Monday is weekday 0."""
    return day - timedelta(days=(day.weekday() - first_weekday) % 7)
