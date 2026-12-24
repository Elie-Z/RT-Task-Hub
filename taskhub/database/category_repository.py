"""Reading and writing task categories."""

import sqlite3

from taskhub.core.models import Section
from taskhub.database.names import validated_name


class CategoryRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def list_names(self) -> list[str]:
        rows = self._connection.execute("SELECT name FROM categories ORDER BY sort_order, id")
        return [row["name"] for row in rows]

    def sections(self) -> dict[str, Section]:
        """Return which categories have a page of their own."""
        rows = self._connection.execute("SELECT name, section FROM categories WHERE section <> ''")
        return {row["name"]: Section(row["section"]) for row in rows}

    def name_for(self, section: Section) -> str:
        """Return the category shown on a page. It exists even if it was renamed."""
        return next(name for name, each in self.sections().items() if each == section)

    def add(self, name: str) -> str:
        """Store a new category at the end of the list and return its name."""
        name = validated_name(name, self.list_names())
        self._connection.execute(
            """
            INSERT INTO categories (name, sort_order)
            VALUES (?, (SELECT coalesce(max(sort_order), 0) + 1 FROM categories))
            """,
            (name,),
        )
        return name

    def rename(self, current_name: str, new_name: str) -> str:
        """Rename a category. Its tasks follow, because they refer to it by ID."""
        others = [name for name in self.list_names() if name != current_name]
        new_name = validated_name(new_name, others)
        self._connection.execute(
            "UPDATE categories SET name = ? WHERE name = ?", (new_name, current_name)
        )
        return new_name
