"""Cell and label helpers shared by the views."""

from collections.abc import Iterator

from rich.table import Table
from rich.text import Text

from ... import clock
from ...models import registry
from ...models.attributes import Color
from ...models.items import TaskliItem
from ...models.lists import TaskliList


def span(text: str, style: str = "") -> Text:
    """Build a Text whose style is span-scoped, not painting cell padding."""

    result = Text()
    result.append(text, style=style)

    return result


def label(name: str, color: str | Color | None, *, bold: bool = False) -> Text:
    """Build a Text label, bold and/or list-colored per the flags."""

    parts: list[str] = []
    if bold:
        parts.append("bold")
    if color is not None:
        parts.append(str(color))

    return span(name, " ".join(parts))


def task_rows(
    items: list[TaskliItem], prefix: str = "", top: bool = True
) -> Iterator[tuple[TaskliItem, str]]:
    """Yield each item with its tree-branch prefix, pre-order DFS."""

    for item in items:
        is_last = item is items[-1]
        if top:
            yield item, ""
            yield from task_rows(item.children, "", top=False)
            continue

        connector = "└── " if is_last else "├── "
        yield item, prefix + connector
        ext = "    " if is_last else "│   "
        yield from task_rows(item.children, prefix + ext, top=False)


def task_cell(
    item: TaskliItem,
    prefix: str,
    *,
    show_id: bool = True,
    show_start: bool = True,
) -> Text:
    """Build the Task cell: prefix, marker, id, text, ¶, ↻, and start date."""

    result = Text()
    result.append(prefix, style="dim")
    result.append(f"{item.status.marker} ", style=item.status.marker_style)
    if show_id:
        # trailing dot at every level: "2" -> "2.", "2.1" -> "2.1."
        result.append(f"{item.id}. ", style="dim" if item.done else "")
    result.append(item.text, style="dim strike" if item.done else "")
    if item.description:
        result.append(" ¶", style="dim strike" if item.done else "dim")
    if item.recurrence:
        result.append(" ↻", style="dim strike" if item.done else "dim")
    if show_start and item.starts_after(clock.today()):
        start, _ = attr_display("start_date", item)
        result.append(f" (starts {start})", style="dim")

    return result


def attr_display(name: str, item: TaskliItem) -> tuple[str, str | None]:
    """Return an item's formatted attribute value and its rich style."""

    attr = registry.ATTRIBUTES[name]
    assert attr.render_format is not None
    style = attr.render_style(item) if attr.render_style is not None else None

    return attr.render_format(item), style


def due_display(item: TaskliItem) -> tuple[str, str | None]:
    """Return an item's formatted due date and its rich style."""

    return attr_display("due_date", item)


def cross_list_table(
    rows: list[tuple[str, TaskliItem]],
    delimiter: str,
    *,
    planned: bool = False,
) -> Table:
    """Build a cross-list table of items, with a Start column if planned."""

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
            span(display_names[name]),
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
