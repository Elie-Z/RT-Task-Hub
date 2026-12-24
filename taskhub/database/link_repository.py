"""Reading and writing important links."""

import sqlite3
from datetime import UTC, datetime

from taskhub.core.links import SavedLink


class LinkRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_categories(self) -> list[str]:
        rows = self._connection.execute("SELECT name FROM link_categories ORDER BY sort_order")
        return [row["name"] for row in rows]

    def list_all(self) -> list[SavedLink]:
        """Return every link in alphabetical order."""
        rows = self._connection.execute(
            """
            SELECT links.*, link_categories.name AS category
            FROM links JOIN link_categories ON link_categories.id = links.category_id
            """
        )
        links = [
            SavedLink(
                title=row["title"],
                url=row["url"],
                category=row["category"],
                notes=row["notes"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
                id=row["id"],
            )
            for row in rows
        ]
        return sorted(links, key=lambda link: (link.title.casefold(), link.id))

    def save(self, link: SavedLink) -> None:
        """Store a new link, or replace the stored one with the same ID."""
        now = datetime.now(UTC).isoformat()
        values = (link.title.strip(), link.url, link.category, link.notes, now)
        if link.id is None:
            self._connection.execute(
                """
                INSERT INTO links (title, url, category_id, notes, updated_at, created_at)
                VALUES (?, ?, (SELECT id FROM link_categories WHERE name = ?), ?, ?, ?)
                """,
                (*values, now),
            )
        else:
            self._connection.execute(
                """
                UPDATE links
                SET title = ?, url = ?,
                    category_id = (SELECT id FROM link_categories WHERE name = ?),
                    notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (*values, link.id),
            )

    def delete(self, link_id: int) -> None:
        self._connection.execute("DELETE FROM links WHERE id = ?", (link_id,))
