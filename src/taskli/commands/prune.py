"""Remove finished items."""

from ..hierarchy import descendant_list_names
from ..storage.lists import list_all_lists
from ..workspace import Workspace
from ._run import undoable
from ._shared import prune_list
from .result import Change, CommandResult


@undoable
def prune(
    ws: Workspace,
    list_name: str,
    prune_all: bool,
    target_given: bool,
) -> CommandResult:
    """Remove done items from one or more lists.

    Parameters
    ----------
    list_name : str
        The primary list to prune.
    prune_all : bool
        When true, also prune descendants (with a target) or every list
        on disk (without one).
    target_given : bool
        Whether an explicit list name was passed on the command line.

    Returns
    -------
    CommandResult
        One message per pruned list and one ``"pruned"`` change per
        removed item (at its pre-prune id), plus every pruned list as
        the tree view unless ``config.silent_prune`` is set.
    """

    names = [list_name]
    if prune_all:
        all_names = list_all_lists(ws.storage_dir)
        if target_given:
            all_names = descendant_list_names(list_name, all_names)
        names.extend(all_names)

    # several names can reach one file, e.g. through a symlink. the
    # workspace gives one object for them, so it is pruned and trashed once.
    loaded = [ws.list(name) for name in names]
    lists = list({id(task_list): task_list for task_list in loaded}.values())

    result = CommandResult()
    if not ws.config.silent_prune:
        result.tree_view = lists

    for task_list in lists:
        removed = prune_list(ws, task_list)
        ws.save(task_list)

        display_name = ws.name(task_list)
        message = f"pruned {len(removed)} item(s) from '{display_name}'."
        result.messages.append(message)
        if removed:
            result.undo_messages.append(message)
        result.changes.extend(
            Change("pruned", item.id, item.text, display_name)
            for item in removed
        )

    return result
