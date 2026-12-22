"""The --config command."""

from argparse import ArgumentParser, Namespace
from typing import TYPE_CHECKING

from .command import CONFIG_GROUP, Command, Flag

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def _check_config(args: Namespace, parser: ArgumentParser) -> None:
    if args.config and len(args.config) > 2:
        parser.error("--config takes at most KEY and VALUE.")

    return None


def _run_config(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.config import set_config
    from ._render.config import render_config
    from ._render.messages import render_value

    key = args.config[0] if args.config else None
    value = args.config[1] if len(args.config) > 1 else None

    if key is None:
        render_config(config)

        return None
    if value is None:
        config.get_value(key)  # raises on an unknown key
        render_value(str(config.model_dump()[key]))

        return None

    return set_config(key, value)


CONFIG = Command(
    name="config",
    label="--config",
    group=CONFIG_GROUP,
    run=_run_config,
    flags=(
        Flag(
            names=("--config",),
            dest="config",
            kwargs={
                "nargs": "*",
                "default": None,
                "metavar": ("KEY", "VALUE"),
                "help": (
                    "View or edit config settings."
                    " Omit KEY/VALUE to view all."
                ),
            },
        ),
    ),
    check=_check_config,
)
