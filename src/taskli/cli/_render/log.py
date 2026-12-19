"""The done log."""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from ...models.dates import format_date
from ...models.lists import TaskliList
from ...models.stats import Row, by_day
from .cells import span, task_cell
from .console import print_out


def _day_table(rows: list[Row], delimiter: str) -> Table:
    """Build the table of one day's completions."""

    table = Table()
    table.add_column("List")
    table.add_column("Task")
    for name, item, trashed in rows:
        task = task_cell(item, "", show_start=False)
        if trashed:
            task.append(" (trash)", style="dim")
        display_name = TaskliList(name=name).display_name(delimiter)
        table.add_row(Text(display_name), task)

    return table


def build_log(rows: list[Row], delimiter: str = ".") -> RenderableType:
    """Build a dated table per day, or a dim message if nothing was done.

    Parameters
    ----------
    rows : list[Row]
        Completed items, newest first.
    delimiter : str
        The sublist delimiter list names are shown with.

    Returns
    -------
    RenderableType
        The log.
    """

    if not rows:
        return Text("nothing completed in this window.", style="dim")

    parts: list[RenderableType] = []
    for day, day_rows in by_day(rows):
        parts.append(span(format_date(day), "bold"))
        parts.append(_day_table(day_rows, delimiter))

    return Group(*parts)


def render_log(rows: list[Row], delimiter: str = ".") -> None:
    """Print completed items grouped by the day they were completed."""

    print_out(build_log(rows, delimiter))

    return None
