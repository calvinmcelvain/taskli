"""The `main` entry point: parse, validate, then run one command."""

import argparse
import functools
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

import argcomplete
from argcomplete.finders import safe_actions

from ..env import resolve_storage_dir
from ..exceptions import TaskliError
from .command import Command
from .modifiers import BindingAppend, join_modifiers
from .output import emit
from .parser import (
    build_parser,
    expand_view,
    resolve_command,
    saved_view_spec,
    validate,
)
from .saved_views import SAVE_VIEW, strip_save_view
from .ui_commands import UI
from .view_commands import replay_last_view

if TYPE_CHECKING:
    from ..models.config import AfterChange, Config


def _report(error: TaskliError) -> int:
    from ._render.messages import render_error

    render_error(str(error))

    return 1


def _handle_errors(func: Callable[..., int]) -> Callable[..., int]:
    @functools.wraps(func)
    def wrapper(*args: object, **kwargs: object) -> int:
        try:
            return func(*args, **kwargs)
        except TaskliError as e:
            return _report(e)

    return wrapper


def _show_banner(command: Command, config: "Config") -> None:
    # a last-view replay already shows the changed items, and the
    # banner's counts would predate the change.
    replays = command.output and config.after_change == "last-view"
    if not (command.banner and config.show_reminders and not replays):
        return None

    from ..commands.agenda import check_reminders
    from ._render.messages import render_reminder

    overdue, due_today = check_reminders()
    if overdue or due_today:
        render_reminder(overdue, due_today)

    return None


@_handle_errors
def _dispatch(
    command: Command,
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> int:
    from ..models.config import Config
    from ..storage.config import load_config

    # an outdated config only loads after --migrate, so it runs on defaults.
    if command.loads_config:
        config = load_config(resolve_storage_dir())
        _show_banner(command, config)
    else:
        config = Config()

    result = command.run(args, config)
    if result is None:
        return 0

    if command.loads_config:
        # reload, since undoing can change the config itself.
        config = load_config(resolve_storage_dir())

    mode: AfterChange = command.output(config) if command.output else "list"
    emit(result, config, mode)
    if mode == "last-view":
        replay_last_view(parser, config)

    return result.exit_code


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    parser = build_parser()
    try:
        # without this argcomplete skips -a, and its completers see no -a.
        safe_actions.add(BindingAppend)
        argcomplete.autocomplete(parser)
        args = parser.parse_args(raw_argv)
        join_modifiers(parser, args)

        if args.path:
            from ..commands.session import storage_path
            from ._render.messages import render_value

            render_value(str(storage_path()))

            return 0

        args = expand_view(parser, args)
        command = resolve_command(args)
        validate(command, args, parser)

        if command is SAVE_VIEW:
            args.view_flags = strip_save_view(raw_argv, parser)
        if command is UI:
            args.resolve_view = functools.partial(saved_view_spec, parser)

    # argparse calls sys.exit for --help and its own parse errors; convert
    # that into a return code instead of letting it propagate.
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1
    except TaskliError as e:
        return _report(e)

    return _dispatch(command, args, parser)
