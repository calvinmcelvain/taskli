"""The config table."""

from rich.table import Table

from ...models.config import Config
from .cells import span
from .console import print_out


def build_config(config: Config) -> Table:
    """Build a table of config keys, current values, and descriptions."""

    table = Table()
    table.add_column("Key", no_wrap=True)
    table.add_column("Value", overflow="fold")
    table.add_column("Description", overflow="fold")

    values = config.model_dump()
    for key, field in Config.model_fields.items():
        table.add_row(
            span(key),
            span(str(values[key])),
            span(field.description or ""),
        )

    return table


def render_config(config: Config) -> None:
    """Print a table of config keys, current values, and descriptions."""

    print_out(build_config(config))

    return None
