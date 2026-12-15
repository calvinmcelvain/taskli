"""The cross-list agenda."""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from ...models import registry
from ...models.items import TaskliItem
from ...models.lists import TaskliList
from .cells import attr_display, due_display, span, task_cell
from .console import print_out


def _agenda_table(
    rows: list[tuple[str, TaskliItem]],
    delimiter: str,
    *,
    planned: bool = False,
) -> Table:
    """Build one agenda section's table, with a Start column if planned."""

    priority_attr = registry.ATTRIBUTES["priority"]
    assert priority_attr.column_header is not None

    table = Table()
    table.add_column("List")
    table.add_column("Task")
    table.add_column(
        priority_attr.column_header, justify=priority_attr.column_justify
    )
    if planned:
        table.add_column("Start")
    table.add_column("Due")

    display_names: dict[str, str] = {}
    for name, item in rows:
        if name not in display_names:
            display_names[name] = TaskliList(name=name).display_name(delimiter)

        priority, priority_style = attr_display("priority", item)
        cells: list[str | Text] = [
            display_names[name],
            task_cell(item, "", show_start=not planned),
            span(priority, priority_style) if priority_style else priority,
        ]
        if planned:
            start, _ = attr_display("start_date", item)
            cells.append(start)
        formatted, style = due_display(item)
        cells.append(span(formatted, style) if style else formatted)
        table.add_row(*cells)

    return table


def build_agenda(
    due: list[tuple[str, TaskliItem]],
    planned: list[tuple[str, TaskliItem]],
    delimiter: str = ".",
) -> RenderableType:
    """Build the due table and, if any, the planned table, labeled."""

    if not due and not planned:
        return Text("nothing on the agenda.", style="dim")

    parts: list[RenderableType] = []
    if due:
        if planned:
            parts.append(span("due", "bold"))
        parts.append(_agenda_table(due, delimiter))
    if planned:
        parts.append(span("planned", "bold"))
        parts.append(_agenda_table(planned, delimiter, planned=True))

    return Group(*parts)


def render_agenda(
    due: list[tuple[str, TaskliItem]],
    planned: list[tuple[str, TaskliItem]],
    delimiter: str = ".",
) -> None:
    """Print cross-list tables of due items and of items about to start."""

    print_out(build_agenda(due, planned, delimiter))

    return None
