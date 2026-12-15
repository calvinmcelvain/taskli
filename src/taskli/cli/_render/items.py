"""The task table for one list."""

from rich.console import Group
from rich.table import Table
from rich.text import Text

from ...models import registry
from ...models.attributes import Color
from ...models.items import TaskliItem
from .cells import label, span, task_cell, task_rows
from .console import print_out


def _items_table(items: list[TaskliItem], color: Color | None = None) -> Table:
    """Build a table of tasks; children render as nested rows."""

    columns = registry.renderable()

    table = Table()
    table.add_column(label("Task", color), justify="left")
    for column in columns:
        table.add_column(label(column.header, color), justify=column.justify)

    for item, prefix in task_rows(items):
        cells: list[str | Text] = [task_cell(item, prefix)]
        for column in columns:
            cell = column.format(item)
            style = column.style(item) if column.style is not None else None
            cells.append(span(cell, style) if style else cell)
        table.add_row(*cells)

    return table


def build_items(
    list_name: str, items: list[TaskliItem], color: Color | None = None
) -> Group:
    """Build a list's name above its table of tasks."""

    return Group(
        label(list_name, color, bold=True), _items_table(items, color)
    )


def render_items(
    list_name: str, items: list[TaskliItem], color: Color | None = None
) -> None:
    """Print a table of tasks for a list."""

    print_out(build_items(list_name, items, color))

    return None
