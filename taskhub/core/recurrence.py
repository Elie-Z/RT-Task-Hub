"""Working out the dates on which repeating tasks come back."""

import calendar
from datetime import date, timedelta

from taskhub.core.models import Repeat


def next_occurrence(repeat: Repeat, start: date, after: date) -> date:
    """Return the first date later than `after` in a schedule beginning on `start`.

    Monthly dates are always counted from `start`, so a task due on the 31st
    falls on the last day of shorter months and then returns to the 31st.
    """
    tomorrow = after + timedelta(days=1)
    match repeat:
        case Repeat.DAILY:
            return max(start, tomorrow)
        case Repeat.WEEKDAYS:
            day = max(start, tomorrow)
            while day.weekday() >= 5:
                day += timedelta(days=1)
            return day
        case Repeat.WEEKLY:
            weeks = max(0, (after - start).days // 7 + 1)
            return start + timedelta(weeks=weeks)
        case Repeat.MONTHLY:
            months = max(0, (after.year - start.year) * 12 + after.month - start.month)
            day = _add_months(start, months)
            return day if day > after else _add_months(start, months + 1)
    raise ValueError(f"{repeat} has no next occurrence")


def current_occurrence(repeat: Repeat, start: date, first: date, today: date) -> date:
    """Return the latest occurrence up to `today`, starting from occurrence `first`.

    Dates that passed while the application was closed are skipped, so a daily
    task comes back due today rather than several days overdue.
    """
    day = first
    while (following := next_occurrence(repeat, start, day)) <= today:
        day = following
    return day


def _add_months(day: date, months: int) -> date:
    years, month_index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month_index + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
