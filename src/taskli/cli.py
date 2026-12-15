# PYTHON_ARGCOMPLETE_OK
"""Command-line interface and argument routing."""

import argparse
import functools
import sys
from collections.abc import Callable
from enum import StrEnum
from typing import TYPE_CHECKING, Any, NamedTuple, assert_never

import argcomplete

from .__version__ import __version__
from .env import resolve_storage_dir, scan_list_names
from .exceptions import TaskliError
from .models import registry
from .models.attributes import Color, Priority
from .models.ids import id_key
from .models.query import Criterion, Filter, due_to_criteria

if TYPE_CHECKING:
    from .commands.result import CommandResult
    from .models.config import AfterChange, Config
    from .models.lists import TaskliList


def _handle_errors(func: Callable[..., int]) -> Callable[..., int]:
    @functools.wraps(func)
    def wrapper(*args: object, **kwargs: object) -> int:
        from . import render

        try:
            return func(*args, **kwargs)
        except TaskliError as e:
            render.render_error(str(e))

            return 1

    return wrapper


def _confirm(prompt: str) -> bool:
    answer = input(f"{prompt} [y/N]: ")

    return answer.strip().lower() in {"y", "yes"}


def _print_list(task_list: "TaskliList", config: "Config") -> None:
    from . import render

    render.render_items(
        task_list.display_name(config.sublist_delimiter),
        task_list.items,
        task_list.color,
    )

    return None


def _render_notices(result: "CommandResult") -> None:
    """Render a result's messages, then its warnings."""

    from . import render

    for message in result.messages:
        render.render_message(message)
    for warning in result.warnings:
        render.render_warning(warning)

    return None


def _emit(
    result: "CommandResult",
    config: "Config",
    mode: "AfterChange" = "list",
) -> int:
    """Render a command result as `mode` (an `after_change` value)."""

    from . import render

    match mode:
        case "list":
            _render_notices(result)

            if result.item_view is not None:
                _print_list(result.item_view, config)
            if result.tree_view is not None:
                render.render_list_tree(
                    result.tree_view, config.sublist_delimiter
                )

            return result.exit_code
        case "quiet":
            # only the warnings below print.
            pass
        case "line" | "last-view":
            for change in result.changes:
                render.render_change(
                    action=change.action,
                    item_id=change.item_id,
                    text=change.text,
                    list_name=change.list_name,
                )
            # a result with no changes (e.g. nothing to prune) still says so.
            if not result.changes:
                for message in result.messages:
                    render.render_message(message)
        case _:
            assert_never(mode)

    for warning in result.warnings:
        render.render_warning(warning)

    if mode == "last-view":
        _replay_last_view(config)

    return result.exit_code


class ListCommands(StrEnum):
    VIEW = "view"
    NEW = "new"
    DELETE = "delete"
    COLOR = "color"
    LISTS = "lists"
    PRUNE = "prune"
    RENAME = "rename"
    MIGRATE = "migrate"
    AGENDA = "agenda"
    TRASH = "trash"
    RESTORE = "restore"
    UNDO = "undo"


class ConfigCommands(StrEnum):
    CONFIG = "config"


class ItemActionCommands(StrEnum):
    ADD = "add"
    STATUS = "status"
    EDIT = "edit"
    MOVE = "move"
    COPY = "copy"
    DETAILS = "details"


type CommandOptions = ListCommands | ItemActionCommands | ConfigCommands


class ModifierArg(NamedTuple):
    flags: tuple[str, ...]
    dest: str
    kwargs: dict[str, Any]
    completer: Callable[..., list[str]] | None = None
    filter_word: str | None = None


class ModifierSpec(NamedTuple):
    args: tuple[ModifierArg, ...]
    filter_dest: str | None = None
    multi: bool = False
    to_criteria: Callable[[str], tuple[Criterion, ...]] | None = None


def _complete_start_keywords(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: keyword tokens accepted by --start."""

    from .models.dates import DUE_DATE_KEYWORDS, WEEKDAY_INDEX

    return [*DUE_DATE_KEYWORDS, *WEEKDAY_INDEX, "none"]


def _complete_due_keywords(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: keyword tokens accepted by --due."""

    keywords = _complete_start_keywords(prefix, parsed_args)
    if not (
        getattr(parsed_args, "add", None) or getattr(parsed_args, "edit", None)
    ):
        keywords.append("overdue")

    return keywords


MODIFIER_FLAGS: dict[str, ModifierSpec] = {
    "priority": ModifierSpec(
        args=(
            ModifierArg(
                flags=("-p", "--priority"),
                dest="priority",
                kwargs={
                    "choices": [p.name.lower() for p in Priority],
                    "nargs": "?",
                    "default": None,
                    "help": (
                        "Set or filter item's priority. Used to set"
                        " priority for -a/-e. Used to filter for viewing"
                        " items."
                    ),
                },
            ),
        ),
        filter_dest="priority",
    ),
    "tags": ModifierSpec(
        args=(
            ModifierArg(
                flags=("--tag",),
                dest="tag",
                kwargs={
                    "action": "append",
                    "default": [],
                    "metavar": "TAG",
                    "help": (
                        "Set of filter item's tag. Used to add/replace"
                        " tags for -a/-e. Use to filter for viewing"
                        " items. NOTE: If you want to add a tag and not"
                        " REPLACE a tag, use --add-tag instead."
                    ),
                },
            ),
            ModifierArg(
                flags=("--add-tag",),
                dest="add_tag",
                kwargs={
                    "action": "append",
                    "default": [],
                    "metavar": "TAG",
                    "help": (
                        "Used to add a tag to an existing set of tags"
                        " for an item. Can only be used for -e"
                        " statements."
                    ),
                },
            ),
        ),
        filter_dest="tag",
    ),
    "due_date": ModifierSpec(
        args=(
            ModifierArg(
                flags=("--due",),
                dest="due",
                kwargs={
                    "action": "append",
                    "nargs": "?",
                    "const": "",
                    "default": [],
                    "metavar": "WHEN",
                    "help": (
                        "Set (with -a/-e) or filter (default view) an"
                        " item's due date. Accepts: today, tomorrow,"
                        " eow (Friday), eom (last day of the month),"
                        " '[in] N days', '[in] N weeks', 'next-week',"
                        " weekday names, 'next fri' (Friday of next"
                        " week), 'dec 20' or 12-20 (next occurrence),"
                        " MM-DD-YYYY. With -e, 'none', \"\" or a"
                        " bare --due clears the due date (no-op with"
                        " -a). Filtering also accepts 'overdue' and"
                        " 'none' (items with no due date), and may"
                        " repeat (values OR together)."
                    ),
                },
                completer=_complete_due_keywords,
            ),
            ModifierArg(
                flags=("--today",),
                dest="today",
                kwargs={
                    "action": "store_true",
                    "help": (
                        "On the default view, show only items due today"
                        " (--due today)."
                    ),
                },
                filter_word="today",
            ),
            ModifierArg(
                flags=("--undated",),
                dest="undated",
                kwargs={
                    "action": "store_true",
                    "help": (
                        "On the default view, show only not-done items"
                        " with no due date (--due none)."
                    ),
                },
                filter_word="none",
            ),
        ),
        filter_dest="due",
        multi=True,
        to_criteria=due_to_criteria,
    ),
    "start_date": ModifierSpec(
        args=(
            # first, since `_modifier_values` reads the first arg's dest.
            ModifierArg(
                flags=("--start",),
                dest="start",
                kwargs={
                    "type": str,
                    "nargs": "?",
                    "const": "",
                    "default": None,
                    "metavar": "WHEN",
                    "help": (
                        "Set an item's start date. -a/-e only. Until that"
                        " day the item is planned: hidden, with its"
                        " subtasks, from the default view and reminders."
                        " Accepts the same dates as --due. With -e,"
                        " 'none', \"\" or a bare --start clears it."
                    ),
                },
                completer=_complete_start_keywords,
            ),
            ModifierArg(
                flags=("--planned",),
                dest="planned",
                kwargs={
                    "action": "store_true",
                    "help": (
                        "On the default view, show only planned items"
                        " (start date after today)."
                    ),
                },
            ),
        ),
    ),
    "text": ModifierSpec(
        args=(
            ModifierArg(
                flags=("-t", "--text"),
                dest="text",
                kwargs={
                    "type": str,
                    "default": None,
                    "help": (
                        "Replace an item's text. Can use for -e"
                        " statements only, with a single ID."
                    ),
                },
            ),
        ),
    ),
    "description": ModifierSpec(
        args=(
            ModifierArg(
                flags=("--desc",),
                dest="desc",
                kwargs={
                    "type": str,
                    "nargs": "?",
                    "const": "",
                    "default": None,
                    "metavar": "TEXT",
                    "help": (
                        "Set an item's description. -a/-e only. With -e,"
                        " a bare --desc, \"\" or 'none' clears it."
                    ),
                },
            ),
        ),
    ),
    "color": ModifierSpec(
        args=(
            ModifierArg(
                flags=("--color",),
                dest="color",
                kwargs={
                    "choices": [c.name.lower() for c in Color],
                    "nargs": "?",
                    "default": None,
                    "help": "Add/Change color of LIST.",
                },
            ),
        ),
    ),
}


def _register_list_args(parser: argparse.ArgumentParser) -> None:
    list_group = parser.add_argument_group(
        "List management",
        "Add, remove, view, prune, or change the color for the given LIST.",
    )

    ops = list_group.add_mutually_exclusive_group()
    ops.add_argument(
        "-n",
        "--new",
        dest="new",
        action="store_true",
        help="Create LIST as a new, empty list.",
    )
    ops.add_argument(
        "--delete",
        dest="delete",
        action="store_true",
        help="Delete LIST and all its items.",
    )
    ops.add_argument(
        "-l",
        "--lists",
        dest="lists",
        action="store_true",
        help="Show every list name, nested as a tree.",
    )
    ops.add_argument(
        "--prune",
        dest="prune",
        action="store_true",
        help=(
            "Remove all done items from LIST. Combine with --all to prune"
            " all lists. Pruned items skip the trash unless the"
            " prune_to_trash setting is on."
        ),
    )
    ops.add_argument(
        "--rename",
        dest="rename",
        default=None,
        metavar="NEW_NAME",
        help="Rename LIST (and its sublists) to NEW_NAME.",
    )
    ops.add_argument(
        "--migrate",
        dest="migrate",
        action="store_true",
        help=(
            "Bring every list, the config, and the trash up to the current"
            " on-disk schema."
        ),
    )
    ops.add_argument(
        "--agenda",
        dest="agenda",
        nargs="?",
        const="",
        default=None,
        metavar="WINDOW",
        help=(
            "Show items due across every list, chronologically, then"
            " planned items starting in WINDOW. WINDOW: today, week,"
            " overdue, or N (days from today, inclusive); defaults to the"
            " configured agenda_window."
        ),
    )
    ops.add_argument(
        "--trash",
        dest="trash",
        action="store_true",
        help="Show removed items, newest first, numbered for --restore.",
    )
    ops.add_argument(
        "--restore",
        dest="restore",
        nargs="+",
        metavar="N",
        help="Put item(s) back from the trash by the number --trash shows.",
    )
    ops.add_argument(
        "--undo",
        dest="undo",
        action="store_true",
        help=(
            "Revert the last command that changed anything. Repeat to step"
            " back further (see the undo_depth setting)."
        ),
    )

    return None


def _register_config_args(parser: argparse.ArgumentParser) -> None:
    config_group = parser.add_argument_group(
        "Configuration management", "View or edit Taskli configs."
    )

    ops = config_group.add_mutually_exclusive_group()
    ops.add_argument(
        "--config",
        dest="config",
        nargs="*",
        default=None,
        metavar=("KEY", "VALUE"),
        help="View or edit config settings. Omit KEY/VALUE to view all.",
    )

    return None


def _register_item_action_args(parser: argparse.ArgumentParser) -> None:
    actions_group = parser.add_argument_group(
        "Item actions",
        "Add, remove, edit, or mark item(s) done/in-progress/undone. An ID"
        " is looked up in every list, or only in LIST when it is given.",
    )

    ops = actions_group.add_mutually_exclusive_group()
    ops.add_argument(
        "-a",
        "--add",
        dest="add",
        nargs="+",
        action="append",
        metavar="TEXT",
        help="Add an item to LIST. Repeatable for multiple items.",
    )
    # -d/-i/-u/-rm sit on the plain group, not `ops`: they combine with
    # each other in one invocation (resolved as ItemActionCommands.STATUS),
    # and `_validate` rejects pairing them with -a/-e/-D/-mv/--copy.
    actions_group.add_argument(
        "-rm",
        "--remove",
        dest="remove",
        nargs="+",
        metavar="ID",
        help=(
            "Remove an item, or items. Removed items go to the trash (see"
            " --trash and --restore)."
        ),
    )
    actions_group.add_argument(
        "-d",
        "--done",
        dest="done",
        nargs="+",
        metavar="ID",
        help="Mark an item, or items, as done.",
    )
    actions_group.add_argument(
        "-u",
        "--undone",
        dest="undone",
        nargs="+",
        metavar="ID",
        help="Mark an item, or items, as not done.",
    )
    actions_group.add_argument(
        "-i",
        "--in-progress",
        dest="in_progress",
        nargs="+",
        metavar="ID",
        help="Mark an item, or items, as in progress.",
    )
    ops.add_argument(
        "-e",
        "--edit",
        dest="edit",
        nargs="+",
        metavar="ID",
        help=(
            "Edit an item, or items: text (single ID only), priority,"
            " tags, due date, start date, or description."
        ),
    )
    ops.add_argument(
        "-D",
        "--details",
        dest="details",
        nargs=1,
        metavar="ID",
        help="Show a task's full detail: description, timestamps, subtasks.",
    )
    ops.add_argument(
        "-mv",
        "--move",
        dest="move",
        nargs="+",
        metavar=("TARGET_LIST", "ID"),
        help=(
            "Move item(s) to TARGET_LIST. Omit ID to move every item in"
            " LIST."
        ),
    )
    ops.add_argument(
        "--copy",
        dest="copy",
        nargs="+",
        metavar=("TARGET_LIST", "ID"),
        help=(
            "Copy item(s) to TARGET_LIST. Omit ID to copy every item in"
            " LIST."
        ),
    )

    return None


def _register_modifier_args(parser: argparse.ArgumentParser) -> None:
    modifiers = parser.add_argument_group(
        "Modifiers", "Add to list or item action args to change behavior."
    )

    for spec in MODIFIER_FLAGS.values():
        for arg in spec.args:
            action = modifiers.add_argument(
                *arg.flags, dest=arg.dest, **arg.kwargs
            )
            if arg.completer is not None:
                action.completer = arg.completer  # type: ignore[attr-defined]
    modifiers.add_argument(
        "--all",
        dest="all",
        action="store_true",
        help=(
            "Used to prune or view across multiple lists. See documentation"
            " for examples."
        ),
    )
    modifiers.add_argument(
        "--under",
        dest="under",
        default=None,
        metavar="ID",
        help=(
            "With -a, add the new item under item ID, in that item's list"
            " if LIST is omitted. With -e (one item only), nest the item"
            " and its subtasks under item ID, moving it to that item's"
            ' list if LIST is omitted; pass "" to un-nest to the top'
            " level."
        ),
    )


def _complete_list_names(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: existing list names for the LIST positional."""

    return scan_list_names(resolve_storage_dir())


def _compose_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taskli[tk]",
        description=(
            "Manage Taskli lists/items. LIST defaults to 'inbox' when omitted,"
            " and isn't needed with an ID."
        ),
        epilog="Example: tk groceries --new --color teal",
    )
    list_action = parser.add_argument(
        "list",
        nargs="?",
        default=None,
        metavar="LIST",
        help=(
            "Name of the list to act on (default: configured default_list)."
            " Not needed with an ID; given with one, it limits the lookup to"
            " that list."
        ),
    )
    list_action.completer = _complete_list_names  # type: ignore[attr-defined]
    parser.add_argument(
        "--version",
        action="version",
        version=f"taskli {__version__}",
    )
    parser.add_argument(
        "--path",
        action="store_true",
        help="Print the storage directory currently in use and exit.",
    )

    # register commands/arg groups.
    _register_list_args(parser)
    _register_item_action_args(parser)
    _register_modifier_args(parser)
    _register_config_args(parser)

    return parser


def _resolve_list_op(namespace: argparse.Namespace) -> ListCommands | None:
    if namespace.new:
        return ListCommands.NEW
    if namespace.delete:
        return ListCommands.DELETE
    if namespace.lists:
        return ListCommands.LISTS
    if namespace.prune:
        return ListCommands.PRUNE
    if namespace.rename:
        return ListCommands.RENAME
    if namespace.migrate:
        return ListCommands.MIGRATE
    if namespace.agenda is not None:
        return ListCommands.AGENDA
    if namespace.trash:
        return ListCommands.TRASH
    if namespace.restore:
        return ListCommands.RESTORE
    if namespace.undo:
        return ListCommands.UNDO
    # bare --color with no other list flag means "recolor this list."
    if namespace.color:
        return ListCommands.COLOR

    return None


def _resolve_item_action_op(
    namespace: argparse.Namespace,
) -> ItemActionCommands | None:
    # STATUS first: a -a/-e/... paired with -d/-i/-u/-rm must land in the
    # STATUS validation case so `_validate` can name the real conflict.
    if (
        namespace.done
        or namespace.undone
        or namespace.in_progress
        or namespace.remove
    ):
        return ItemActionCommands.STATUS
    if namespace.add:
        return ItemActionCommands.ADD
    if namespace.edit:
        return ItemActionCommands.EDIT
    if namespace.details:
        return ItemActionCommands.DETAILS
    if namespace.move:
        return ItemActionCommands.MOVE
    if namespace.copy:
        return ItemActionCommands.COPY

    return None


def _resolve_config_op(
    namespace: argparse.Namespace,
) -> ConfigCommands | None:
    if namespace.config is not None:
        return ConfigCommands.CONFIG

    return None


def _resolve_op(namespace: argparse.Namespace) -> CommandOptions:
    from . import render

    defined = [
        (label, op)
        for label, op in (
            ("list management", _resolve_list_op(namespace)),
            ("item action", _resolve_item_action_op(namespace)),
            ("config", _resolve_config_op(namespace)),
        )
        if op is not None
    ]

    # only allow one option. take first & warn.
    if len(defined) > 1:
        winner_label, winner_op = defined[0]
        ignored = ", ".join(label for label, _ in defined[1:])
        render.render_warning(
            f"multiple option groups given; using {winner_label} "
            f"('{winner_op.value}'), ignoring {ignored}."
        )

    if defined:
        return defined[0][1]

    # if no option (w/ exception of modifiers), default is view.
    return ListCommands.VIEW


def _reject_modifiers(
    namespace: argparse.Namespace,
    parser: argparse.ArgumentParser,
    context: str,
    allowed: set[str],
) -> None:
    # every modifier dest, plus the hand-wired --all/--under scope flags,
    # each mapped to its long option string for the error message.
    flags = {"all": "--all", "under": "--under"} | {
        arg.dest: arg.flags[-1]
        for spec in MODIFIER_FLAGS.values()
        for arg in spec.args
    }
    for dest in sorted(flags.keys() - allowed):
        # not a truthiness check: a bare --desc / --under "" is "".
        if getattr(namespace, dest) not in (None, [], False):
            parser.error(f"{flags[dest]} is not valid with {context}.")

    return None


def _reject_multi_values(
    namespace: argparse.Namespace,
    parser: argparse.ArgumentParser,
    op: ItemActionCommands,
    context: str,
) -> None:
    for name, spec in MODIFIER_FLAGS.items():
        if not spec.multi:
            continue
        if op not in registry.ATTRIBUTES[name].modifier_ops:
            continue
        dest = spec.filter_dest

        assert dest is not None  # multi specs set it.

        if len(getattr(namespace, dest)) > 1:
            parser.error(f"{context} takes one {spec.args[0].flags[0]} value.")

    return None


def _validate(
    op: ListCommands | ItemActionCommands | ConfigCommands,
    namespace: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    match op:
        case (
            ListCommands.DELETE
            | ListCommands.LISTS
            | ListCommands.RENAME
            | ListCommands.MIGRATE
            | ListCommands.AGENDA
            | ListCommands.TRASH
            | ListCommands.RESTORE
            | ListCommands.UNDO
        ):
            _reject_modifiers(namespace, parser, f"--{op.value}", set())

            # `--undo 3` used to parse as an abbreviation of `--undone 3`;
            # don't let it silently undo the last command instead.
            if op is ListCommands.UNDO and namespace.list:
                parser.error("--undo does not take a LIST.")
        case ListCommands.NEW | ListCommands.COLOR:
            # --color is the only modifier that means anything for either:
            # the initial color on creation, or the new color on recolor.
            _reject_modifiers(namespace, parser, "--new/--color", {"color"})
        case ListCommands.PRUNE:
            _reject_modifiers(namespace, parser, "--prune", {"all"})
        case ItemActionCommands.ADD:
            _reject_modifiers(
                namespace,
                parser,
                "-a/--add",
                {"priority", "tag", "due", "start", "desc", "under"},
            )
            _reject_multi_values(
                namespace, parser, ItemActionCommands.ADD, "-a/--add"
            )
        case ItemActionCommands.EDIT:
            if namespace.tag and namespace.add_tag:
                parser.error(
                    "--tag and --add-tag cannot both be given; --tag"
                    " replaces, --add-tag appends."
                )
            _reject_multi_values(
                namespace, parser, ItemActionCommands.EDIT, "-e/--edit"
            )
            _reject_modifiers(
                namespace,
                parser,
                "-e/--edit",
                {
                    "priority",
                    "tag",
                    "add_tag",
                    "text",
                    "due",
                    "start",
                    "desc",
                    "under",
                },
            )
            if len(namespace.edit) > 1:
                # not truthiness checks: --under "" (un-nest) is a value.
                if namespace.text is not None:
                    parser.error("-t/--text takes a single id.")
                if namespace.under is not None:
                    parser.error("--under takes a single id.")
        case ItemActionCommands.DETAILS:
            _reject_modifiers(namespace, parser, "-D/--details", set())
        case ItemActionCommands.STATUS:
            # -d/-i/-u/-rm are the one item action off the exclusive
            # `ops` group, so argparse no longer guards them against a
            # second item action -- re-resolve with the status flags
            # blanked to catch any other one, without hardcoding the
            # list. conflict first: for `-e 1 --text x -d 2` the real
            # problem is -e + -d, not the modifier.
            others = argparse.Namespace(**vars(namespace))
            others.done = others.undone = None
            others.in_progress = others.remove = None
            if _resolve_item_action_op(others) is not None:
                parser.error(
                    "-d/-i/-u/-rm cannot be combined with"
                    " -a/-e/-D/-mv/--copy."
                )
            _reject_modifiers(namespace, parser, "-d/-i/-u/-rm", set())
            seen: dict[str, str] = {}
            groups = {
                "-d": namespace.done or [],
                "-i": namespace.in_progress or [],
                "-u": namespace.undone or [],
                "-rm": namespace.remove or [],
            }
            for flag, ids in groups.items():
                for item_id in ids:
                    if seen.get(item_id, flag) != flag:
                        parser.error(
                            f"id {item_id} given to more than one action"
                            " flag."
                        )
                    seen.setdefault(item_id, flag)
        case ItemActionCommands.MOVE | ItemActionCommands.COPY:
            ids = (
                namespace.move
                if op == ItemActionCommands.MOVE
                else namespace.copy
            )[1:]
            try:
                [id_key(i) for i in ids]
            except ValueError:
                parser.error("ID must be an item id like 142 or 142.1.")
            _reject_modifiers(
                namespace,
                parser,
                "-mv/--move" if op == ItemActionCommands.MOVE else "--copy",
                set(),
            )
        case ConfigCommands.CONFIG:
            if namespace.config and len(namespace.config) > 2:
                parser.error("--config takes at most KEY and VALUE.")
            _reject_modifiers(namespace, parser, "--config", set())
        case ListCommands.VIEW:
            if any(not value.strip() for value in namespace.due):
                parser.error("--due needs a value on the default view.")
            _reject_modifiers(
                namespace,
                parser,
                "the default view",
                {
                    "priority",
                    "tag",
                    "all",
                    "due",
                    "today",
                    "undated",
                    "planned",
                },
            )

    return None


def _modifier_values(
    op: ItemActionCommands, namespace: argparse.Namespace
) -> dict[str, object]:
    values: dict[str, object] = {}
    for name, spec in MODIFIER_FLAGS.items():
        if op not in registry.ATTRIBUTES[name].modifier_ops:
            continue
        if name == "tags":
            if namespace.tag:
                values["tags"] = namespace.tag
            if op is ItemActionCommands.EDIT and namespace.add_tag:
                values["add_tag"] = namespace.add_tag
            continue
        if spec.multi:
            dest = spec.filter_dest

            assert dest is not None  # multi specs set it.

            values_list = getattr(namespace, dest)
            value = values_list[0] if values_list else None
        else:
            value = getattr(namespace, spec.args[0].dest)
        if value is not None:
            values[name] = value

    return values


def _run_item_action(
    action: ItemActionCommands,
    list_name: str | None,
    namespace: argparse.Namespace,
    config: "Config",
) -> "CommandResult":
    match action:
        case ItemActionCommands.ADD:
            from .commands.add import add

            texts = [" ".join(words) for words in namespace.add]

            return add(
                list_name,
                texts,
                _modifier_values(action, namespace),
                parent_id=namespace.under,
            )
        case ItemActionCommands.STATUS:
            from .commands.status import batch_actions

            return batch_actions(
                list_name,
                done=namespace.done,
                undone=namespace.undone,
                in_progress=namespace.in_progress,
                remove=namespace.remove,
            )
        case ItemActionCommands.MOVE:
            from .commands.transfer import move

            target, *ids = namespace.move
            target_name = target.replace(config.sublist_delimiter, ".")

            return move(list_name, target_name, ids)
        case ItemActionCommands.COPY:
            from .commands.transfer import copy

            target, *ids = namespace.copy
            target_name = target.replace(config.sublist_delimiter, ".")

            return copy(list_name, target_name, ids)

    from .commands.edit import edit

    # only EDIT reaches here: DETAILS is handled in _dispatch, and the
    # match above returns for every other action.
    return edit(
        list_name,
        namespace.edit,
        _modifier_values(ItemActionCommands.EDIT, namespace),
        parent_id=namespace.under,
    )


def _list_name(namespace: argparse.Namespace, config: "Config") -> str:
    name: str = namespace.list or config.default_list

    return name.replace(config.sublist_delimiter, ".")


def _lookup_list_name(
    action: ItemActionCommands,
    namespace: argparse.Namespace,
    config: "Config",
) -> str | None:
    match action:
        case ItemActionCommands.ADD:
            # not a truthiness check: --under "" is a value.
            has_id = namespace.under is not None
        case ItemActionCommands.MOVE:
            has_id = len(namespace.move) > 1
        case ItemActionCommands.COPY:
            has_id = len(namespace.copy) > 1
        case _:
            has_id = True

    # None has the command look the ids up in every list.
    if has_id and not namespace.list:
        return None

    return _list_name(namespace, config)


def _render_agenda(namespace: argparse.Namespace, config: "Config") -> None:
    from . import render
    from .commands.agenda import agenda

    due, planned = agenda(namespace.agenda or None)
    render.render_agenda(due, planned, config.sublist_delimiter)

    return None


def _render_view(namespace: argparse.Namespace, config: "Config") -> None:
    from . import render
    from .commands.lists import has_any_lists
    from .commands.views import all_views, list_view

    criteria: list[Criterion] = []
    any_of: tuple[tuple[Criterion, ...], ...] = ()
    for name, attr in registry.filterable().items():
        spec = MODIFIER_FLAGS[name]
        dest = spec.filter_dest

        assert dest is not None  # filterable entries set it.

        raw = getattr(namespace, dest)
        if spec.multi:
            # each token is one OR-alternative from to_criteria.
            tokens: list[str] = list(raw)
            for arg in spec.args:
                if arg.filter_word and getattr(namespace, arg.dest):
                    tokens.append(arg.filter_word)
            assert spec.to_criteria is not None  # multi sets it.
            assert not any_of  # one repeatable view filter
            any_of = tuple(spec.to_criteria(t) for t in tokens)
            continue
        if not raw:
            continue

        value = raw[0] if isinstance(raw, list) else raw

        parse = attr.parse
        operand = parse(value) if parse is not None else value
        operator = attr.filter_default_operator

        assert operator is not None  # filterable() entries set it.

        criteria.append(Criterion(name, operator, operand))

    item_filter = Filter(tuple(criteria), any_of=any_of)

    if not namespace.list and namespace.all:
        groups, hidden = all_views(item_filter, namespace.planned)
        for group in groups:
            render.render_list_tree(group, config.sublist_delimiter)
        if not groups:
            # all_views returns no groups either for a filter that matched
            # nothing or for genuinely-empty storage; has_any_lists
            # tells the two apart.
            if has_any_lists():
                render.render_message("no items match the given filter.")
            else:
                render.render_list_names([])
    else:
        views, hidden = list_view(
            _list_name(namespace, config),
            item_filter,
            namespace.all,
            namespace.planned,
        )
        if views:
            render.render_list_tree(views, config.sublist_delimiter)
        else:
            # no empty-storage case to disambiguate here (unlike the --all
            # branch): a missing target raises before list_view can return
            # no lists, so that always means the filter pruned every list
            # from a --all view.
            render.render_message("no items match the given filter.")

    if hidden:
        render.render_hidden(hidden)

    return None


def _view_dests() -> list[str]:
    # the namespace slice a default view or --agenda render reads: the
    # scope flags plus every filter dest and filter-word flag.
    dests = ["list", "all", "planned", "agenda"]
    for spec in MODIFIER_FLAGS.values():
        if spec.filter_dest:
            dests.append(spec.filter_dest)
        dests.extend(arg.dest for arg in spec.args if arg.filter_word)

    return dests


def _record_view(
    op: ListCommands, namespace: argparse.Namespace, config: "Config"
) -> None:
    from .commands.session import record_view

    record_view(
        {
            "op": op.value,
            **{dest: getattr(namespace, dest) for dest in _view_dests()},
            # the dotted name, so a later sublist_delimiter change can't
            # strand it; no list stays None (with --all, every root).
            "list": _list_name(namespace, config) if namespace.list else None,
        }
    )

    return None


def _replay_last_view(config: "Config") -> None:
    from .commands.session import last_view

    view = last_view()
    if not view:
        return None

    # start from every view default, then lay the recorded view over.
    parser = _compose_parser()
    dests = _view_dests()
    namespace = argparse.Namespace(
        **{dest: parser.get_default(dest) for dest in dests}
    )
    vars(namespace).update({k: v for k, v in view.items() if k in dests})

    # a replay that can't render (its list was since deleted, or a
    # hand-edited state file holds a value of the wrong shape) just
    # leaves the line output standing.
    try:
        if view.get("op") == ListCommands.VIEW.value:
            _render_view(namespace, config)
        elif view.get("op") == ListCommands.AGENDA.value:
            _render_agenda(namespace, config)
    except (
        TaskliError,
        AttributeError,
        LookupError,
        TypeError,
        ValueError,
    ):
        return None

    return None


def _bring_back_mode(config: "Config") -> "AfterChange":
    # for --restore and --undo: the replayed view would prune a done item
    # that was just brought back.
    if config.after_change == "last-view" and config.auto_prune:
        return "line"

    return config.after_change


@_handle_errors
def _dispatch(
    namespace: argparse.Namespace,
    op: ListCommands | ItemActionCommands | ConfigCommands,
) -> int:
    from . import render
    from .storage.config import load_config

    if op is ListCommands.MIGRATE:
        from .commands.migrate import migrate

        result = migrate()
        _render_notices(result)

        return result.exit_code

    config = load_config(resolve_storage_dir())

    # a last-view replay already shows the changed items, and the
    # banner's counts would predate the change.
    replays = config.after_change == "last-view" and (
        op in (ListCommands.PRUNE, ListCommands.RESTORE, ListCommands.UNDO)
        or (
            isinstance(op, ItemActionCommands)
            and op is not ItemActionCommands.DETAILS
        )
    )
    if config.show_reminders and op is not ListCommands.AGENDA and not replays:
        from .commands.agenda import check_reminders

        overdue, due_today = check_reminders()
        if overdue or due_today:
            render.render_reminder(overdue, due_today)

    list_name = _list_name(namespace, config)

    match op:
        case ListCommands.LISTS:
            from .commands.lists import list_entries

            default_name = config.default_list.replace(
                config.sublist_delimiter, "."
            )
            render.render_list_names(list_entries(), default_name)

            return 0
        case ListCommands.AGENDA:
            _render_agenda(namespace, config)
            _record_view(ListCommands.AGENDA, namespace, config)

            return 0
        case ListCommands.TRASH:
            from .commands.trash import trash_entries

            render.render_trash(trash_entries(), config.sublist_delimiter)

            return 0
        case ListCommands.RESTORE:
            from .commands.trash import restore

            return _emit(
                restore(namespace.restore),
                config,
                _bring_back_mode(config),
            )
        case ListCommands.UNDO:
            from .commands.history import undo

            result = undo()

            # reload, since undoing can change the config itself.
            config = load_config(resolve_storage_dir())

            return _emit(result, config, _bring_back_mode(config))
        case ConfigCommands.CONFIG:
            from .commands.config import set_config

            key = namespace.config[0] if namespace.config else None
            value = namespace.config[1] if len(namespace.config) > 1 else None

            if key is None:
                render.render_config(config)

                return 0
            if value is None:
                render.render_value(str(config.get_value(key)))

                return 0

            return _emit(set_config(key, value), config)
        case ListCommands.NEW:
            from .commands.lists import new_list

            return _emit(new_list(list_name, namespace.color), config)
        case ListCommands.DELETE:
            from .commands.lists import delete_confirmed, delete_prompt

            prompt = delete_prompt(list_name)
            if not _confirm(prompt):
                render.render_message("aborted.")

                return 1

            return _emit(delete_confirmed(list_name), config)
        case ListCommands.COLOR:
            from .commands.lists import set_list_color

            return _emit(
                set_list_color(list_name, namespace.color),
                config,
            )
        case ListCommands.PRUNE:
            from .commands.prune import prune

            return _emit(
                prune(list_name, namespace.all, bool(namespace.list)),
                config,
                config.after_change,
            )
        case ListCommands.RENAME:
            from .commands.lists import rename

            new_name = namespace.rename.replace(config.sublist_delimiter, ".")

            return _emit(rename(list_name, new_name), config)
        case ItemActionCommands.DETAILS:
            from .commands.details import item_details

            task_list, item = item_details(
                _lookup_list_name(
                    ItemActionCommands.DETAILS, namespace, config
                ),
                namespace.details[0],
            )
            render.render_item_details(
                task_list, item, config.sublist_delimiter
            )

            return 0
        case ItemActionCommands():
            return _emit(
                _run_item_action(
                    op,
                    _lookup_list_name(op, namespace, config),
                    namespace,
                    config,
                ),
                config,
                config.after_change,
            )
        case _:
            # only ListCommands.VIEW reaches here; it's the fallback when
            # nothing else matched, so it's never named explicitly.
            _render_view(namespace, config)
            _record_view(ListCommands.VIEW, namespace, config)

            return 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    parser = _compose_parser()
    try:
        argcomplete.autocomplete(parser)
        namespace = parser.parse_args(raw_argv)

        if namespace.path:
            from . import render
            from .commands.session import storage_path

            render.render_value(str(storage_path()))

            return 0

        op = _resolve_op(namespace)
        _validate(op, namespace, parser)

    # argparse calls sys.exit for --help and its own parse errors; convert
    # that into a return code instead of letting it propagate.
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1

    return _dispatch(namespace, op)


if __name__ == "__main__":
    sys.exit(main())
