"""Figures shown on the dashboard."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from taskhub.core.models import Status, Task


@dataclass(frozen=True)
class Summary:
    total: int
    in_progress: int
    completed: int
    overdue: int

    @property
    def percent_complete(self) -> int:
        # Rounded down, so 100% only ever means that everything is done.
        return self.completed * 100 // self.total if self.total else 0


def summarize(tasks: Iterable[Task], today: date) -> Summary:
    tasks = list(tasks)
    return Summary(
        total=len(tasks),
        in_progress=sum(task.status == Status.IN_PROGRESS for task in tasks),
        completed=sum(task.status == Status.COMPLETED for task in tasks),
        overdue=sum(task.is_overdue(today) for task in tasks),
    )
