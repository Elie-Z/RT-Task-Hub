"""Choosing which tasks to show."""

from dataclasses import dataclass

from taskhub.core.models import Priority, Task


@dataclass(frozen=True)
class TaskFilter:
    """Conditions a task must meet. The defaults match every task."""

    text: str = ""
    category: str | None = None
    priority: Priority | None = None

    @property
    def is_active(self) -> bool:
        return bool(self.text.strip() or self.category or self.priority)

    def matches(self, task: Task) -> bool:
        """Every search word must appear in the title, client or notes, in any order."""
        searchable = f"{task.full_title}\n{task.notes or ''}".casefold()
        return (
            all(word in searchable for word in self.text.casefold().split())
            and self.category in (None, task.category)
            and self.priority in (None, task.priority)
        )
