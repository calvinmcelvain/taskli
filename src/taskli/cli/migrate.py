"""The --migrate command."""

from argparse import Namespace
from typing import TYPE_CHECKING

from .command import LIST_GROUP, Command, Flag

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def _run_migrate(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.migrate import migrate

    return migrate()


MIGRATE = Command(
    name="migrate",
    label="--migrate",
    group=LIST_GROUP,
    run=_run_migrate,
    flags=(
        Flag(
            names=("--migrate",),
            dest="migrate",
            kwargs={
                "action": "store_true",
                "help": (
                    "Bring every list, the config, and the trash up to the"
                    " current on-disk schema."
                ),
            },
        ),
    ),
    loads_config=False,
)
