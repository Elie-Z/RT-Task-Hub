"""Reading a calendar from its private iCalendar (.ics) link."""

import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta

import icalendar
import recurring_ical_events

from taskhub.core.events import CalendarEvent

_TIMEOUT_SECONDS = 20
_MAX_BYTES = 20 * 1024 * 1024

# Repeating events can go on forever, so only this range is stored.
_DAYS_BACK = 60
_DAYS_AHEAD = 365


class FeedError(Exception):
    """The calendar could not be read. The message is user-friendly."""


def normalize_url(url: str) -> str:
    """Return a usable link, or raise FeedError if it is not a secure web link."""
    url = url.strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://") :]
    if not url.lower().startswith("https://") or len(url) <= len("https://"):
        raise FeedError("Enter a calendar link that starts with https:// or webcal://")
    return url


def fetch_events(url: str, today: date) -> list[CalendarEvent]:
    """Download a calendar and return its events around `today`."""
    return parse_events(_download(url), today)


def _download(url: str) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT_SECONDS) as response:
            content = response.read(_MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403, 404, 410):
            raise FeedError("The link no longer works or is not shared.") from error
        raise FeedError(f"The calendar service returned an error ({error.code}).") from error
    except (OSError, ValueError) as error:
        raise FeedError("Could not reach the calendar. Check the internet connection.") from error
    if len(content) > _MAX_BYTES:
        raise FeedError("This calendar is too large to sync.")
    return content


def parse_events(content: bytes, today: date) -> list[CalendarEvent]:
    """Read iCalendar data, turning repeating events into individual ones."""
    first_day = today - timedelta(days=_DAYS_BACK)
    last_day = today + timedelta(days=_DAYS_AHEAD)
    try:
        calendar = icalendar.Calendar.from_ical(content)
        # Skipping bad entries means one broken event does not hide all others.
        occurrences = recurring_ical_events.of(calendar, skip_bad_series=True).between(
            first_day, last_day
        )
    except Exception as error:  # the parsers raise many types on malformed data
        raise FeedError("The link does not lead to a calendar in iCal format.") from error
    repeating = {
        str(event.get("UID", ""))
        for event in calendar.walk("VEVENT")
        if any(name in event for name in ("RRULE", "RDATE", "RECURRENCE-ID"))
    }
    return [
        _to_event(occurrence, str(occurrence.get("UID", "")) in repeating)
        for occurrence in occurrences
        if str(occurrence.get("STATUS", "")).upper() != "CANCELLED"
    ]


def _to_event(occurrence: icalendar.Event, is_repeating: bool) -> CalendarEvent:
    start = _to_local(occurrence.start)
    return CalendarEvent(
        title=str(occurrence.get("SUMMARY", "")).strip() or "(No title)",
        start=start,
        end=max(start, _to_local(occurrence.end)),
        all_day=not isinstance(occurrence.start, datetime),
        location=str(occurrence.get("LOCATION", "")).strip() or None,
        uid=str(occurrence.get("UID", "")),
        occurrence=_original_date(occurrence) if is_repeating else "",
    )


def _original_date(occurrence: icalendar.Event) -> str:
    """The date a series has for this occurrence, which stays the same if it is moved."""
    original = occurrence.get("RECURRENCE-ID")
    return _to_local(original.dt if original else occurrence.start).date().isoformat()


def _to_local(moment: date | datetime) -> datetime:
    """Convert to this computer's local time, without a time zone."""
    if not isinstance(moment, datetime):
        return datetime.combine(moment, time())
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment.replace(microsecond=0)
