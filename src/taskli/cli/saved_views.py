"""The --save-view, --drop-view, and --views commands."""

import shlex
from argparse import ArgumentParser, Namespace
from typing import TYPE_CHECKING

from .command import SAVED_VIEWS_GROUP, Command, Flag
from .modifiers import complete_view_names

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config


def strip_save_view(argv: list[str], parser: ArgumentParser) -> str:
    # private, but the only exact list of the parser's options
    options = parser._option_string_actions
    kept: list[str] = []
    skip = False
    for token in argv:
        if skip:
            skip = False
            continue

        # a value can't start with "--" except after "=".
        head, equals, _ = token.partition("=")
        if head.startswith("--") and len(head) > 2 and head not in options:
            full = sorted(o for o in options if o.startswith(head))
            if full:
                parser.error(
                    f"spell out '{head}' as '{full[0]}' to save a view."
                )

        if head == "--save-view":
            skip = not equals
            continue

        kept.append(token)

    return shlex.join(kept)


def _run_save_view(
    args: Namespace, config: "Config"
) -> "CommandResult | None":
    from ..commands.saved_views import save_view

    return save_view(args.save_view, args.view_flags)


def _run_drop_view(
    args: Namespace, config: "Config"
) -> "CommandResult | None":
    from ..commands.saved_views import drop_view

    return drop_view(args.drop_view)


def _run_views(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.saved_views import list_views
    from ._render.saved_views import render_views

    render_views(list_views())

    return None


VIEW_FLAGS: tuple[Flag, ...] = (
    Flag(
        names=("--view",),
        dest="view",
        kwargs={
            "default": None,
            "metavar": "NAME",
            "help": (
                "Run the saved view NAME, like @NAME. A LIST given here"
                " replaces the view's; other flags merge with the view's, and"
                " the command line wins."
            ),
        },
        completer=complete_view_names,
    ),
)

SAVE_VIEW = Command(
    name="save-view",
    label="--save-view",
    group=SAVED_VIEWS_GROUP,
    run=_run_save_view,
    flags=(
        Flag(
            names=("--save-view",),
            dest="save_view",
            kwargs={
                "default": None,
                "metavar": "NAME",
                "help": (
                    "Save the view flags on the command line (the default"
                    " view, --agenda, or --find) as NAME, replacing any"
                    " earlier one. Run it with @NAME or --view NAME."
                ),
            },
        ),
    ),
)

DROP_VIEW = Command(
    name="drop-view",
    label="--drop-view",
    group=SAVED_VIEWS_GROUP,
    run=_run_drop_view,
    flags=(
        Flag(
            names=("--drop-view",),
            dest="drop_view",
            kwargs={
                "default": None,
                "metavar": "NAME",
                "help": "Remove the saved view NAME.",
            },
            completer=complete_view_names,
        ),
    ),
)

VIEWS = Command(
    name="views",
    label="--views",
    group=SAVED_VIEWS_GROUP,
    run=_run_views,
    flags=(
        Flag(
            names=("--views",),
            dest="views",
            kwargs={
                "action": "store_true",
                "help": "List the saved views.",
            },
        ),
    ),
)
