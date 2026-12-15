"""CLI Taskli rendering function."""

from collections.abc import Iterator
from datetime import datetime

from rich.console import Console, Group, RenderableType
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from . import clock
from .hierarchy import ancestor_chain
from .models import registry
from .models.attributes import Color
from .models.config import Config
from .models.items import TaskliItem
from .models.lists import TaskliList
from .models.trash import TrashEntry

__all__ = [
    "render_items",
    "render_list_tree",
    "render_list_names",
    "render_agenda",
    "render_trash",
    "render_item_details",
    "render_config",
    "render_message",
    "render_change",
    "render_value",
    "render_error",
    "render_warning",
    "render_reminder",
    "render_hidden",
]

_console = Console()
_err_console = Console(stderr=True)


def _span(text: str, style: str = "") -> Text:
    """Build a Text whose style is span-scoped, not painting cell padding."""

    result = Text()
    result.append(text, style=style)

    return result


def _label(
    name: str, color: str | Color | None, *, bold: bool = False
) -> Text:
    """Build a Text label, bold and/or list-colored per the flags."""

    parts: list[str] = []
    if bold:
        parts.append("bold")
    if color is not None:
        parts.append(str(color))

    return _span(name, " ".join(parts))


def _task_rows(
    items: list[TaskliItem], prefix: str = "", top: bool = True
) -> Iterator[tuple[TaskliItem, str]]:
    """Yield each item with its tree-branch prefix, pre-order DFS."""

    for item in items:
        is_last = item is items[-1]
        if top:
            yield item, ""
            yield from _task_rows(item.children, "", top=False)
            continue

        connector = "└── " if is_last else "├── "
        yield item, prefix + connector
        ext = "    " if is_last else "│   "
        yield from _task_rows(item.children, prefix + ext, top=False)


def _task_cell(
    item: TaskliItem,
    prefix: str,
    *,
    show_id: bool = True,
    show_start: bool = True,
) -> Text:
    """Build the Task cell: prefix, marker, id, text, ¶, and start date."""

    result = Text()
    result.append(prefix, style="dim")
    result.append(f"{item.status.marker} ", style=item.status.marker_style)
    if show_id:
        # trailing dot at every level: "2" -> "2.", "2.1" -> "2.1."
        result.append(f"{item.id}. ", style="dim" if item.done else "")
    result.append(item.text, style="dim strike" if item.done else "")
    if item.description:
        result.append(" ¶", style="dim strike" if item.done else "dim")
    if show_start and item.starts_after(clock.today()):
        start, _ = _attr_display("start_date", item)
        result.append(f" (starts {start})", style="dim")

    return result


def _items_table(items: list[TaskliItem], color: Color | None = None) -> Table:
    """Build a table of tasks.

    Parameters
    ----------
    items : list[TaskliItem]
        The top-level items; children render as their own nested rows.

    Returns
    -------
    Table
        The rendered table.
    """

    columns = registry.renderable()

    table = Table()
    table.add_column(_label("Task", color), justify="left")
    for column in columns:
        table.add_column(_label(column.header, color), justify=column.justify)

    for item, prefix in _task_rows(items):
        cells: list[str | Text] = [_task_cell(item, prefix)]
        for column in columns:
            cell = column.format(item)
            style = column.style(item) if column.style is not None else None
            cells.append(_span(cell, style) if style else cell)
        table.add_row(*cells)

    return table


def render_items(
    list_name: str, items: list[TaskliItem], color: Color | None = None
) -> None:
    """Print a table of tasks for a list.

    Parameters
    ----------
    list_name : str
        The list's name, shown in the table title.
    items : list[TaskliItem]
        The top-level items; children render as their own nested rows.
    color : Color | None, optional
        The list's display color, by default none.
    """

    table = Group(
        _label(list_name, color, bold=True), _items_table(items, color)
    )
    _console.print(table)

    return None


def _split_trees(lists: list[TaskliList]) -> list[list[TaskliList]]:
    """Group lists under their topmost ancestor present, ancestors first."""

    by_name = {task_list.name: task_list for task_list in lists}
    roots = [name.split(".")[0] for name in by_name]

    trees: dict[str, list[TaskliList]] = {}
    for name in sorted(
        by_name, key=lambda name: (roots.index(name.split(".")[0]), name)
    ):
        # a list with no ancestor present heads its own tree.
        chain = [*ancestor_chain(name), name]
        head = next(n for n in chain if n in by_name)
        trees.setdefault(head, []).append(by_name[name])

    return list(trees.values())


def render_list_tree(
    lists: list[TaskliList],
    delimiter: str = ".",
) -> None:
    """Print item tables nested in parent-indented trees.

    Parameters
    ----------
    lists : list[TaskliList]
        The lists to print, related or not. Each is nested under its
        topmost ancestor in ``lists``, or heads its own tree when none
        is present.
    delimiter : str, optional
        Display delimiter for each head list's name, by default ".".
    """

    for head, *sublists in _split_trees(lists):
        head_node = Tree(
            Group(
                _label(head.display_name(delimiter), head.color, bold=True),
                _items_table(head.items, head.color),
            )
        )
        nodes: dict[str, Tree] = {head.name: head_node}

        for sublist in sublists:
            parent_name = sublist.name.rsplit(".", 1)[0]
            parent = nodes.get(parent_name, head_node)
            label = sublist.name.rsplit(".", 1)[-1]
            node = parent.add(
                Group(
                    _label(label, sublist.color, bold=True),
                    _items_table(sublist.items, sublist.color),
                )
            )
            nodes[sublist.name] = node

        _console.print(head_node)

    return None


def render_list_names(
    entries: list[tuple[str, Color | None]],
    default_name: str | None = None,
) -> None:
    """Print list names as a parent-indented tree.

    Parameters
    ----------
    entries : list[tuple[str, Color | None]]
        (list_name, color) pairs for all existing lists (flat), in
        any order.
    default_name : str | None, optional
        Dot-normalized name of the configured default list, bolded in
        the tree if present, by default none.
    """

    if not entries:
        _console.print(Text("no lists yet.", style="dim"))

        return None

    colors = dict(entries)

    # create a tree for each root of a list.
    roots: dict[str, Tree] = {}
    nodes: dict[str, Tree] = {}

    for name in sorted(colors):
        parent = None
        chain = [*ancestor_chain(name), name]
        for i in chain:
            if i in nodes:
                parent = nodes[i]
                continue

            node_bold = i == default_name

            if parent is None:
                node = Tree(_label(i, colors.get(i), bold=node_bold))
                roots[i] = node
            else:
                label = i.rsplit(".", 1)[-1]
                node = parent.add(_label(label, colors.get(i), bold=node_bold))

            nodes[i] = node
            parent = node

    _console.print(*list(roots.values()))

    return None


def _attr_display(name: str, item: TaskliItem) -> tuple[str, str | None]:
    """Return an item's formatted attribute value and its rich style.

    Parameters
    ----------
    name : str
        The registry attribute name (``"priority"``, ``"due_date"``).
    item : TaskliItem
        The item whose cell to build.

    Returns
    -------
    tuple[str, str | None]
        The formatted value and the style name (``None`` when the cell
        should render plain), both from the attribute's registry entry.
    """

    attr = registry.ATTRIBUTES[name]
    assert attr.render_format is not None
    style = attr.render_style(item) if attr.render_style is not None else None

    return attr.render_format(item), style


def _due_display(item: TaskliItem) -> tuple[str, str | None]:
    """Return an item's formatted due date and its rich style.

    Parameters
    ----------
    item : TaskliItem
        The item whose due-date cell to build.

    Returns
    -------
    tuple[str, str | None]
        The formatted date string and the style name, shared by
        ``render_agenda`` and ``render_item_details``.
    """

    return _attr_display("due_date", item)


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

        label, label_style = _attr_display("priority", item)
        cells: list[str | Text] = [
            display_names[name],
            _task_cell(item, "", show_start=not planned),
            _span(label, label_style) if label_style else label,
        ]
        if planned:
            start, _ = _attr_display("start_date", item)
            cells.append(start)
        formatted, style = _due_display(item)
        cells.append(_span(formatted, style) if style else formatted)
        table.add_row(*cells)

    return table


def render_agenda(
    due: list[tuple[str, TaskliItem]],
    planned: list[tuple[str, TaskliItem]],
    delimiter: str = ".",
) -> None:
    """Print cross-list tables of due items and of items about to start.

    Parameters
    ----------
    due : list[tuple[str, TaskliItem]]
        (list_name, item) pairs, in the order they should render.
    planned : list[tuple[str, TaskliItem]]
        (list_name, item) pairs for the planned section, in order. The
        sections are labeled only when this is non-empty.
    delimiter : str, optional
        Display delimiter for each row's list name, by default ".".
    """

    if not due and not planned:
        _console.print(Text("nothing on the agenda.", style="dim"))

        return None

    if due:
        if planned:
            _console.print(_span("due", "bold"))
        _console.print(_agenda_table(due, delimiter))
    if planned:
        _console.print(_span("planned", "bold"))
        _console.print(_agenda_table(planned, delimiter, planned=True))

    return None


def render_trash(entries: list[TrashEntry], delimiter: str = ".") -> None:
    """Print a numbered table of removed items with their subtasks.

    Parameters
    ----------
    entries : list[TrashEntry]
        The trash entries, numbered from 1 in the order given.
    delimiter : str, optional
        Display delimiter for each entry's list name, by default ".".
    """

    if not entries:
        _console.print(Text("the trash is empty.", style="dim"))

        return None

    table = Table()
    table.add_column("#")
    table.add_column("Task")
    table.add_column("From")
    table.add_column("Removed")

    for number, entry in enumerate(entries, start=1):
        list_name = TaskliList(name=entry.list_name).display_name(delimiter)
        for item, prefix in _task_rows([entry.item]):
            task = _task_cell(item, prefix, show_id=False)
            if item is entry.item:
                table.add_row(
                    str(number),
                    task,
                    _span(f"{list_name} / {item.id}"),
                    entry.removed_at.strftime("%Y-%m-%d %H:%M"),
                )
            else:
                table.add_row("", task, "", "")

    _console.print(table)

    return None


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


def render_item_details(
    task_list: TaskliList, item: TaskliItem, delimiter: str = "."
) -> None:
    """Print a single task's full detail as a bordered panel.

    Parameters
    ----------
    task_list : TaskliList
        The list holding the item, named in the panel title.
    item : TaskliItem
        The item to show.
    delimiter : str, optional
        Display delimiter for the panel title's list name, by default ".".
    """

    header = Text()
    header.append(f"{item.status.marker} ", style=item.status.marker_style)
    header.append(item.text, style="bold strike" if item.done else "bold")

    metadata = Table.grid(padding=(0, 2))
    metadata.add_column()
    metadata.add_column()

    meta_rows: list[tuple[str, str | Text]] = [
        ("status", item.status.label),
        ("priority", _span(item.priority.label, item.priority.color)),
    ]
    if item.tags:
        meta_rows.append(("tags", ", ".join(item.tags)))
    if item.start_date is not None:
        start, _ = _attr_display("start_date", item)
        meta_rows.append(
            ("start", f"{start} ({_relative_day(item.start_date)})")
        )
    if item.due_date is not None:
        formatted, due_style = _due_display(item)
        due_value = f"{formatted} ({_relative_day(item.due_date)})"
        meta_rows.append(
            ("due", _span(due_value, due_style) if due_style else due_value)
        )
    meta_rows.append(("created", item.created_at.strftime("%Y-%m-%d %H:%M")))
    if item.modified_at is not None:
        meta_rows.append(
            ("modified", item.modified_at.strftime("%Y-%m-%d %H:%M"))
        )

    for label, value in meta_rows:
        metadata.add_row(_span(label, "dim"), value)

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
        for child, prefix in _task_rows(item.children):
            subtasks.append_text(_task_cell(child, prefix))
            subtasks.append("\n")
        parts += ["", subtasks]

    panel = Panel(
        Group(*parts),
        title=f"{task_list.display_name(delimiter)} / {item.id}",
        title_align="left",
        border_style="dim",
        padding=(0, 1),
    )
    _console.print(panel)

    return None


def render_config(config: Config) -> None:
    """Print a table of all config keys and their current values.

    Parameters
    ----------
    config : Config
        The config to display.
    """

    table = Table()
    table.add_column("Key")
    table.add_column("Value")

    keys = config.model_dump().keys()
    for key in keys:
        table.add_row(_span(key), _span(str(config.get_value(key))))

    _console.print(table)

    return None


def render_message(message: str) -> None:
    """Print a plain status message.

    Parameters
    ----------
    message : str
        The message text.
    """

    _console.print(Text(message))

    return None


def render_change(
    action: str, item_id: str, text: str, list_name: str
) -> None:
    """Print a one-line confirmation of a change made to an item.

    Parameters
    ----------
    action : str
        The past-tense action applied (e.g. ``"done"``).
    item_id : str
        The item's id, printed after a ``#``.
    text : str
        The item's text.
    list_name : str
        The display name of the list holding the item.
    """

    _console.print(
        Text.assemble(
            ("✓", "bold green"),
            " ",
            (action, "bold"),
            " ",
            (f"#{item_id}", "cyan"),
            f" {text} ",
            (f"({list_name})", "dim"),
        )
    )

    return None


def render_value(value: str) -> None:
    """Print a raw value verbatim, without markup or line wrapping.

    Parameters
    ----------
    value : str
        The value to print (e.g. a storage path or a config value).
    """

    _console.print(Text(value), highlight=False, soft_wrap=True)

    return None


def render_error(message: str) -> None:
    """Print an error message in red.

    Parameters
    ----------
    message : str
        The error text.
    """

    _err_console.print(Text.assemble(("error:", "bold red"), f" {message}"))

    return None


def render_warning(message: str) -> None:
    """Print a non-fatal warning message in yellow.

    Parameters
    ----------
    message : str
        The warning text.
    """

    _console.print(Text.assemble(("warning:", "bold yellow"), f" {message}"))

    return None


def render_reminder(overdue: int, due_today: int) -> None:
    """Print a due/overdue reminder banner to stderr.

    Parameters
    ----------
    overdue : int
        The number of overdue, not-done items.
    due_today : int
        The number of items due today.
    """

    parts: list[str] = []
    if overdue:
        parts.append(f"{overdue} overdue")
    if due_today:
        parts.append(f"{due_today} due today")
    message = ", ".join(parts)

    _err_console.print(Text.assemble(("⚠", "bold yellow"), f"  {message}"))

    return None


def render_hidden(count: int) -> None:
    """Print a dim hint that a view left planned tasks out.

    Parameters
    ----------
    count : int
        The number of hidden planned tasks.
    """

    noun, pronoun = ("task", "it") if count == 1 else ("tasks", "them")
    _console.print(
        Text(
            f"{count} planned {noun} hidden (--planned shows {pronoun}).",
            style="dim",
        )
    )

    return None
