"""Categories and tasks that a brand-new database starts with.

This is loaded once per database, by a migration. Editing these lists does not
change databases that already exist; that requires a new migration.
"""

from typing import NamedTuple

from taskhub.core.models import Priority, Status


class StarterTask(NamedTuple):
    title: str
    category: str
    priority: Priority
    status: Status


# In display order.
STARTER_CATEGORIES = (
    "PTO & Timekeeping",
    "Coaching",
    "RT Monitoring",
    "Escalations",
    "Engagement",
    "Administration",
    "HubSpot Ticket Management",
)

STARTER_TASKS = (
    StarterTask("Review pending PTO requests", "PTO & Timekeeping", Priority.HIGH, Status.TO_DO),
    StarterTask("Plot approved PTO", "PTO & Timekeeping", Priority.HIGH, Status.IN_PROGRESS),
    StarterTask("Validate time corrections", "PTO & Timekeeping", Priority.HIGH, Status.TO_DO),
    StarterTask("Performance Check-In & Coaching", "Coaching", Priority.MEDIUM, Status.TO_DO),
    StarterTask("Review RT attendance and productivity", "RT Monitoring", Priority.HIGH, Status.TO_DO),
    StarterTask("Prepare coaching discussion notes", "Coaching", Priority.MEDIUM, Status.IN_PROGRESS),
    StarterTask("Complete coaching logs and action plans", "Coaching", Priority.HIGH, Status.TO_DO),
    StarterTask("Address client escalations", "Escalations", Priority.HIGH, Status.TO_DO),
    StarterTask("Coordinate RT engagement initiatives", "Engagement", Priority.MEDIUM, Status.TO_DO),
    StarterTask("Ad Hoc Tasks", "Administration", Priority.MEDIUM, Status.TO_DO),
    StarterTask("HubSpot Tickets", "HubSpot Ticket Management", Priority.HIGH, Status.TO_DO),
)
