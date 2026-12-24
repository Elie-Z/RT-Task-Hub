"""A message a database upgrade leaves for the user, shown once at the next start."""

import sqlite3


def read_notice(connection: sqlite3.Connection) -> str | None:
    row = connection.execute("SELECT text FROM startup_notice").fetchone()
    return row["text"] if row else None


def clear_notice(connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM startup_notice")
