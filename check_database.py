"""Developer utility: print what is stored in the task database.

Opens the database exactly as the application does, so it creates and fills
the database if it does not exist yet, and upgrades an older one. It changes
nothing else.
"""

from contextlib import closing

from taskhub.config import database_path
from taskhub.database.category_repository import CategoryRepository
from taskhub.database.connection import open_database
from taskhub.database.migrations import schema_version
from taskhub.database.task_repository import TaskRepository


def main() -> None:
    path = database_path()
    with closing(open_database(path)) as connection:
        tasks = TaskRepository(connection).list_tasks()
        categories = CategoryRepository(connection).list_names()
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]

        print(f"Database:       {path}")
        print(f"Schema version: {schema_version(connection)}")
        print(f"Integrity:      {integrity}")
        print(f"Categories:     {len(categories)}")
        print(f"Tasks:          {len(tasks)}\n")
        for task in tasks:
            print(
                f"{task.id:>4}  {task.title:<40} {task.category:<26} "
                f"{task.priority:<7} {task.status:<12} {task.repeat}"
            )


if __name__ == "__main__":
    main()
