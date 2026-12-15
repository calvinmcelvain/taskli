"""The trash table."""

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from ...models.lists import TaskliList
from ...models.trash import TrashEntry
from .cells import span, task_cell, task_rows
from .console import print_out


def build_trash(
    entries: list[TrashEntry], delimiter: str = "."
) -> RenderableType:
    """Build a numbered table of removed items with their subtasks."""

    if not entries:
        return Text("the trash is empty.", style="dim")

    table = Table()
    table.add_column("#")
    table.add_column("Task")
    table.add_column("From")
    table.add_column("Removed")

    for number, entry in enumerate(entries, start=1):
        list_name = TaskliList(name=entry.list_name).display_name(delimiter)
        for item, prefix in task_rows([entry.item]):
            task = task_cell(item, prefix, show_id=False)
            if item is entry.item:
                table.add_row(
                    str(number),
                    task,
                    span(f"{list_name} / {item.id}"),
                    entry.removed_at.strftime("%Y-%m-%d %H:%M"),
                )
            else:
                table.add_row("", task, "", "")

    return table


def render_trash(entries: list[TrashEntry], delimiter: str = ".") -> None:
    """Print a numbered table of removed items with their subtasks."""

    print_out(build_trash(entries, delimiter))

    return None
