"""The item commands: add, status, edit, details, move, and copy."""

from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from typing import TYPE_CHECKING

from .command import ITEM_GROUP, Command, Flag, dotted_name, list_name
from .modifiers import MODIFIER_FLAGS, BindingAppend
from .output import after_change

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def _modifier_values(op: str, args: Namespace) -> dict[str, object]:
    from ..models import registry

    values: dict[str, object] = {}
    for name, spec in MODIFIER_FLAGS.items():
        if op not in registry.ATTRIBUTES[name].modifier_ops:
            continue
        if name == "tags":
            if args.tag:
                values["tags"] = args.tag
            if op == EDIT.name and args.add_tag:
                values["add_tag"] = args.add_tag
            continue
        if spec.multi:
            dest = spec.filter_dest

            assert dest is not None  # multi specs set it.

            values_list = getattr(args, dest)
            value = values_list[0] if values_list else None
        else:
            value = getattr(args, spec.args[0].dest)
        if value is not None:
            values[name] = value

    return values


def _lookup_name(
    args: Namespace, config: "Config", has_id: bool = True
) -> str | None:
    # None has the command look the ids up in every list.
    if has_id and not args.list:
        return None

    return list_name(args, config)


def _run_add(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.add import NewItem, add

    shared, *own = args.bound
    # _check_add rejects an empty id, so truthiness is safe here.
    items = [
        NewItem(
            " ".join(words),
            _modifier_values(ADD.name, part),
            part.under,
            part.before or part.after,
            bool(part.after),
        )
        for words, part in zip(args.add, own, strict=True)
    ]

    return add(
        _lookup_name(args, config),
        items,
        _modifier_values(ADD.name, shared),
        parent_id=shared.under,
        anchor=shared.before or shared.after,
        after=bool(shared.after),
    )


def _check_anchor(
    before: str | None, after: str | None, parser: ArgumentParser
) -> None:
    # not truthiness checks: --before "" must reach _check_ids, not vanish.
    if before is not None and after is not None:
        parser.error("--before and --after cannot both be given.")

    return _check_ids([i for i in (before, after) if i is not None], parser)


def _check_add(args: Namespace, parser: ArgumentParser) -> None:
    shared, *own = args.bound
    for part in (shared, *own):
        _check_anchor(part.before, part.after, parser)

    for part in own:
        # an item's own anchor replaces the shared one.
        placed = (
            part
            if part.before is not None or part.after is not None
            else shared
        )
        under = part.under if part.under is not None else shared.under
        if under is not None and (
            placed.before is not None or placed.after is not None
        ):
            parser.error("--under cannot be combined with --before/--after.")

    return None


def _run_status(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.status import batch_actions

    return batch_actions(
        _lookup_name(args, config),
        done=args.done,
        undone=args.undone,
        in_progress=args.in_progress,
        remove=args.remove,
    )


def _check_status(args: Namespace, parser: ArgumentParser) -> None:
    # these flags sit outside argparse's exclusive group, so argparse does
    # not catch a second item action.
    if any(c.chosen(args) for c in ITEM_COMMANDS if c is not STATUS):
        others = "/".join(
            c.flags[0].names[0] for c in ITEM_COMMANDS if c is not STATUS
        )
        parser.error(f"{STATUS.label} cannot be combined with {others}.")

    seen: dict[str, str] = {}
    groups = {
        "-d": args.done or [],
        "-i": args.in_progress or [],
        "-u": args.undone or [],
        "-rm": args.remove or [],
    }
    for flag, ids in groups.items():
        for item_id in ids:
            if seen.get(item_id, flag) != flag:
                parser.error(
                    f"id {item_id} given to more than one action flag."
                )
            seen.setdefault(item_id, flag)

    return None


def _run_edit(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.edit import edit

    return edit(
        _lookup_name(args, config),
        args.edit,
        _modifier_values(EDIT.name, args),
        parent_id=args.under,
        anchor=args.before or args.after,
        after=bool(args.after),
    )


def _check_edit(args: Namespace, parser: ArgumentParser) -> None:
    if args.tag and args.add_tag:
        parser.error(
            "--tag and --add-tag cannot both be given; --tag"
            " replaces, --add-tag appends."
        )
    if len(args.edit) > 1:
        # not truthiness checks: --under "" (un-nest) is a value.
        if args.text is not None:
            parser.error("-t/--text takes a single id.")
        if args.under is not None:
            parser.error("--under takes a single id.")

    _check_anchor(args.before, args.after, parser)
    if args.before is not None or args.after is not None:
        if args.under is not None:
            parser.error("--under cannot be combined with --before/--after.")
        if len(args.edit) > 1:
            parser.error("--before/--after take a single id.")

    return None


def _run_details(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.details import item_details
    from ._render.details import render_item_details

    task_list, item = item_details(_lookup_name(args, config), args.details[0])
    render_item_details(task_list, item, config.sublist_delimiter)

    return None


def _transfer(
    transfer: "Callable[[str | None, str, list[str]], CommandResult]",
    values: list[str],
    args: Namespace,
    config: "Config",
) -> "CommandResult":
    target, *ids = values

    return transfer(
        _lookup_name(args, config, bool(ids)),
        dotted_name(target, config),
        ids,
    )


def _run_move(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.transfer import move

    return _transfer(move, args.move, args, config)


def _run_copy(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.transfer import copy

    return _transfer(copy, args.copy, args, config)


def _check_ids(ids: list[str], parser: ArgumentParser) -> None:
    from ..models.ids import id_key

    try:
        [id_key(i) for i in ids]
    except ValueError:
        parser.error("ID must be an item id like 142 or 142.1.")

    return None


def _check_move(args: Namespace, parser: ArgumentParser) -> None:
    return _check_ids(args.move[1:], parser)


def _check_copy(args: Namespace, parser: ArgumentParser) -> None:
    return _check_ids(args.copy[1:], parser)


ADD = Command(
    name="add",
    label="-a/--add",
    group=ITEM_GROUP,
    run=_run_add,
    flags=(
        Flag(
            names=("-a", "--add"),
            dest="add",
            kwargs={
                "nargs": "+",
                "action": BindingAppend,
                "metavar": "TEXT",
                "help": (
                    "Add an item to LIST. Repeatable. Modifiers after an -a"
                    " apply to that item; modifiers before the first -a"
                    " apply to every item."
                ),
            },
        ),
    ),
    modifiers=frozenset(
        {
            "priority",
            "tag",
            "due",
            "start",
            "every",
            "desc",
            "under",
            "before",
            "after",
        }
    ),
    check=_check_add,
    output=after_change,
)

STATUS = Command(
    name="status",
    label="-d/-i/-u/-rm",
    group=ITEM_GROUP,
    run=_run_status,
    flags=(
        Flag(
            names=("-rm", "--remove"),
            dest="remove",
            kwargs={
                "nargs": "+",
                "metavar": "ID",
                "help": (
                    "Remove an item, or items. Removed items go to the trash"
                    " (see --trash and --restore)."
                ),
            },
        ),
        Flag(
            names=("-d", "--done"),
            dest="done",
            kwargs={
                "nargs": "+",
                "metavar": "ID",
                "help": "Mark an item, or items, as done.",
            },
        ),
        Flag(
            names=("-u", "--undone"),
            dest="undone",
            kwargs={
                "nargs": "+",
                "metavar": "ID",
                "help": "Mark an item, or items, as not done.",
            },
        ),
        Flag(
            names=("-i", "--in-progress"),
            dest="in_progress",
            kwargs={
                "nargs": "+",
                "metavar": "ID",
                "help": "Mark an item, or items, as in progress.",
            },
        ),
    ),
    check=_check_status,
    output=after_change,
    exclusive=False,
)

EDIT = Command(
    name="edit",
    label="-e/--edit",
    group=ITEM_GROUP,
    run=_run_edit,
    flags=(
        Flag(
            names=("-e", "--edit"),
            dest="edit",
            kwargs={
                "nargs": "+",
                "metavar": "ID",
                "help": (
                    "Edit an item, or items: text (single ID only),"
                    " priority, tags, due date, start date, recurrence rule,"
                    " or description."
                ),
            },
        ),
    ),
    modifiers=frozenset(
        {
            "priority",
            "tag",
            "add_tag",
            "text",
            "due",
            "start",
            "every",
            "desc",
            "under",
            "before",
            "after",
        }
    ),
    check=_check_edit,
    output=after_change,
)

DETAILS = Command(
    name="details",
    label="-D/--details",
    group=ITEM_GROUP,
    run=_run_details,
    flags=(
        Flag(
            names=("-D", "--details"),
            dest="details",
            kwargs={
                "nargs": 1,
                "metavar": "ID",
                "help": (
                    "Show a task's full detail: description, timestamps,"
                    " subtasks."
                ),
            },
        ),
    ),
)

MOVE = Command(
    name="move",
    label="-mv/--move",
    group=ITEM_GROUP,
    run=_run_move,
    flags=(
        Flag(
            names=("-mv", "--move"),
            dest="move",
            kwargs={
                "nargs": "+",
                "metavar": ("TARGET_LIST", "ID"),
                "help": (
                    "Move item(s) to TARGET_LIST. Omit ID to move every"
                    " item in LIST."
                ),
            },
        ),
    ),
    check=_check_move,
    output=after_change,
)

COPY = Command(
    name="copy",
    label="--copy",
    group=ITEM_GROUP,
    run=_run_copy,
    flags=(
        Flag(
            names=("--copy",),
            dest="copy",
            kwargs={
                "nargs": "+",
                "metavar": ("TARGET_LIST", "ID"),
                "help": (
                    "Copy item(s) to TARGET_LIST. Omit ID to copy every"
                    " item in LIST."
                ),
            },
        ),
    ),
    check=_check_copy,
    output=after_change,
)

# the order is the --help order.
ITEM_COMMANDS: tuple[Command, ...] = (ADD, STATUS, EDIT, DETAILS, MOVE, COPY)
