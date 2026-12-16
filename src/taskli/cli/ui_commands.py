"""The `--ui` command."""

from argparse import Namespace
from functools import partial
from typing import TYPE_CHECKING

from ..exceptions import TuiNotInstalledError
from .command import LIST_GROUP, Command, Flag

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def _run_ui(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.result import CommandResult

    try:
        from ..tui.app import run
    except ImportError as e:
        if e.name == "textual" or (e.name or "").startswith("textual."):
            raise TuiNotInstalledError() from e
        raise

    resolve_view = partial(args.resolve_view, config=config)

    return CommandResult(exit_code=run(args.list, resolve_view))


UI = Command(
    name="ui",
    label="--ui",
    group=LIST_GROUP,
    run=_run_ui,
    flags=(
        Flag(
            names=("--ui",),
            dest="ui",
            kwargs={
                "action": "store_true",
                "help": (
                    "Open the interactive browser, on LIST when given. Needs"
                    " the tui extra."
                ),
            },
        ),
    ),
    banner=False,
)
