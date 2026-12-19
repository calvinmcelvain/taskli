"""Completion statistics."""

from datetime import date

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from ...models.dates import format_date
from ...models.lists import TaskliList
from ...models.stats import TREND_DAYS, Stats, sparkline
from .cells import span
from .console import print_out


def _summary(stats: Stats) -> Table:
    """Build the headline numbers as label and value pairs."""

    table = Table.grid(padding=(0, 2))
    table.add_column()
    table.add_column(justify="right")
    for name, value in (
        ("completed", str(stats.total)),
        ("per week", f"{stats.velocity:.1f}"),
        ("completed late", str(stats.late)),
        ("overdue now", str(stats.overdue)),
        ("current streak (days)", str(stats.current_streak)),
        ("longest streak (days)", str(stats.longest_streak)),
    ):
        table.add_row(name, value)

    return table


def _count_table(header: str, counts: list[tuple[str, int]]) -> Table:
    """Build a table of completions per name."""

    table = Table()
    table.add_column(header)
    table.add_column("Done", justify="right")
    for name, count in counts:
        table.add_row(Text(name), str(count))

    return table


def _trend(trend: list[tuple[date, int, int]]) -> Group:
    """Build the overdue and open sparklines over the latest days."""

    recent = trend[-TREND_DAYS:]
    table = Table.grid(padding=(0, 2))
    table.add_column()
    table.add_column()
    table.add_column(justify="right")
    for name, values in (
        ("overdue", [overdue for _, overdue, _ in recent]),
        ("open", [open_count for _, _, open_count in recent]),
    ):
        table.add_row(name, sparkline(values), str(values[-1]))

    since = format_date(recent[0][0])

    return Group(span(f"trend since {since}", "bold"), table)


def build_stats(stats: Stats, delimiter: str = ".") -> RenderableType:
    """Build the summary, the per-list and per-tag counts, and the trend."""

    parts: list[RenderableType] = [_summary(stats)]
    if stats.per_list:
        per_list = [
            (TaskliList(name=name).display_name(delimiter), count)
            for name, count in stats.per_list
        ]
        parts.append(_count_table("List", per_list))
    if stats.per_tag:
        parts.append(_count_table("Tag", stats.per_tag))
    if stats.trend:
        parts.append(_trend(stats.trend))

    return Group(*parts)


def render_stats(stats: Stats, delimiter: str = ".") -> None:
    """Print completion statistics."""

    print_out(build_stats(stats, delimiter))

    return None
