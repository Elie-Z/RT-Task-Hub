"""Checking names that must be unique, such as those of categories and RTs."""

from collections.abc import Iterable


class InvalidNameError(Exception):
    """The name is blank or already in use. The message is user-friendly."""


def validated_name(name: str, existing: Iterable[str]) -> str:
    """Return the name without surrounding spaces, or raise InvalidNameError."""
    name = name.strip()
    if not name:
        raise InvalidNameError("Enter a name.")
    if name.casefold() in (other.casefold() for other in existing):
        raise InvalidNameError(f"“{name}” is already in the list.")
    return name
