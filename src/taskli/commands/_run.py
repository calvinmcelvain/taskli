"""The decorators that run a command under the lock."""

from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Concatenate

from ..env import resolve_storage_dir
from ..exceptions import TaskliError
from ..models.undo import FileState
from ..storage.config import load_config
from ..storage.lock import storage_lock
from ..storage.undo import read_file_states, record_undo
from ..workspace import Workspace
from .result import CommandResult


def locked[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Run the whole of ``func`` while holding the storage lock."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with storage_lock(resolve_storage_dir()):
            return func(*args, **kwargs)

    return wrapper


def undoable[**P](
    func: Callable[Concatenate[Workspace, P], CommandResult],
) -> Callable[P, CommandResult]:
    """Run ``func`` on a workspace under the lock, recording it for undo."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> CommandResult:
        storage_dir = resolve_storage_dir()
        with storage_lock(storage_dir):
            # create a missing config now, so it isn't recorded as a file
            # the command created.
            config = load_config(storage_dir)
            before = read_file_states(storage_dir)

            try:
                result = func(Workspace(storage_dir, config), *args, **kwargs)
            except BaseException:
                # a failed or interrupted command can leave changes behind.
                _record_changes(storage_dir, before, [])
                raise

            messages = [
                change.summary for change in result.changes
            ] or result.messages
            if not _record_changes(storage_dir, before, messages):
                result.warnings.append(
                    "could not save the full undo history; 'tk --undo' may "
                    "revert only part of this command, or an earlier one."
                )

            return result

    return wrapper


def _undo_depth(storage_dir: Path) -> int | None:
    """Return the configured undo depth, or None if the config won't load."""

    try:
        return load_config(storage_dir).undo_depth
    except (OSError, TaskliError):
        return None


def _record_changes(
    storage_dir: Path,
    before: dict[str, FileState | None],
    messages: list[str],
) -> bool:
    """Record the changes since ``before``, returning whether it worked."""

    # read after the command, so a new depth applies at once.
    depth = _undo_depth(storage_dir)
    if depth is None:
        return False

    return record_undo(storage_dir, before, messages, depth)
