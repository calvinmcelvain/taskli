"""The `--trash`, `--restore`, and `--undo` commands."""

from argparse import ArgumentParser, Namespace
from typing import TYPE_CHECKING

from .command import LIST_GROUP, Command, Flag
from .output import after_bring_back

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def _run_trash(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.trash import trash_entries
    from ._render.trash import render_trash

    render_trash(trash_entries(), config.sublist_delimiter)

    return None


def _run_restore(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.trash import restore

    return restore(args.restore)


def _run_undo(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.history import undo

    return undo()


def _check_undo(args: Namespace, parser: ArgumentParser) -> None:
    # `--undo 3` used to parse as an abbreviation of `--undone 3`;
    # don't let it silently undo the last command instead.
    if args.list:
        parser.error("--undo does not take a LIST.")

    return None


TRASH = Command(
    name="trash",
    label="--trash",
    group=LIST_GROUP,
    run=_run_trash,
    flags=(
        Flag(
            names=("--trash",),
            dest="trash",
            kwargs={
                "action": "store_true",
                "help": (
                    "Show removed items, newest first, numbered for"
                    " --restore."
                ),
            },
        ),
    ),
)

RESTORE = Command(
    name="restore",
    label="--restore",
    group=LIST_GROUP,
    run=_run_restore,
    flags=(
        Flag(
            names=("--restore",),
            dest="restore",
            kwargs={
                "nargs": "+",
                "metavar": "N",
                "help": (
                    "Put item(s) back from the trash by the number --trash"
                    " shows."
                ),
            },
        ),
    ),
    output=after_bring_back,
)

UNDO = Command(
    name="undo",
    label="--undo",
    group=LIST_GROUP,
    run=_run_undo,
    flags=(
        Flag(
            names=("--undo",),
            dest="undo",
            kwargs={
                "action": "store_true",
                "help": (
                    "Revert the last command that changed anything. Repeat"
                    " to step back further (see the undo_depth setting)."
                ),
            },
        ),
    ),
    check=_check_undo,
    output=after_bring_back,
)
