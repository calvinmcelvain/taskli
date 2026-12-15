"""The config table."""

from rich.table import Table

from ...models.config import Config
from .cells import span
from .console import print_out


def build_config(config: Config) -> Table:
    """Build a table of all config keys and their current values."""

    table = Table()
    table.add_column("Key")
    table.add_column("Value")

    keys = config.model_dump().keys()
    for key in keys:
        table.add_row(span(key), span(str(config.get_value(key))))

    return table


def render_config(config: Config) -> None:
    """Print a table of all config keys and their current values."""

    print_out(build_config(config))

    return None
