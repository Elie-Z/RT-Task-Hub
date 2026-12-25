"""Reading and writing engagement activities."""

import sqlite3
from collections import defaultdict
from datetime import date

from taskhub.core.engagement import Activity, Participant, Participation
from taskhub.core.team import TeamMember
from taskhub.database.transaction import transaction


class EngagementRepository:
    """An open activity is for whoever is on the team now. A finished one keeps its RTs."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_all(self) -> list[Activity]:
        """Return every activity, the earliest first."""
        team = [
            TeamMember(row["id"], row["name"])
            for row in self._connection.execute("SELECT id, name FROM team_members WHERE active")
        ]
        stored: defaultdict[int, list[Participant]] = defaultdict(list)
        for row in self._connection.execute(
            """
            SELECT activity_id, member_id, name, status
            FROM activity_participants JOIN team_members ON team_members.id = member_id
            """
        ):
            member = TeamMember(row["member_id"], row["name"])
            stored[row["activity_id"]].append(Participant(member, Participation(row["status"])))
        return [
            Activity(
                name=row["name"],
                day=date.fromisoformat(row["day"]),
                instructions=row["instructions"],
                link=row["link"],
                follow_up_on=(
                    date.fromisoformat(row["follow_up_on"]) if row["follow_up_on"] else None
                ),
                finished=bool(row["finished"]),
                participants=_participants(stored[row["id"]], team, bool(row["finished"])),
                id=row["id"],
            )
            for row in self._connection.execute("SELECT * FROM activities ORDER BY day, id")
        ]

    def save(self, activity: Activity) -> int:
        """Store a new activity, or replace the stored one with the same ID. Return its ID.

        The participants are not taken from `activity`; `set_status` changes them.
        """
        values = (
            activity.name.strip(),
            activity.day.isoformat(),
            activity.instructions,
            activity.link,
            activity.follow_up_on.isoformat() if activity.follow_up_on else None,
            activity.finished,
        )
        with transaction(self._connection):
            if activity.id is None:
                return self._connection.execute(
                    """
                    INSERT INTO activities
                        (name, day, instructions, link, follow_up_on, finished)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    values,
                ).lastrowid
            if activity.finished:
                # From now on, changes to the team no longer change who it was for.
                self._store_participants(activity.id)
            self._connection.execute(
                """
                UPDATE activities
                SET name = ?, day = ?, instructions = ?, link = ?, follow_up_on = ?, finished = ?
                WHERE id = ?
                """,
                (*values, activity.id),
            )
        return activity.id

    def delete(self, activity_id: int) -> None:
        self._connection.execute("DELETE FROM activities WHERE id = ?", (activity_id,))

    def set_status(self, activity_id: int, member_id: int, status: Participation) -> None:
        self._connection.execute(
            """
            INSERT INTO activity_participants (activity_id, member_id, status) VALUES (?, ?, ?)
            ON CONFLICT (activity_id, member_id) DO UPDATE SET status = excluded.status
            """,
            (activity_id, member_id, status),
        )

    def mark_all_sent(self, activity_id: int) -> None:
        """Record that everyone who was not contacted yet now has the instructions."""
        with transaction(self._connection):
            for participant in self._get(activity_id).participants:
                if participant.status == Participation.NOT_CONTACTED:
                    self.set_status(activity_id, participant.id, Participation.SENT)

    def _get(self, activity_id: int) -> Activity:
        return next(a for a in self.list_all() if a.id == activity_id)

    def _store_participants(self, activity_id: int) -> None:
        activity = self._get(activity_id)
        if activity.finished:
            return
        self._connection.execute(
            "DELETE FROM activity_participants WHERE activity_id = ?", (activity_id,)
        )
        for participant in activity.participants:
            self.set_status(activity_id, participant.id, participant.status)


def _participants(
    stored: list[Participant], team: list[TeamMember], finished: bool
) -> tuple[Participant, ...]:
    if not finished:
        on_team = {member.id for member in team}
        known = {participant.id for participant in stored}
        # There is no need to wait for an answer from someone who left the team.
        stored = [p for p in stored if p.id in on_team or not p.is_waiting]
        stored += [Participant(member) for member in team if member.id not in known]
    return tuple(sorted(stored, key=lambda p: (p.member.name.casefold(), p.id)))
