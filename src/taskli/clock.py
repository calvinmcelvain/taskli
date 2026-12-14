"""The current time, read in one place so tests can freeze it."""

from datetime import date, datetime

__all__ = ["now", "today"]


def now() -> datetime:
    """Return the current local time."""

    return datetime.now()


def today() -> date:
    """Return the current calendar day."""

    return now().date()
