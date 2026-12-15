"""Cross-list search results."""

from rich.console import RenderableType
from rich.text import Text

from ...models.items import TaskliItem
from .cells import cross_list_table
from .console import print_out


def build_find(
    rows: list[tuple[str, TaskliItem]],
    text: str,
    delimiter: str = ".",
) -> RenderableType:
    """Build the results table, or a dim message if nothing matched."""

    if not rows:
        return Text(f'no items match "{text}".', style="dim")

    return cross_list_table(rows, delimiter)


def render_find(
    rows: list[tuple[str, TaskliItem]],
    text: str,
    delimiter: str = ".",
) -> None:
    """Print a cross-list table of the items matching a search."""

    print_out(build_find(rows, text, delimiter))

    return None
