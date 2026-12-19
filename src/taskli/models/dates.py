"""Parsing for dates, agenda windows, and recurrence rules."""

import calendar
import re
from datetime import date, datetime, timedelta

from .. import clock
from ..exceptions import InvalidModifierValueError
from .attributes import is_clear_token

__all__ = [
    "MAX_AGENDA_DAYS",
    "MAX_RECURRENCE_DAYS",
    "format_date",
    "log_start",
    "midnight",
    "next_due",
    "parse_agenda_window",
    "parse_due_date",
    "parse_log_window",
    "parse_recurrence",
]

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

# the --every units that work without a count, and their length in days.
INTERVAL_DAYS = {"day": 1, "week": 7}

# the cap keeps date math from overflowing.
MAX_AGENDA_DAYS = 36500
MAX_RECURRENCE_DAYS = 36500


def midnight(value: date) -> datetime:
    """Return midnight of ``value``'s day; a datetime's time is dropped."""

    return datetime(value.year, value.month, value.day)


def format_date(value: date) -> str:
    """Return ``value`` in the MM-DD-YYYY form ``parse_due_date`` reads."""

    return value.strftime("%m-%d-%Y")


def _next_occurrence(month: int, day: int) -> date | None:
    """Return the first ``month``/``day`` on or after today, if any."""

    current = clock.today()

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

    current = clock.today()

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
    """Parse a due-date value to a midnight datetime, or None to clear it."""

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


def _interval(text: str) -> tuple[int, str] | None:
    """Return the (count, unit) of an in-range interval rule, else None."""

    if text in INTERVAL_DAYS:
        return 1, text

    match = re.fullmatch(r"(\d+)\s+(day|week)s?", text)
    if match is None:
        return None

    # int() raises ValueError past python's digit limit.
    try:
        count = int(match.group(1))
    except ValueError:
        return None
    unit = match.group(2)
    if not 0 < count * INTERVAL_DAYS[unit] <= MAX_RECURRENCE_DAYS:
        return None

    return count, unit


def parse_recurrence(raw: str) -> str | None:
    """Parse a recurrence rule to its stored form, or None to clear it."""

    if is_clear_token(raw):
        return None

    text = raw.strip().casefold()
    if text in WEEKDAY_INDEX:
        index = WEEKDAY_INDEX[text]
        return next(
            name
            for name, value in WEEKDAY_INDEX.items()
            if value == index and len(name) > 3
        )

    interval = _interval(text)
    if interval is None:
        raise InvalidModifierValueError(
            "recurrence must be one of: day, week, a weekday name "
            "(e.g. monday), N days, or N weeks (up to "
            f"{MAX_RECURRENCE_DAYS} days)."
        )

    count, unit = interval
    if count == 1:
        return unit

    return f"{count} {unit}s"


def next_due(rule: str, due: date | None) -> date:
    """Return the rule's first date after both ``due`` and today."""

    today = clock.today()
    floor = max(due, today) if due is not None else today

    try:
        if rule in WEEKDAY_INDEX:
            gap = (WEEKDAY_INDEX[rule] - floor.weekday()) % 7 or 7
            return floor + timedelta(days=gap)

        interval = _interval(rule)
        if interval is None:
            raise InvalidModifierValueError(
                f"'{rule}' is not a recurrence rule."
            )
        count, unit = interval
        step = count * INTERVAL_DAYS[unit]
        start = due if due is not None else today
        periods = (floor - start).days // step + 1

        return start + timedelta(days=periods * step)
    except OverflowError as error:
        raise InvalidModifierValueError(
            "the next date is past the last date supported."
        ) from error


def parse_agenda_window(raw: str) -> str:
    """Validate and normalize an agenda window token."""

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


def parse_log_window(raw: str) -> str:
    """Validate and normalize a log window token."""

    keyword = raw.strip().casefold()
    if keyword in {"today", "week", "month"}:
        return keyword
    if keyword.isdecimal():
        # int() raises ValueError past python's digit limit.
        try:
            if 0 < int(keyword) <= MAX_AGENDA_DAYS:
                return keyword
        except ValueError:
            pass

    raise InvalidModifierValueError(
        "log window must be one of: today, week, month, or N "
        f"(days, up to {MAX_AGENDA_DAYS})."
    )


def log_start(window: str) -> date:
    """Return the first day of a log window, which ends with today."""

    keyword = parse_log_window(window)
    named = {"today": 1, "week": 7, "month": 30}
    days = named[keyword] if keyword in named else int(keyword)

    return clock.today() - timedelta(days=days - 1)
