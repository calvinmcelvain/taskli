"""Change item status and apply combined actions."""

from .. import clock
from ..exceptions import TaskliError
from ..models.items import TaskliItem
from ..models.trash import TrashEntry
from ..workspace import Workspace
from ._run import undoable
from ._shared import set_view, touched_lists
from .result import Change, CommandResult


@undoable
def batch_actions(
    ws: Workspace,
    list_name: str | None,
    *,
    done: list[str] | None = None,
    undone: list[str] | None = None,
    in_progress: list[str] | None = None,
    remove: list[str] | None = None,
) -> CommandResult:
    """Apply status marks and removals in a single pass.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list.
    done, undone, in_progress : list[str] | None
        Ids to mark done / not done / in progress, respectively.
    remove : list[str] | None
        Ids to move to the trash, each with its whole subtree.

    Returns
    -------
    CommandResult
        One message and one change per acted-on id (at the id as given,
        before any removal), one warning per failed id, plus the changed
        lists as the item view, or as the tree view when there are
        several; the exit code is 1 when any id failed.

    Notes
    -----
    Every id is looked up before anything is changed. Marks are applied
    before removals, so an item that is marked and then removed goes to
    the trash with its new status. An id under both a mark flag and
    ``remove`` (only possible via distinct raw strings, as
    ``-d 1.1 -rm 1``) is honoured for both -- the CLI rejects the same
    raw string under two flags before this is called.

    The trash is written before the lists, so an interrupted removal
    leaves a duplicate rather than losing the item.
    """

    marks = [
        (TaskliItem.mark_done, "done", done or []),
        (TaskliItem.mark_in_progress, "in progress", in_progress or []),
        (TaskliItem.mark_undone, "not done", undone or []),
    ]

    lists, load_errors = ws.search(list_name)

    marked = []
    failures: list[TaskliError] = []
    for mark, label, ids in marks:
        resolved, failed = ws.find(lists, ids, list_name)
        marked.append((mark, label, resolved))
        failures.extend(failed)
    removed, failed = ws.find(
        lists, remove or [], list_name, drop_covered=True
    )
    failures.extend(failed)

    result = CommandResult(
        warnings=ws.settle(failures, load_errors),
        exit_code=1 if failures else 0,
    )
    touched = touched_lists(
        [found for _, _, resolved in marked for found in resolved] + removed
    )

    for mark, label, resolved in marked:
        for item_id, item, task_list in resolved:
            mark(item)
            display_name = ws.name(task_list)
            result.messages.append(
                f"marked #{item_id} {label} in '{display_name}'."
            )
            result.changes.append(
                Change(label, item_id, item.text, display_name)
            )

    # build every entry before the first removal, since each removal
    # renumbers the subtasks left behind.
    removed_at = clock.now()
    entries = [
        TrashEntry.from_item(task_list, item, removed_at)
        for _, item, task_list in removed
    ]
    ws.send_to_trash(entries)

    for item_id, item, task_list in removed:
        task_list.remove_item(item)
        display_name = ws.name(task_list)
        result.messages.append(f"removed #{item_id} from '{display_name}'.")
        result.changes.append(
            Change("removed", item_id, item.text, display_name)
        )

    ws.save(*touched)
    set_view(result, touched, lists, list_name)

    return result
