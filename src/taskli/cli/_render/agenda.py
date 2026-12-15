"""The cross-list agenda."""

from rich.console import Group, RenderableType
from rich.text import Text

from ...models.items import TaskliItem
from .cells import cross_list_table, span
from .console import print_out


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
        parts.append(cross_list_table(due, delimiter))
    if planned:
        parts.append(span("planned", "bold"))
        parts.append(cross_list_table(planned, delimiter, planned=True))

    return Group(*parts)


def render_agenda(
    due: list[tuple[str, TaskliItem]],
    planned: list[tuple[str, TaskliItem]],
    delimiter: str = ".",
) -> None:
    """Print cross-list tables of due items and of items about to start."""

    print_out(build_agenda(due, planned, delimiter))

    return None
