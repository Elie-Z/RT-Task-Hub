"""Reading and writing RTs, PTO requests and time corrections."""

import sqlite3
from datetime import date, time

from taskhub.core.models import TrackedWork
from taskhub.core.team import (
    CorrectionResult,
    Decision,
    PtoRequest,
    PtoType,
    TeamMember,
    TimeCorrection,
)
from taskhub.database.names import validated_name


class TeamRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # RTs

    def list_members(self) -> list[TeamMember]:
        """Return the RTs currently on the team, by name."""
        rows = self._connection.execute(
            "SELECT id, name FROM team_members WHERE active ORDER BY name COLLATE NOCASE"
        )
        return [TeamMember(row["id"], row["name"]) for row in rows]

    def add_member(self, name: str) -> str:
        """Add an RT and return the stored name.

        Adding someone who was removed earlier brings them back with their records.
        """
        name = validated_name(name, (member.name for member in self.list_members()))
        for row in self._connection.execute("SELECT id, name FROM team_members").fetchall():
            if row["name"].casefold() == name.casefold():
                self._connection.execute(
                    "UPDATE team_members SET name = ?, active = 1 WHERE id = ?", (name, row["id"])
                )
                return name
        self._connection.execute("INSERT INTO team_members (name) VALUES (?)", (name,))
        return name

    def rename_member(self, member_id: int, name: str) -> str:
        # Removed RTs count too, because they can return under their old name.
        others = self._connection.execute(
            "SELECT name FROM team_members WHERE id <> ?", (member_id,)
        )
        name = validated_name(name, [row["name"] for row in others])
        self._connection.execute(
            "UPDATE team_members SET name = ? WHERE id = ?", (name, member_id)
        )
        return name

    def remove_member(self, member_id: int) -> None:
        """Take an RT off the team. Their existing records are kept."""
        self._connection.execute("UPDATE team_members SET active = 0 WHERE id = ?", (member_id,))

    # PTO

    def list_pto(self) -> list[PtoRequest]:
        rows = self._connection.execute(
            """
            SELECT pto_requests.*, team_members.name AS member_name
            FROM pto_requests
            JOIN team_members ON team_members.id = pto_requests.member_id
            ORDER BY first_day, pto_requests.id
            """
        )
        return [
            PtoRequest(
                member=TeamMember(row["member_id"], row["member_name"]),
                first_day=date.fromisoformat(row["first_day"]),
                last_day=date.fromisoformat(row["last_day"]),
                type=PtoType(row["type"]),
                decision=Decision(row["decision"]),
                plotted=bool(row["plotted"]),
                notes=row["notes"],
                id=row["id"],
            )
            for row in rows
        ]

    def save_pto(self, request: PtoRequest) -> None:
        """Store a new request, or replace the stored one with the same ID."""
        values = (
            request.member.id,
            request.first_day.isoformat(),
            request.last_day.isoformat(),
            request.type,
            request.decision,
            # Only approved time off can be in the schedule.
            request.plotted and request.decision == Decision.APPROVED,
            request.notes,
        )
        if request.id is None:
            self._connection.execute(
                """
                INSERT INTO pto_requests
                    (member_id, first_day, last_day, type, decision, plotted, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
        else:
            self._connection.execute(
                """
                UPDATE pto_requests
                SET member_id = ?, first_day = ?, last_day = ?, type = ?, decision = ?,
                    plotted = ?, notes = ?
                WHERE id = ?
                """,
                (*values, request.id),
            )

    def delete_pto(self, request_id: int) -> None:
        self._connection.execute("DELETE FROM pto_requests WHERE id = ?", (request_id,))

    # Time corrections

    def list_corrections(self) -> list[TimeCorrection]:
        rows = self._connection.execute(
            """
            SELECT time_corrections.*, team_members.name AS member_name
            FROM time_corrections
            JOIN team_members ON team_members.id = time_corrections.member_id
            ORDER BY day, time_corrections.id
            """
        )
        return [
            TimeCorrection(
                member=TeamMember(row["member_id"], row["member_name"]),
                day=date.fromisoformat(row["day"]),
                recorded_start=_to_time(row["recorded_start"]),
                recorded_end=_to_time(row["recorded_end"]),
                requested_start=time.fromisoformat(row["requested_start"]),
                requested_end=time.fromisoformat(row["requested_end"]),
                result=CorrectionResult(row["result"]),
                reason=row["reason"],
                id=row["id"],
            )
            for row in rows
        ]

    def save_correction(self, correction: TimeCorrection) -> None:
        """Store a new correction, or replace the stored one with the same ID."""
        values = (
            correction.member.id,
            correction.day.isoformat(),
            _to_text(correction.recorded_start),
            _to_text(correction.recorded_end),
            _to_text(correction.requested_start),
            _to_text(correction.requested_end),
            correction.result,
            correction.reason,
        )
        if correction.id is None:
            self._connection.execute(
                """
                INSERT INTO time_corrections
                    (member_id, day, recorded_start, recorded_end, requested_start,
                     requested_end, result, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
        else:
            self._connection.execute(
                """
                UPDATE time_corrections
                SET member_id = ?, day = ?, recorded_start = ?, recorded_end = ?,
                    requested_start = ?, requested_end = ?, result = ?, reason = ?
                WHERE id = ?
                """,
                (*values, correction.id),
            )

    def delete_correction(self, correction_id: int) -> None:
        self._connection.execute("DELETE FROM time_corrections WHERE id = ?", (correction_id,))

    # Open work

    def count_open_work(self) -> dict[TrackedWork, int]:
        requests = self.list_pto()
        return {
            TrackedWork.PTO_REVIEW: sum(r.decision == Decision.PENDING for r in requests),
            TrackedWork.PTO_PLOTTING: sum(r.needs_plotting for r in requests),
            TrackedWork.TIME_CORRECTIONS: sum(
                c.result == CorrectionResult.TO_VALIDATE for c in self.list_corrections()
            ),
        }


def _to_text(moment: time | None) -> str | None:
    return moment.isoformat(timespec="minutes") if moment is not None else None


def _to_time(text: str | None) -> time | None:
    return time.fromisoformat(text) if text else None
