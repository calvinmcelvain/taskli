"""The modifier flags, their binding to each -a, and argcomplete callbacks."""

import argparse
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

from ..env import resolve_storage_dir, scan_list_names
from ..models.attributes import Color, Priority
from .command import Flag

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..models.query import Criterion


class ModifierSpec(NamedTuple):
    args: tuple[Flag, ...]
    filter_dest: str | None = None
    multi: bool = False
    to_criteria: "Callable[[str], tuple[Criterion, ...]] | None" = None


def complete_start_keywords(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: keyword tokens accepted by --start."""

    from ..models.dates import DUE_DATE_KEYWORDS, WEEKDAY_INDEX

    return [*DUE_DATE_KEYWORDS, *WEEKDAY_INDEX, "none"]


def complete_every_keywords(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: keyword tokens accepted by --every."""

    from ..models.dates import INTERVAL_DAYS, WEEKDAY_INDEX

    return [*INTERVAL_DAYS, *WEEKDAY_INDEX, "none"]


def complete_due_keywords(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: keyword tokens accepted by --due."""

    keywords = complete_start_keywords(prefix, parsed_args)
    if not (
        getattr(parsed_args, "add", None) or getattr(parsed_args, "edit", None)
    ):
        keywords.append("overdue")

    return keywords


def complete_list_names(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: existing list names for the LIST positional."""

    from ..storage.view_names import read_view_names

    storage_dir = resolve_storage_dir()
    views = [f"@{name}" for name in read_view_names(storage_dir)]

    return [*scan_list_names(storage_dir), *views]


def complete_view_names(
    prefix: str, parsed_args: argparse.Namespace, **kwargs: object
) -> list[str]:
    """argcomplete callback: saved view names."""

    from ..storage.view_names import read_view_names

    return read_view_names(resolve_storage_dir())


def _due_criteria(token: str) -> "tuple[Criterion, ...]":
    from ..models.query import due_to_criteria

    return due_to_criteria(token)


MODIFIER_FLAGS: dict[str, ModifierSpec] = {
    "priority": ModifierSpec(
        args=(
            Flag(
                names=("-p", "--priority"),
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
            Flag(
                names=("--tag",),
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
            Flag(
                names=("--add-tag",),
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
            Flag(
                names=("--due",),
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
                        " bare --due clears the due date. With -a, it"
                        " drops a due date given before the first -a."
                        " Filtering also accepts 'overdue' and"
                        " 'none' (items with no due date), and may"
                        " repeat (values OR together)."
                    ),
                },
                completer=complete_due_keywords,
            ),
            Flag(
                names=("--today",),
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
            Flag(
                names=("--undated",),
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
        to_criteria=_due_criteria,
    ),
    "start_date": ModifierSpec(
        args=(
            # first, since `_modifier_values` reads the first arg's dest.
            Flag(
                names=("--start",),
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
                        " 'none', \"\" or a bare --start clears it. With -a,"
                        " it drops a start date given before the first -a."
                    ),
                },
                completer=complete_start_keywords,
            ),
            Flag(
                names=("--planned",),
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
    "recurrence": ModifierSpec(
        args=(
            Flag(
                names=("--every",),
                dest="every",
                kwargs={
                    "type": str,
                    "nargs": "?",
                    "const": "",
                    "default": None,
                    "metavar": "RULE",
                    "help": (
                        "Repeat an item. -a/-e only. Marking it done adds"
                        " the next one. Accepts: day, week, a weekday name,"
                        " 'N days', 'N weeks'. With -e, 'none', \"\" or a"
                        " bare --every stops it. With -a, it drops a rule"
                        " given before the first -a."
                    ),
                },
                completer=complete_every_keywords,
            ),
        ),
    ),
    "text": ModifierSpec(
        args=(
            Flag(
                names=("-t", "--text"),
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
            Flag(
                names=("--desc",),
                dest="desc",
                kwargs={
                    "type": str,
                    "nargs": "?",
                    "const": "",
                    "default": None,
                    "metavar": "TEXT",
                    "help": (
                        "Set an item's description. -a/-e only. With -e,"
                        " a bare --desc, \"\" or 'none' clears it. With -a,"
                        " it drops a description given before the first -a."
                    ),
                },
            ),
        ),
    ),
    "color": ModifierSpec(
        args=(
            Flag(
                names=("--color",),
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

SCOPE_FLAGS: tuple[Flag, ...] = (
    Flag(
        names=("--all",),
        dest="all",
        kwargs={
            "action": "store_true",
            "help": (
                "Used to prune or view across multiple lists. See"
                " documentation for examples."
            ),
        },
    ),
    Flag(
        names=("--under",),
        dest="under",
        kwargs={
            "default": None,
            "metavar": "ID",
            "help": (
                "With -a, add the new item under item ID, in that item's"
                " list if LIST is omitted. With -e (one item only), nest"
                " the item and its subtasks under item ID, moving it to"
                ' that item\'s list if LIST is omitted; pass "" to'
                " un-nest to the top level."
            ),
        },
    ),
    Flag(
        names=("--before",),
        dest="before",
        kwargs={
            "default": None,
            "metavar": "ID",
            "help": (
                "With -a, add the new item just before item ID, in that"
                " item's list and under its parent. With -e (one item only),"
                " move the item to just before its sibling ID. Needs"
                " default_sort manual."
            ),
        },
    ),
    Flag(
        names=("--after",),
        dest="after",
        kwargs={
            "default": None,
            "metavar": "ID",
            "help": (
                "Like --before, but just after item ID. Needs default_sort"
                " manual."
            ),
        },
    ),
)


def _modifier_dests() -> list[str]:
    return [
        *(flag.dest for flag in SCOPE_FLAGS),
        *(f.dest for spec in MODIFIER_FLAGS.values() for f in spec.args),
    ]


def _take_modifiers(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> argparse.Namespace:
    taken = argparse.Namespace()
    for dest in _modifier_dests():
        setattr(taken, dest, getattr(args, dest))
        setattr(args, dest, parser.get_default(dest))

    return taken


class BindingAppend(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[Any] | None,
        option_string: str | None = None,
    ) -> None:
        setattr(
            namespace,
            self.dest,
            [*(getattr(namespace, self.dest) or []), values],
        )
        # the values seen so far belong to the previous -a, or are shared.
        namespace.bound = [
            *getattr(namespace, "bound", []),
            _take_modifiers(parser, namespace),
        ]

        return None


def join_modifiers(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    if not args.add:
        return None

    # args.bound is [shared, item 1, item 2, ...].
    args.bound = [*args.bound, _take_modifiers(parser, args)]
    for dest in _modifier_dests():
        default = parser.get_default(dest)
        values = [getattr(part, dest) for part in args.bound]
        # the defaults are the parser's own lists, so build new ones.
        if isinstance(default, list):
            joined: object = [item for value in values for item in value]
        else:
            joined = next(
                (value for value in reversed(values) if value != default),
                default,
            )
        setattr(args, dest, joined)

    return None
