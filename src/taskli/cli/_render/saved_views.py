"""The saved views table."""

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from .cells import span
from .console import print_out


def build_views(views: dict[str, str]) -> RenderableType:
    """Build a table of saved views sorted by name."""

    if not views:
        return Text("no saved views.", style="dim")

    table = Table()
    table.add_column("Name")
    table.add_column("Flags")
    for name in sorted(views):
        table.add_row(span(name), span(views[name]))

    return table


def render_views(views: dict[str, str]) -> None:
    """Print a table of saved views sorted by name."""

    print_out(build_views(views))

    return None
