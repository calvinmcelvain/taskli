"""Completion and overdue statistics over items."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from .daily_counts import DailyCounts
from .items import TaskliItem
from .query import Filter, due_to_criteria

__all__ = [
    "TREND_DAYS",
    "Row",
    "Stats",
    "build_stats",
    "by_day",
    "count_open_overdue",
    "count_overdue",
    "done_between",
    "sparkline",
]

# (list_name, item, trashed).
type Row = tuple[str, TaskliItem, bool]

# the most days of the trend that are drawn.
TREND_DAYS = 60


@dataclass(frozen=True)
class Stats:
    total: int
    per_list: list[tuple[str, int]]
    per_tag: list[tuple[str, int]]
    current_streak: int
    longest_streak: int
    # completions per week over the window.
    velocity: float
    late: int
    overdue: int
    # (day, overdue, open_count).
    trend: list[tuple[date, int, int]]


def done_between(rows: Iterable[Row], start: date, today: date) -> list[Row]:
    """Return the rows completed from ``start`` to ``today``, newest first."""

    done = [
        (row[1].completed_at, row)
        for row in rows
        if row[1].done
        and row[1].completed_at is not None
        and start <= row[1].completed_at.date() <= today
    ]
    done.sort(key=lambda pair: pair[0], reverse=True)

    return [row for _, row in done]


def by_day(rows: Iterable[Row]) -> list[tuple[date, list[Row]]]:
    """Group done rows by the day they were completed, keeping their order."""

    days: dict[date, list[Row]] = {}
    for row in rows:
        completed = row[1].completed_at
        assert completed is not None  # only completed rows are grouped.
        days.setdefault(completed.date(), []).append(row)

    return list(days.items())


def count_overdue(started: Iterable[TaskliItem]) -> int:
    """Count the overdue items among already flattened, started ones."""

    overdue_filter = Filter(due_to_criteria("overdue"))

    return sum(overdue_filter.matches(item) for item in started)


def count_open_overdue(
    items: Iterable[TaskliItem], started: Iterable[TaskliItem]
) -> tuple[int, int]:
    """Count the overdue and open items, both inputs already flattened.

    Returns
    -------
    tuple[int, int]
        The overdue count among ``started``, then the not-done count among
        ``items``.
    """

    return count_overdue(started), sum(not item.done for item in items)


def _ranked(names: Iterable[str]) -> list[tuple[str, int]]:
    """Count names, the most frequent first and ties by name."""

    return sorted(Counter(names).items(), key=lambda p: (-p[1], p[0]))


def _streaks(days: set[date], today: date) -> tuple[int, int]:
    """Return the current and longest runs of consecutive days."""

    longest = run = 0
    previous: date | None = None
    for day in sorted(days):
        follows = previous is not None and (day - previous).days == 1
        run = run + 1 if follows else 1
        longest = max(longest, run)
        previous = day

    # a day with nothing done yet doesn't end the streak until it is over.
    cursor = today if today in days else today - timedelta(days=1)
    current = 0
    while cursor in days:
        current += 1
        cursor -= timedelta(days=1)

    return current, longest


def _trend(
    history: DailyCounts, start: date, today: date
) -> list[tuple[date, int, int]]:
    """Return each day's counts, carrying the last recorded ones forward."""

    before = max((day for day in history.days if day < start), default=None)
    count = None if before is None else history.days[before]
    trend = []
    for offset in range((today - start).days + 1):
        day = start + timedelta(days=offset)
        count = history.days.get(day, count)
        if count is not None:
            trend.append((day, count.overdue, count.open_count))

    return trend


def build_stats(
    rows: Iterable[Row],
    history: DailyCounts,
    *,
    start: date,
    today: date,
    overdue: int,
) -> Stats:
    """Summarize completions from ``start`` to ``today``.

    Parameters
    ----------
    rows : Iterable[Row]
        Every item; streaks look past the window.
    history : DailyCounts
        The recorded daily counts the trend is drawn from.
    start : date
        The window's first day.
    today : date
        The window's last day.
    overdue : int
        The current overdue count.

    Returns
    -------
    Stats
        The summary.
    """

    rows = list(rows)
    window = done_between(rows, start, today)
    completed_days = {
        item.completed_at.date()
        for _, item, _ in done_between(rows, date.min, today)
        if item.completed_at is not None
    }
    current, longest = _streaks(completed_days, today)

    return Stats(
        total=len(window),
        per_list=_ranked(name for name, _, _ in window),
        per_tag=_ranked(tag for _, item, _ in window for tag in item.tags),
        current_streak=current,
        longest_streak=longest,
        velocity=len(window) * 7 / ((today - start).days + 1),
        late=sum(
            item.completed_at is not None
            and item.due_date is not None
            and item.completed_at.date() > item.due_date.date()
            for _, item, _ in window
        ),
        overdue=overdue,
        trend=_trend(history, start, today),
    )


def sparkline(values: list[int]) -> str:
    """Draw values as block characters, scaled from zero to the largest."""

    blocks = "▁▂▃▄▅▆▇█"
    top = max(values, default=0)
    if top == 0:
        return blocks[0] * len(values)

    return "".join(
        blocks[round(value * (len(blocks) - 1) / top)] for value in values
    )
