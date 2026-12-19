"""The command table, the argparse parser, and command validation."""

import argparse
import contextlib
import io
import shlex
from typing import TYPE_CHECKING

from ..__version__ import __version__
from .command import (
    CONFIG_GROUP,
    ITEM_GROUP,
    LIST_GROUP,
    SAVED_VIEWS_GROUP,
    Command,
    Flag,
    Group,
    list_name,
)
from .config import CONFIG
from .history_commands import RESTORE, TRASH, UNDO
from .item_commands import ITEM_COMMANDS
from .list_commands import COLOR, DELETE, LISTS, NEW, PRUNE, RENAME
from .migrate import MIGRATE
from .modifiers import (
    MODIFIER_FLAGS,
    SCOPE_FLAGS,
    complete_list_names,
    join_modifiers,
)
from .saved_views import DROP_VIEW, SAVE_VIEW, VIEW_FLAGS, VIEWS
from .ui_commands import UI
from .view_commands import AGENDA, FIND, LOG, STATS, VIEW, view_filter

if TYPE_CHECKING:
    from ..models.config import Config
    from ..tui.state import ViewSpec

# the order is the --help order. COLOR comes after the other list commands
# because --new also takes --color.
COMMANDS: tuple[Command, ...] = (
    NEW,
    DELETE,
    LISTS,
    PRUNE,
    RENAME,
    MIGRATE,
    AGENDA,
    FIND,
    LOG,
    STATS,
    UI,
    TRASH,
    RESTORE,
    UNDO,
    COLOR,
    *ITEM_COMMANDS,
    CONFIG,
    SAVE_VIEW,
    DROP_VIEW,
    VIEWS,
    VIEW,
)


def _add_flag(container: argparse._ActionsContainer, flag: Flag) -> None:
    action = container.add_argument(*flag.names, dest=flag.dest, **flag.kwargs)
    if flag.completer:
        action.completer = flag.completer  # type: ignore[attr-defined]

    return None


def _add_commands(
    parser: argparse.ArgumentParser,
    group: Group,
    section: argparse._ArgumentGroup | None = None,
) -> None:
    section = section or parser.add_argument_group(
        group.title, group.description
    )
    exclusive = section.add_mutually_exclusive_group()

    for command in COMMANDS:
        if command.group != group:
            continue
        for flag in command.flags:
            _add_flag(exclusive if command.exclusive else section, flag)

    return None


def add_modifiers(parser: argparse.ArgumentParser) -> None:
    modifiers = parser.add_argument_group(
        "Modifiers", "Add to list or item action args to change behavior."
    )

    for spec in MODIFIER_FLAGS.values():
        for flag in spec.args:
            _add_flag(modifiers, flag)
    for flag in SCOPE_FLAGS:
        _add_flag(modifiers, flag)

    return None


def build_parser() -> argparse.ArgumentParser:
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
    list_action.completer = complete_list_names  # type: ignore[attr-defined]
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

    _add_commands(parser, LIST_GROUP)
    _add_commands(parser, ITEM_GROUP)
    add_modifiers(parser)
    _add_commands(parser, CONFIG_GROUP)

    saved_views = parser.add_argument_group(
        SAVED_VIEWS_GROUP.title, SAVED_VIEWS_GROUP.description
    )
    for flag in VIEW_FLAGS:
        _add_flag(saved_views, flag)
    _add_commands(parser, SAVED_VIEWS_GROUP, saved_views)

    return parser


def _view_name(args: argparse.Namespace) -> str:
    if args.view:
        return str(args.view)
    if args.list and args.list.startswith("@"):
        return str(args.list[1:])

    return ""


def _parse_saved_view(
    parser: argparse.ArgumentParser, name: str
) -> argparse.Namespace:
    from ..commands.saved_views import view_flags

    stored = parser.parse_args(shlex.split(view_flags(name)))
    join_modifiers(parser, stored)
    if _view_name(stored):
        parser.error(f"saved view '{name}' can't use another view.")

    return stored


def expand_view(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> argparse.Namespace:
    name = _view_name(args)
    # saving rejects a view in validate, so leave the args as typed.
    if not name or SAVE_VIEW.chosen(args):
        return args
    if args.view and args.list and args.list.startswith("@"):
        parser.error("give one saved view, not --view and @NAME.")

    stored = _parse_saved_view(parser, name)
    merged = argparse.Namespace(**vars(stored))
    merged.viewed = True
    for dest, value in vars(args).items():
        default = parser.get_default(dest)
        # no non-list flag defaults to a value a user can type, so only a
        # store_true flag (--all) can't be turned off over a view.
        # without --view, the list is the @NAME token.
        if dest == "view" or value == default:
            continue
        if dest == "list" and not args.view:
            continue

        if isinstance(default, list):
            setattr(merged, dest, [*getattr(stored, dest, []), *value])
        else:
            setattr(merged, dest, value)

    return merged


def saved_view_spec(
    parser: argparse.ArgumentParser, name: str, config: "Config"
) -> "ViewSpec":
    from ..exceptions import UnsupportedViewError
    from ..tui.state import ViewSpec

    # parser.error prints usage and exits; the TUI needs a catchable error.
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            stored = _parse_saved_view(parser, name)
            command = resolve_command(stored)
    except SystemExit:
        raise UnsupportedViewError(name) from None

    if command is AGENDA:
        return ViewSpec("agenda", window=stored.agenda or None)
    if command is FIND:
        return ViewSpec("find", text=stored.find)
    if command is not VIEW:
        raise UnsupportedViewError(name)

    item_filter = view_filter(stored)
    if not stored.list and stored.all:
        return ViewSpec("all", item_filter=item_filter, planned=stored.planned)

    return ViewSpec(
        "list",
        list_name=list_name(stored, config),
        item_filter=item_filter,
        planned=stored.planned,
        include_descendants=stored.all,
    )


def resolve_command(args: argparse.Namespace) -> Command:
    if SAVE_VIEW.chosen(args):
        return SAVE_VIEW

    # non-exclusive first: -a x -d 1 must reach STATUS, whose check rejects
    # the pair.
    candidates = sorted(COMMANDS, key=lambda c: c.exclusive)
    chosen: list[Command] = []
    for group in (LIST_GROUP, ITEM_GROUP, CONFIG_GROUP, SAVED_VIEWS_GROUP):
        matches = (c for c in candidates if c.group == group)
        chosen.extend([c for c in matches if c.chosen(args)][:1])

    # if no option (w/ exception of modifiers), default is view.
    if not chosen:
        return VIEW

    # only allow one option. take first & warn.
    winner, *others = chosen
    if others:
        from ._render.messages import render_warning

        ignored = ", ".join(c.group.label for c in others)
        render_warning(
            f"multiple option groups given; using {winner.group.label} "
            f"('{winner.name}'), ignoring {ignored}."
        )

    return winner


def _reject_modifiers(
    command: Command,
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    flags = {
        flag.dest: flag.names[-1]
        for flag in (
            *SCOPE_FLAGS,
            *(f for spec in MODIFIER_FLAGS.values() for f in spec.args),
        )
    }
    for dest in sorted(flags.keys() - command.modifiers):
        # not a truthiness check: a bare --desc / --under "" is "".
        if getattr(args, dest) not in (None, [], False):
            parser.error(f"{flags[dest]} is not valid with {command.label}.")

    return None


def _reject_multi_values(
    command: Command,
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    from ..models import registry

    # set only by -a, which takes one value per item.
    parts = getattr(args, "bound", [args])
    for name, spec in MODIFIER_FLAGS.items():
        if not spec.multi:
            continue
        if command.name not in registry.ATTRIBUTES[name].modifier_ops:
            continue
        dest = spec.filter_dest

        assert dest is not None  # multi specs set it.

        if any(len(getattr(part, dest)) > 1 for part in parts):
            parser.error(
                f"{command.label} takes one {spec.args[0].names[0]} value."
            )

    return None


def validate(
    command: Command,
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    if command is SAVE_VIEW:
        # the saved flags must be valid for the view they name.
        if args.view or (args.list and args.list.startswith("@")):
            parser.error("a view can't use another view.")

        inner_args = argparse.Namespace(**{**vars(args), "save_view": None})
        inner = resolve_command(inner_args)
        if not inner.saveable:
            parser.error(
                "only the default view, --agenda, and --find can be saved."
            )

        validate(inner, inner_args, parser)

        return None

    if getattr(args, "viewed", False) and not command.saveable:
        parser.error("a saved view runs only with view flags.")

    if command.check:
        command.check(args, parser)
    _reject_modifiers(command, args, parser)
    _reject_multi_values(command, args, parser)

    return None
