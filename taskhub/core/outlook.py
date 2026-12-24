"""Handing an event over to Outlook without needing access to it."""

from datetime import UTC, datetime
from urllib.parse import quote, urlencode

_NEW_EVENT_PAGE = "https://outlook.office.com/calendar/0/deeplink/compose"


def new_event_link(
    title: str, start: datetime, end: datetime, all_day: bool = False
) -> str:
    """Return a link to Outlook's form for a new event, filled in and ready to save.

    Times are local, and all-day events end at the midnight after them. Only the title and
    the times are passed on, never any notes.
    """

    def to_text(moment: datetime) -> str:
        if all_day:
            return moment.date().isoformat()
        return moment.astimezone(UTC).isoformat(timespec="seconds")

    details = {
        "subject": title,
        "startdt": to_text(start),
        "enddt": to_text(end),
        "allday": str(all_day).lower(),
        "path": "/calendar/action/compose",
        "rru": "addevent",
    }
    return f"{_NEW_EVENT_PAGE}?{urlencode(details, quote_via=quote)}"
