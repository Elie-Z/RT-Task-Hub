"""Opening the database."""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from taskhub.database.migrations import MIGRATIONS, migrate, schema_version


def open_database(path: Path) -> sqlite3.Connection:
    """Open the database, creating it if missing and applying pending migrations.

    An existing file is never deleted or replaced. If it cannot be opened or
    upgraded, an exception is raised and the file is left as it was. A copy is
    saved next to it before any upgrade.
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    # isolation_level=None turns off sqlite3's implicit transactions, so the
    # only transactions are the ones opened explicitly.
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        if 0 < schema_version(connection) < len(MIGRATIONS):
            _back_up(connection, path)
        migrate(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def _back_up(connection: sqlite3.Connection, path: Path) -> None:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    version = schema_version(connection)
    backup_path = path.with_name(f"{path.stem}-backup-v{version}-{timestamp}{path.suffix}")
    with closing(sqlite3.connect(backup_path)) as backup:
        connection.backup(backup)
