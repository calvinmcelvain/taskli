"""The config table."""

from rich.table import Table
from rich.text import Text

from ...models.config import Config
from .cells import span
from .console import print_out


def build_config(config: Config) -> Table:
    """Build a table of all config keys and their current values."""

    table = Table()
    table.add_column("Key")
    table.add_column("Value")

    for key in config.setting_keys():
        table.add_row(span(key), span(str(config.get_value(key))))

    return table


def render_config(config: Config) -> None:
    """Print a table of all config keys and their current values."""

    print_out(build_config(config))

    return None


def build_views(views: dict[str, str]) -> Table | Text:
    """Build a table of saved views, or a line when there are none."""

    if not views:
        return Text("no saved views.", style="dim")

    table = Table()
    table.add_column("Name")
    table.add_column("Flags")

    for name in sorted(views):
        table.add_row(span(name), span(views[name]))

    return table


def render_views(views: dict[str, str]) -> None:
    """Print the saved views."""

    print_out(build_views(views))

    return None
