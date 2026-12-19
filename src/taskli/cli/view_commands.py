"""The default view, the cross-list views, and replaying the last view."""

from argparse import ArgumentParser, Namespace
from typing import TYPE_CHECKING

from ..exceptions import TaskliError
from .command import LIST_GROUP, Command, Flag, list_name
from .modifiers import MODIFIER_FLAGS

if TYPE_CHECKING:
    from ..commands.result import CommandResult
    from ..models.config import Config
    from ..models.query import Filter


def _view_dests() -> list[str]:
    # the namespace slice a default view, --agenda, or --find render reads: the
    # scope flags plus every filter dest and filter-word flag.
    dests = ["list", "all", "planned", "agenda", "find"]
    for spec in MODIFIER_FLAGS.values():
        if spec.filter_dest:
            dests.append(spec.filter_dest)
        dests.extend(arg.dest for arg in spec.args if arg.filter_word)

    return dests


def _record_view(op: str, args: Namespace, config: "Config") -> None:
    from ..commands.session import record_view

    record_view(
        {
            "op": op,
            **{dest: getattr(args, dest) for dest in _view_dests()},
            # the dotted name, so a later sublist_delimiter change can't
            # strand it; no list stays None (with --all, every root).
            "list": list_name(args, config) if args.list else None,
        }
    )

    return None


def _render_agenda(args: Namespace, config: "Config") -> None:
    from ..commands.agenda import agenda
    from ._render.agenda import render_agenda

    due, planned = agenda(args.agenda or None)
    render_agenda(due, planned, config.sublist_delimiter)

    return None


def _render_find(args: Namespace, config: "Config") -> None:
    from ..commands.find import find
    from ._render.find import render_find

    render_find(find(args.find), args.find, config.sublist_delimiter)

    return None


def _run_log(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.stats import done_log
    from ._render.log import render_log

    render_log(done_log(args.log or None), config.sublist_delimiter)

    return None


def _run_stats(args: Namespace, config: "Config") -> "CommandResult | None":
    from ..commands.stats import stats
    from ._render.stats import render_stats

    render_stats(stats(args.stats or None), config.sublist_delimiter)

    return None


def view_filter(args: Namespace) -> "Filter":
    from ..models import registry
    from ..models.query import build_filter

    values: dict[str, list[str]] = {}
    for name in registry.filterable():
        spec = MODIFIER_FLAGS[name]
        dest = spec.filter_dest

        assert dest is not None  # filterable entries set it.

        raw = getattr(args, dest)
        tokens: list[str] = (
            list(raw) if isinstance(raw, list) else [raw] if raw else []
        )
        for arg in spec.args:
            if spec.multi and arg.filter_word and getattr(args, arg.dest):
                tokens.append(arg.filter_word)
        values[name] = tokens

    return build_filter(values)


def _render_view(args: Namespace, config: "Config") -> None:
    from ..commands.lists import has_any_lists
    from ..commands.views import all_views, list_view
    from ._render.lists import render_list_names, render_list_tree
    from ._render.messages import render_hidden, render_message

    item_filter = view_filter(args)

    if not args.list and args.all:
        groups, hidden = all_views(item_filter, args.planned)
        for group in groups:
            render_list_tree(group, config.sublist_delimiter)
        if not groups:
            # all_views returns no groups either for a filter that matched
            # nothing or for genuinely-empty storage; has_any_lists
            # tells the two apart.
            if has_any_lists():
                render_message("no items match the given filter.")
            else:
                render_list_names([])
    else:
        views, hidden = list_view(
            list_name(args, config),
            item_filter,
            args.all,
            args.planned,
        )
        if views:
            render_list_tree(views, config.sublist_delimiter)
        else:
            # no empty-storage case to disambiguate here (unlike the --all
            # branch): a missing target raises before list_view can return
            # no lists, so that always means the filter pruned every list
            # from a --all view.
            render_message("no items match the given filter.")

    if hidden:
        render_hidden(hidden)

    return None


def _run_agenda(args: Namespace, config: "Config") -> "CommandResult | None":
    _render_agenda(args, config)
    _record_view(AGENDA.name, args, config)

    return None


def _run_find(args: Namespace, config: "Config") -> "CommandResult | None":
    _render_find(args, config)
    _record_view(FIND.name, args, config)

    return None


def _check_find(args: Namespace, parser: ArgumentParser) -> None:
    if not args.find.strip():
        parser.error("--find needs text.")

    return None


def _run_view(args: Namespace, config: "Config") -> "CommandResult | None":
    _render_view(args, config)
    _record_view(VIEW.name, args, config)

    return None


def _check_view(args: Namespace, parser: ArgumentParser) -> None:
    if any(not value.strip() for value in args.due):
        parser.error("--due needs a value on the default view.")

    return None


def replay_last_view(parser: ArgumentParser, config: "Config") -> None:
    from ..commands.session import last_view

    view = last_view()
    if not view:
        return None

    # start from every view default, then lay the recorded view over.
    dests = _view_dests()
    args = Namespace(**{dest: parser.get_default(dest) for dest in dests})
    vars(args).update({k: v for k, v in view.items() if k in dests})

    # a replay that can't render (its list was since deleted, or a
    # hand-edited state file holds a value of the wrong shape) just
    # leaves the line output standing.
    try:
        if view.get("op") == VIEW.name:
            _render_view(args, config)
        elif view.get("op") == AGENDA.name:
            _render_agenda(args, config)
        elif view.get("op") == FIND.name:
            _render_find(args, config)
    except (
        TaskliError,
        AttributeError,
        LookupError,
        TypeError,
        ValueError,
    ):
        return None

    return None


AGENDA = Command(
    name="agenda",
    label="--agenda",
    group=LIST_GROUP,
    run=_run_agenda,
    flags=(
        Flag(
            names=("--agenda",),
            dest="agenda",
            kwargs={
                "nargs": "?",
                "const": "",
                "default": None,
                "metavar": "WINDOW",
                "help": (
                    "Show items due across every list, chronologically, then"
                    " planned items starting in WINDOW. WINDOW: today, week,"
                    " overdue, or N (days from today, inclusive); defaults"
                    " to the configured agenda_window."
                ),
            },
        ),
    ),
    banner=False,
    saveable=True,
)

FIND = Command(
    name="find",
    label="--find",
    group=LIST_GROUP,
    run=_run_find,
    flags=(
        Flag(
            names=("--find",),
            dest="find",
            kwargs={
                "default": None,
                "metavar": "TEXT",
                "help": (
                    "Fuzzy-search item text and descriptions across every"
                    " list, best match first. Ignores LIST."
                ),
            },
        ),
    ),
    check=_check_find,
    saveable=True,
)

LOG = Command(
    name="log",
    label="--log",
    group=LIST_GROUP,
    run=_run_log,
    flags=(
        Flag(
            names=("--log",),
            dest="log",
            kwargs={
                "nargs": "?",
                "const": "",
                "default": None,
                "metavar": "WINDOW",
                "help": (
                    "Show completed items across every list and the trash,"
                    " grouped by day, newest first. WINDOW: today, week,"
                    " month, or N (days back); defaults to the configured"
                    " log_window. Ignores LIST."
                ),
            },
        ),
    ),
)

STATS = Command(
    name="stats",
    label="--stats",
    group=LIST_GROUP,
    run=_run_stats,
    flags=(
        Flag(
            names=("--stats",),
            dest="stats",
            kwargs={
                "nargs": "?",
                "const": "",
                "default": None,
                "metavar": "WINDOW",
                "help": (
                    "Summarize completions and overdue trends across every"
                    " list and the trash. WINDOW: today, week, month, or N"
                    " (days back); defaults to the configured log_window."
                    " Ignores LIST."
                ),
            },
        ),
    ),
)

# no flags and no selected_by: it is the fallback when nothing else is chosen.
VIEW = Command(
    name="view",
    label="the default view",
    group=LIST_GROUP,
    run=_run_view,
    modifiers=frozenset(
        {"priority", "tag", "all", "due", "today", "undated", "planned"}
    ),
    check=_check_view,
    saveable=True,
)
