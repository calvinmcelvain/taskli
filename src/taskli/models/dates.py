"""Due-date modifier value parsing."""

import calendar
import re
from datetime import date, datetime, timedelta

from ..exceptions import InvalidModifierValueError
from .attributes import is_clear_token

__all__ = ["MAX_AGENDA_DAYS", "parse_agenda_window", "parse_due_date", "today"]

# both the full and 3-letter forms, keyed to date.weekday() (mon=0).
WEEKDAY_INDEX = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

# both the full and 3-letter forms, keyed to date.month (jan=1).
MONTH_INDEX = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}

# discrete keyword tokens for --due, used by the shell completer.
DUE_DATE_KEYWORDS = ("today", "tomorrow", "next-week", "eow", "eom")

# the cap keeps date math from overflowing.
MAX_AGENDA_DAYS = 36500


def today() -> date:
    """Return the current calendar day.

    A thin seam over ``datetime.now`` so tests can pin "now".

    Returns
    -------
    date
        The local date at the moment of the call.
    """

    return datetime.now().date()


def midnight(value: date) -> datetime:
    """Return ``value`` as a datetime at that calendar day's midnight.

    Parameters
    ----------
    value : date
        The calendar day to normalize (a ``datetime`` is also accepted;
        its time component is dropped).

    Returns
    -------
    datetime
        ``value`` with hour, minute, second, and microsecond zeroed.
    """

    return datetime(value.year, value.month, value.day)


def _next_occurrence(month: int, day: int) -> date | None:
    """Return the first ``month``/``day`` on or after today, if any."""

    current = today()

    # feb 29 can be eight years away, since 2100 is not a leap year.
    for year in range(current.year, current.year + 9):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= current:
            return candidate

    return None


def _resolve_day(keyword: str) -> date | None:
    """Return the day a casefolded keyword or relative form names."""

    current = today()

    if keyword == "today":
        return current
    if keyword == "tomorrow":
        return current + timedelta(days=1)
    if keyword == "eow":
        delta = (WEEKDAY_INDEX["friday"] - current.weekday()) % 7
        return current + timedelta(days=delta)
    if keyword == "eom":
        _, last_day = calendar.monthrange(current.year, current.month)
        return current.replace(day=last_day)

    if keyword in WEEKDAY_INDEX:
        delta = (WEEKDAY_INDEX[keyword] - current.weekday()) % 7
        # a named weekday that is today resolves to the following week.
        if delta == 0:
            delta = 7

        return current + timedelta(days=delta)

    upcoming = re.fullmatch(r"next[\s-]+(\w+)", keyword)
    if upcoming is not None:
        name = upcoming.group(1)
        if name == "week":
            return current + timedelta(days=7)
        if name in WEEKDAY_INDEX:
            # counted from the monday that starts the next week.
            delta = 7 - current.weekday() + WEEKDAY_INDEX[name]
            return current + timedelta(days=delta)

    relative = re.fullmatch(r"(?:in\s+)?(\d+)\s+(days?|weeks?)", keyword)
    if relative is not None:
        span = 7 if relative.group(2).startswith("week") else 1
        # int() raises ValueError past python's digit limit.
        try:
            count = int(relative.group(1))
            if count > 0:
                return current + timedelta(days=count * span)
        except (OverflowError, ValueError):
            return None

    named = re.fullmatch(r"(\w+)\s+(\d{1,2})", keyword)
    if named is not None and named.group(1) in MONTH_INDEX:
        return _next_occurrence(
            MONTH_INDEX[named.group(1)], int(named.group(2))
        )

    numeric = re.fullmatch(r"(\d{1,2})-(\d{1,2})", keyword)
    if numeric is not None:
        return _next_occurrence(int(numeric.group(1)), int(numeric.group(2)))

    return None


def parse_due_date(raw: str) -> datetime | None:
    """Parse a due-date modifier value to a midnight datetime.

    Parameters
    ----------
    raw : str
        The user-supplied value, e.g. ``"tomorrow"``, ``"in 3 days"``,
        ``"eow"``, ``"next fri"``, ``"dec 20"``, or ``"04-15-2026"``;
        ``""`` or ``"none"`` means clear the date.

    Returns
    -------
    datetime | None
        The resolved calendar day at midnight (no time component), or
        ``None`` when ``raw`` is a clear token.
    """

    if is_clear_token(raw):
        return None

    text = raw.strip()
    day = _resolve_day(text.casefold())
    if day is not None:
        return midnight(day)

    try:
        explicit = datetime.strptime(text, "%m-%d-%Y")
    except ValueError as error:
        raise InvalidModifierValueError(
            "date must be one of: today, tomorrow, next-week, eow, "
            "eom, N days, N weeks (or in N days), a weekday name "
            "(e.g. monday, next fri), a month and day (e.g. dec 20, "
            "12-20), or MM-DD-YYYY"
        ) from error

    return midnight(explicit)


def parse_agenda_window(raw: str) -> str:
    """Validate and normalize an agenda window token.

    Parameters
    ----------
    raw : str
        The user-supplied value, e.g. ``"today"``, ``"week"``,
        ``"overdue"``, or a number of days from 1 to `MAX_AGENDA_DAYS`
        as a string.

    Returns
    -------
    str
        The normalized token: ``"today"``, ``"week"``, ``"overdue"``,
        or the digit string unchanged.
    """

    keyword = raw.strip().casefold()
    if keyword in {"today", "week", "overdue"}:
        return keyword
    if keyword.isdecimal():
        # int() raises ValueError past python's digit limit.
        try:
            if 0 < int(keyword) <= MAX_AGENDA_DAYS:
                return keyword
        except ValueError:
            pass

    raise InvalidModifierValueError(
        "agenda window must be one of: today, week, overdue, or N "
        f"(days, up to {MAX_AGENDA_DAYS})."
    )
