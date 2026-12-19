"""The detail panel for one item."""

from datetime import datetime

from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ... import clock
from ...models.items import TaskliItem
from ...models.lists import TaskliList
from .cells import attr_display, due_display, span, task_cell, task_rows
from .console import print_out


def _relative_day(value: datetime) -> str:
    """Return a human phrase for a date relative to today."""

    delta = (value.date() - clock.today()).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    if delta > 1:
        return f"in {delta} days"

    return f"{-delta} days ago"


def build_item_details(
    task_list: TaskliList, item: TaskliItem, delimiter: str = "."
) -> Panel:
    """Build a single task's full detail as a bordered panel."""

    header = Text()
    header.append(f"{item.status.marker} ", style=item.status.marker_style)
    header.append(item.text, style="bold strike" if item.done else "bold")

    metadata = Table.grid(padding=(0, 2))
    metadata.add_column()
    metadata.add_column()

    meta_rows: list[tuple[str, str | Text]] = [
        ("status", item.status.label),
        ("priority", span(item.priority.label, item.priority.color)),
    ]
    if item.tags:
        meta_rows.append(("tags", span(", ".join(item.tags))))
    if item.start_date is not None:
        start, _ = attr_display("start_date", item)
        meta_rows.append(
            ("start", f"{start} ({_relative_day(item.start_date)})")
        )
    if item.due_date is not None:
        formatted, due_style = due_display(item)
        due_value = f"{formatted} ({_relative_day(item.due_date)})"
        meta_rows.append(
            ("due", span(due_value, due_style) if due_style else due_value)
        )
    if item.recurrence:
        repeats, _ = attr_display("recurrence", item)
        meta_rows.append(("repeats", repeats))
    meta_rows.append(("created", item.created_at.strftime("%Y-%m-%d %H:%M")))
    if item.modified_at is not None:
        meta_rows.append(
            ("modified", item.modified_at.strftime("%Y-%m-%d %H:%M"))
        )

    for key, value in meta_rows:
        metadata.add_row(span(key, "dim"), value)

    parts: list[RenderableType] = [header, "", metadata]

    if item.description:
        description = Text()
        description.append("description", style="dim")
        for line in item.description.splitlines():
            description.append(f"\n  {line}")
        parts += ["", description]

    if item.children:
        subtasks = Text()
        subtasks.append("subtasks", style="dim")
        subtasks.append("\n")
        for child, prefix in task_rows(item.children):
            subtasks.append_text(task_cell(child, prefix))
            subtasks.append("\n")
        parts += ["", subtasks]

    return Panel(
        Group(*parts),
        title=span(f"{task_list.display_name(delimiter)} / {item.id}"),
        title_align="left",
        border_style="dim",
        padding=(0, 1),
    )


def render_item_details(
    task_list: TaskliList, item: TaskliItem, delimiter: str = "."
) -> None:
    """Print a single task's full detail as a bordered panel."""

    print_out(build_item_details(task_list, item, delimiter))

    return None
