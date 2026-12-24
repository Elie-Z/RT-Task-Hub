"""Turning events of synced calendars into coaching sessions, and keeping them up to date.

Every imported event is remembered in `event_links`, also after its card was deleted. That
is what keeps an event from being imported twice, however often a calendar is synced. The
link holds the title and day the calendar had last time. If the card still has those, it
follows the calendar; if the user changed them, the user is asked.
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from taskhub.core.coaching import CoachingSession, SessionType
from taskhub.core.models import Status
from taskhub.core.session_import import (
    DAYS_AHEAD,
    DAYS_BACK,
    MISSES_UNTIL_MISSING,
    ImportMode,
    Match,
    Review,
    ReviewKind,
    is_cancelled,
    match,
    member_named_in,
)
from taskhub.database.coaching_repository import CoachingRepository
from taskhub.database.task_repository import TaskRepository
from taskhub.database.team_repository import TeamRepository
from taskhub.database.transaction import transaction

# An event moved together with its whole series counts as the same one within this time.
_MAX_DAYS_MOVED = 6

_Key = tuple[str, str]  # the calendar's own identifier, and which date of a series


@dataclass(frozen=True)
class _Event:
    title: str
    day: date
    uid: str
    occurrence: str

    @property
    def key(self) -> _Key:
        return self.uid, self.occurrence


class SessionImport:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._tasks = TaskRepository(connection)
        self._coaching = CoachingRepository(connection)
        self._team = TeamRepository(connection)

    def run(self, calendar_id: int, today: date, *, downloaded: bool = True) -> None:
        """Bring the cards in line with the stored events of a calendar.

        `downloaded` tells whether those events are new since the last time.
        """
        with transaction(self._connection):
            calendar = self._connection.execute(
                "SELECT imports, imports_from FROM calendars WHERE id = ?", (calendar_id,)
            ).fetchone()
            if calendar is None or calendar["imports"] == ImportMode.NONE:
                return
            events = self._events(calendar_id)
            if not events:
                return  # more likely a problem with the link than an empty calendar
            mode = ImportMode(calendar["imports"])
            choices = self._choices()
            links = self._links()

            def is_wanted(event: _Event) -> bool:
                return choices.get(event.uid, match(event.title, mode) == Match.YES)

            for key in events.keys() & links.keys():
                if links[key]["calendar_id"] in (calendar_id, None):
                    self._follow(links[key], events[key], calendar_id, is_wanted(events[key]))

            first_day = max(
                date.fromisoformat(calendar["imports_from"]), today - timedelta(DAYS_BACK)
            )
            last_day = today + timedelta(DAYS_AHEAD)
            # An event with the title and date of a card belongs to it, whatever its title is
            # and however far ahead. That is how a session added to Outlook is recognized.
            own_cards = self._unlinked_cards()
            new = [
                event
                for key, event in events.items()
                if key not in links
                and (
                    (first_day <= event.day <= last_day and is_wanted(event))
                    or (_name_and_day(event) in own_cards and choices.get(event.uid, True))
                )
            ]
            gone = [
                link
                for key, link in links.items()
                if key not in events
                and link["calendar_id"] == calendar_id
                and link["task_id"]
                and date.fromisoformat(link["day"]) >= today
            ]
            for link, event in _pair_moved(gone, new):
                self._connection.execute(
                    "UPDATE event_links SET occurrence = ? WHERE uid = ? AND occurrence = ?",
                    (event.occurrence, link["uid"], link["occurrence"]),
                )
                self._follow(link, event, calendar_id, wanted=True)
                gone.remove(link)
                new.remove(event)
            for event in new:
                self._add(event, calendar_id)
            if downloaded:
                self._connection.executemany(
                    "UPDATE event_links SET misses = misses + 1 WHERE uid = ? AND occurrence = ?",
                    [(link["uid"], link["occurrence"]) for link in gone],
                )

    def linked_tasks(self) -> set[int]:
        """Return the tasks that have an event in one of the calendars."""
        rows = self._connection.execute(
            "SELECT task_id FROM event_links WHERE task_id IS NOT NULL"
        )
        return {row["task_id"] for row in rows}

    def list_reviews(self, today: date) -> list[Review]:
        """Return what the user has to decide, by date."""
        reviews = self._unclear_events(today)
        for link in self._links().values():
            task = self._tasks.get(link["task_id"]) if link["task_id"] else None
            if task is None or not task.calendar_changed:
                continue
            is_missing = link["misses"] >= MISSES_UNTIL_MISSING
            reviews.append(
                Review(
                    ReviewKind.MISSING if is_missing else ReviewKind.CHANGED,
                    task.title,
                    task.due_date,
                    link["uid"],
                    link["occurrence"],
                    task_id=task.id,
                    new_title=link["new_title"],
                    new_day=date.fromisoformat(link["new_day"]) if link["new_day"] else None,
                )
            )
        return sorted(reviews, key=lambda r: (r.day or date.max, r.title))

    def answer(self, review: Review, accepted: bool, today: date) -> None:
        """Carry out a decision.

        Accepting adds an unclear event with its whole series, takes over what the
        calendar says, or removes the card of a missing event. Declining leaves the cards
        as they are, and the same question is not asked again.
        """
        key = (review.uid, review.occurrence)
        with transaction(self._connection):
            if review.kind == ReviewKind.UNCLEAR:
                self._connection.execute(
                    "INSERT OR REPLACE INTO event_choices (uid, wanted) VALUES (?, ?)",
                    (review.uid, accepted),
                )
                if accepted:
                    self.run(review.calendar_id, today, downloaded=False)
            elif review.kind == ReviewKind.CHANGED:
                if accepted:
                    changes = {"title": review.new_title, "due_date": review.new_day}
                    self._tasks.change(
                        review.task_id, **{name: new for name, new in changes.items() if new}
                    )
                self._connection.execute(
                    """
                    UPDATE event_links
                    SET title = coalesce(new_title, title), day = coalesce(new_day, day),
                        new_title = NULL, new_day = NULL
                    WHERE uid = ? AND occurrence = ?
                    """,
                    key,
                )
            elif accepted:
                self._tasks.delete(review.task_id)
            else:
                self._connection.execute(
                    "UPDATE event_links SET kept = 1 WHERE uid = ? AND occurrence = ?", key
                )

    def _events(self, calendar_id: int) -> dict[_Key, _Event]:
        # Events stored by an earlier version have no occurrence until the next sync.
        rows = self._connection.execute(
            """
            SELECT title, starts_at, uid, occurrence FROM external_events
            WHERE calendar_id = ? AND uid <> '' AND occurrence IS NOT NULL
            ORDER BY starts_at DESC
            """,
            (calendar_id,),
        )
        events = [
            _Event(row["title"], _day(row["starts_at"]), row["uid"], row["occurrence"])
            for row in rows
        ]
        return {event.key: event for event in events if not is_cancelled(event.title)}

    def _links(self) -> dict[_Key, sqlite3.Row]:
        rows = self._connection.execute("SELECT * FROM event_links")
        return {(row["uid"], row["occurrence"]): row for row in rows}

    def _choices(self) -> dict[str, bool]:
        rows = self._connection.execute("SELECT uid, wanted FROM event_choices")
        return {row["uid"]: bool(row["wanted"]) for row in rows}

    def _add(self, event: _Event, calendar_id: int) -> None:
        """Create a card, or use the one the user already made for this session."""
        task_id = self._unlinked_cards().get(_name_and_day(event))
        if task_id is None:
            task_id = self._coaching.save(
                CoachingSession(
                    member_named_in(event.title, self._team.list_members()),
                    event.day,
                    SessionType.COACHING,
                    title=event.title,
                )
            )
        self._connection.execute(
            """
            INSERT INTO event_links (uid, occurrence, calendar_id, task_id, title, day)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (*event.key, calendar_id, task_id, event.title, event.day.isoformat()),
        )

    def _unlinked_cards(self) -> dict[tuple[str, date], int]:
        """Return the coaching tasks without an event, by title and date."""
        linked = self.linked_tasks()
        return {
            _name_and_day(session): session.task_id
            for session in self._coaching.list_all()
            if session.day and not session.is_past and session.task_id not in linked
        }

    def _follow(
        self, link: sqlite3.Row, event: _Event, calendar_id: int, wanted: bool
    ) -> None:
        """Pass on what changed in the calendar, unless the user changed the same thing.

        An event that no longer looks like a coaching session also changes nothing by itself.
        """
        task = self._tasks.get(link["task_id"]) if link["task_id"] else None
        seen = {"title": link["title"], "due_date": date.fromisoformat(link["day"])}
        now = {"title": event.title, "due_date": event.day}
        may_follow = wanted or event.title == link["title"]
        changes, to_review = {}, {}
        for name, new in now.items():
            if task is None or task.status == Status.COMPLETED or new == seen[name]:
                continue
            if getattr(task, name) == new:
                continue
            if getattr(task, name) == seen[name] and may_follow:
                changes[name] = new
            else:
                to_review[name] = new
        if changes:
            self._tasks.change(task.id, **changes)
        accepted = {name: seen[name] if name in to_review else now[name] for name in now}
        new_day = to_review.get("due_date")
        self._connection.execute(
            """
            UPDATE event_links
            SET calendar_id = ?, title = ?, day = ?, new_title = ?, new_day = ?,
                misses = 0, kept = 0
            WHERE uid = ? AND occurrence = ?
            """,
            (
                calendar_id,
                accepted["title"],
                accepted["due_date"].isoformat(),
                to_review.get("title"),
                new_day.isoformat() if new_day else None,
                *event.key,
            ),
        )

    def _unclear_events(self, today: date) -> list[Review]:
        """Return the first coming date of each event that may be a coaching session."""
        rows = self._connection.execute(
            """
            SELECT external_events.* FROM external_events
            JOIN calendars ON calendars.id = external_events.calendar_id
            WHERE imports = 'matching' AND uid <> '' AND occurrence IS NOT NULL
                AND uid NOT IN (SELECT uid FROM event_choices)
                AND uid NOT IN (SELECT uid FROM event_links)
                AND starts_at >= ? AND starts_at < ?
            ORDER BY starts_at DESC
            """,
            (today.isoformat(), (today + timedelta(DAYS_AHEAD + 1)).isoformat()),
        )
        first = {
            row["uid"]: Review(
                ReviewKind.UNCLEAR,
                row["title"],
                _day(row["starts_at"]),
                row["uid"],
                calendar_id=row["calendar_id"],
            )
            for row in rows
            if match(row["title"], ImportMode.MATCHING) == Match.ASK
        }
        return list(first.values())


def _pair_moved(
    gone: list[sqlite3.Row], new: list[_Event]
) -> list[tuple[sqlite3.Row, _Event]]:
    """Recognize sessions of a series that was moved as a whole, which gives each a new date."""
    links_of, events_of = defaultdict(list), defaultdict(list)
    for link in sorted(gone, key=lambda link: link["day"]):
        links_of[link["uid"]].append(link)
    for event in sorted(new, key=lambda event: event.day):
        events_of[event.uid].append(event)
    return [
        (link, event)
        for uid, links in links_of.items()
        for link, event in zip(links, events_of[uid], strict=False)
        if abs((event.day - date.fromisoformat(link["day"])).days) <= _MAX_DAYS_MOVED
    ]


def _name_and_day(item: _Event | CoachingSession) -> tuple[str, date]:
    return item.title.casefold(), item.day


def _day(moment: str) -> date:
    return date.fromisoformat(moment[:10])
