"""Move and copy items between lists."""

from ..models.lists import TaskliList
from ..workspace import Found, Workspace
from ._run import undoable
from ._shared import touched_lists
from .result import Change, CommandResult


def _resolve_transfer(
    ws: Workspace,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
) -> tuple[list[Found], TaskliList, CommandResult]:
    """Find the items and target of a move or copy, and start its result."""

    # without this, every item in every list would be moved or copied.
    assert list_name is not None or item_ids
    lists, load_errors = ws.search(list_name)

    # top-level ids only; each child subtree travels with its root. an id
    # used twice fails once.
    ids = item_ids or list(
        dict.fromkeys(item.id for source in lists for item in source.items)
    )
    resolved, failures = ws.find(lists, ids, list_name, drop_covered=True)
    result = CommandResult(
        warnings=ws.settle(failures, load_errors),
        exit_code=1 if failures else 0,
    )

    # last, since it can create the target. the workspace returns the
    # searched object when the target is one of the lists searched.
    target = ws.load_or_create(target_name)
    result.item_view = target

    return resolved, target, result


@undoable
def move(
    ws: Workspace,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
) -> CommandResult:
    """Move items to the top level of a list, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The source list, or ``None`` to find each id in any list. Only
        valid as ``None`` with ``item_ids``.
    target_name : str
        The destination list, created if missing. It may also be a
        source.
    item_ids : list[str]
        Ids to move; empty moves every item in the source.

    Returns
    -------
    CommandResult
        One message per moved id, one ``"moved"`` change per moved item
        (at its id in the target), one warning per failed id, plus the
        target list as the item view; the exit code is 1 when any id
        failed.

    Notes
    -----
    A top-level item keeps its id, unless the target already has another
    item with that id. A subtask gets a new one.
    """

    resolved, target, result = _resolve_transfer(
        ws, list_name, target_name, item_ids
    )
    target_display_name = ws.name(target)

    new_ids = ws.new_ids()
    for item_id, item, source in resolved:
        # an interrupted move or a file copied by hand can leave the same
        # id in both lists.
        keeps_id = item.is_root and not any(
            other.id == item.id and other is not item for other in target.items
        )
        source.move_item(item, target, None if keeps_id else next(new_ids))
        display_name = ws.name(source)
        result.messages.append(
            f"moved #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )
        result.changes.append(
            Change("moved", item.id, item.text, target_display_name)
        )

    ws.resort(target)

    # save the target first, so an interrupted move leaves a duplicate
    # rather than losing the item.
    sources = [s for s in touched_lists(resolved) if s is not target]
    ws.save(target, *sources)

    return result


@undoable
def copy(
    ws: Workspace,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
) -> CommandResult:
    """Copy items to the top level of a list, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The source list, or ``None`` to find each id in any list. Only
        valid as ``None`` with ``item_ids``.
    target_name : str
        The destination list, created if missing. It may also be a
        source.
    item_ids : list[str]
        Ids to copy; empty copies every item in the source.

    Returns
    -------
    CommandResult
        One message per copied id, one ``"copied"`` change per copied
        item (at its new id in the target), one warning per failed id,
        plus the target list as the item view; the exit code is 1 when
        any id failed.
    """

    resolved, target, result = _resolve_transfer(
        ws, list_name, target_name, item_ids
    )
    target_display_name = ws.name(target)

    new_ids = ws.new_ids()
    for item_id, item, source in resolved:
        new_id = next(new_ids)
        target.copy_item(item, new_id)
        display_name = ws.name(source)
        result.messages.append(
            f"copied #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )
        result.changes.append(
            Change("copied", new_id, item.text, target_display_name)
        )

    ws.resort(target)
    ws.save(target)

    return result
