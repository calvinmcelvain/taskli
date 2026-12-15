"""The list-management commands: new, delete, lists, prune, rename, color."""

from argparse import ArgumentParser, Namespace
from typing import TYPE_CHECKING

from .command import LIST_GROUP, Command, Flag, dotted_name, list_name
from .output import after_change

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def _confirm(prompt: str) -> bool:
    answer = input(f"{prompt} [y/N]: ")

    return answer.strip().lower() in {"y", "yes"}


def _run_new(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.lists import new_list

    return new_list(list_name(args, config), args.color)


def _run_delete(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.lists import delete_confirmed, delete_prompt
    from ..commands.result import CommandResult

    name = list_name(args, config)
    if not _confirm(delete_prompt(name)):
        return CommandResult(messages=["aborted."], exit_code=1)

    return delete_confirmed(name)


def _run_lists(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.lists import list_entries
    from ._render.lists import render_list_names

    render_list_names(list_entries(), dotted_name(config.default_list, config))

    return None


def _run_prune(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.prune import prune

    return prune(list_name(args, config), args.all, bool(args.list))


def _check_rename(args: Namespace, parser: ArgumentParser) -> None:
    if not args.rename:
        parser.error("--rename needs a NEW_NAME.")

    return None


def _run_rename(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.lists import rename

    return rename(list_name(args, config), dotted_name(args.rename, config))


def _run_color(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.lists import set_list_color

    return set_list_color(list_name(args, config), args.color)


NEW = Command(
    name="new",
    label="--new/--color",
    group=LIST_GROUP,
    run=_run_new,
    flags=(
        Flag(
            names=("-n", "--new"),
            dest="new",
            kwargs={
                "action": "store_true",
                "help": "Create LIST as a new, empty list.",
            },
        ),
    ),
    modifiers=frozenset({"color"}),
)

DELETE = Command(
    name="delete",
    label="--delete",
    group=LIST_GROUP,
    run=_run_delete,
    flags=(
        Flag(
            names=("--delete",),
            dest="delete",
            kwargs={
                "action": "store_true",
                "help": "Delete LIST and all its items.",
            },
        ),
    ),
)

LISTS = Command(
    name="lists",
    label="--lists",
    group=LIST_GROUP,
    run=_run_lists,
    flags=(
        Flag(
            names=("-l", "--lists"),
            dest="lists",
            kwargs={
                "action": "store_true",
                "help": "Show every list name, nested as a tree.",
            },
        ),
    ),
)

PRUNE = Command(
    name="prune",
    label="--prune",
    group=LIST_GROUP,
    run=_run_prune,
    flags=(
        Flag(
            names=("--prune",),
            dest="prune",
            kwargs={
                "action": "store_true",
                "help": (
                    "Remove all done items from LIST. Combine with --all to"
                    " prune all lists. Pruned items skip the trash unless the"
                    " prune_to_trash setting is on."
                ),
            },
        ),
    ),
    modifiers=frozenset({"all"}),
    output=after_change,
)

RENAME = Command(
    name="rename",
    label="--rename",
    group=LIST_GROUP,
    run=_run_rename,
    flags=(
        Flag(
            names=("--rename",),
            dest="rename",
            kwargs={
                "default": None,
                "metavar": "NEW_NAME",
                "help": "Rename LIST (and its sublists) to NEW_NAME.",
            },
        ),
    ),
    check=_check_rename,
)

COLOR = Command(
    name="color",
    label="--new/--color",
    group=LIST_GROUP,
    run=_run_color,
    modifiers=frozenset({"color"}),
    selected_by="color",
)
