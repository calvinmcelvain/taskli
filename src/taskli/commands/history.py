"""Undo the last command."""

from ..env import NEXT_ID_FILE_NAME, resolve_storage_dir
from ..exceptions import (
    NothingToUndoError,
    TaskliError,
    UndoConflictError,
    UndoInterruptedError,
)
from ..models.lists import TaskliList
from ..storage.lists import list_all_lists, load_list
from ..storage.undo import apply_undo, load_undo, read_file_states
from ._run import locked
from .result import CommandResult


@locked
def undo() -> CommandResult:
    """Revert the file changes of the last recorded command.

    Returns
    -------
    CommandResult
        One message per message recorded for the reverted command, or a
        single generic one when there were none, plus every changed list that
        still exists as the tree view.

    Notes
    -----
    Undoing is not recorded itself, so calling this again steps back
    further. The id counter is reverted too, so the ids of undone items
    are handed out again. Nothing is changed when a file other than the
    counter has changed since the command was recorded. An undo that
    fails partway can be run again.
    """

    storage_dir = resolve_storage_dir()
    entry = load_undo(storage_dir)
    if entry is None:
        raise NothingToUndoError("nothing to undo.")

    # the entry's own names rather than a folder scan's, which can differ
    # in case from the file they reach. the id counter is left out: nobody
    # edits it, and `load_next_id` skips every id in use whatever it says.
    file_names = [name for name in entry.files if name != NEXT_ID_FILE_NAME]
    conflicts = entry.conflicts(read_file_states(storage_dir, file_names))
    if conflicts:
        conflict_names = ", ".join(f"'{name}'" for name in conflicts)
        raise UndoConflictError(
            f"changed since the last recorded command: {conflict_names}; "
            "nothing was undone."
        )

    try:
        apply_undo(storage_dir, entry)
    except OSError as e:
        raise UndoInterruptedError(
            f"could not finish undoing ({e}); some files may already be "
            "restored. Run 'tk --undo' again."
        ) from e

    result = CommandResult(
        messages=[f"undid: {message}" for message in entry.messages]
        or ["undid the last change."]
    )

    # only lists still on disk, since undoing can delete one.
    lists: list[TaskliList] = []
    for name in list_all_lists(storage_dir):
        if f"{name}.json" not in entry.files:
            continue
        try:
            lists.append(load_list(storage_dir, name))
        except TaskliError:
            continue
    result.tree_view = lists or None

    return result
