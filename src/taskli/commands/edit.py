"""Edit items."""

from typing import cast

from ..workspace import Found, Workspace
from ._run import undoable
from ._shared import per_item, resolve_modifiers, set_view, touched_lists
from .result import Change, CommandResult


@undoable
def edit(
    ws: Workspace,
    list_name: str | None,
    item_ids: list[str],
    modifiers: dict[str, object],
    parent_id: str | None = None,
) -> CommandResult:
    """Apply the same modifiers to one or more items.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list. This goes for ``parent_id`` too.
    item_ids : list[str]
        Ids to edit. Failed lookups are tolerated when several are
        given; a single one is an error and saves nothing.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name. The reserved
        ``add_tag`` key appends to each item's existing tags instead of
        replacing them.
    parent_id : str | None, optional
        The id of an existing item to re-nest the item under, or
        ``None`` to leave its position alone. An empty string un-nests
        the item back to the top level, giving a subtask a new global
        id. Valid with a single id only.

    Returns
    -------
    CommandResult
        One message and one ``"updated"`` change per edited item (at its
        post-edit id), one warning per failed id, plus the changed lists
        as the item view, or as the tree view when there are several;
        the exit code is 1 when any id failed.

    Notes
    -----
    Nesting an item under one in another list moves it to that list, and
    adds a warning that doesn't affect the exit code.
    """

    lists, load_errors = ws.search(list_name)

    mods = dict(modifiers)
    add_tag = cast(list[str] | None, mods.pop("add_tag", None))

    # resolve the values before the ids so a bad value fails first, with
    # nothing changed.
    typed = resolve_modifiers(mods)
    resolved, failures = ws.find(lists, item_ids, list_name)
    warnings = ws.settle(failures, load_errors, required=len(item_ids) == 1)

    for _, item, _ in resolved:
        item.edit(per_item(typed))
        if add_tag:
            item.add_tags(add_tag)

    touched = touched_lists(resolved)
    if parent_id is not None:
        # the cli only allows --under with a single id.
        [(given_id, item, source)] = resolved
        target = source
        if not parent_id:
            root_id = None if item.is_root else next(ws.new_ids())
            source.reparent_item(item, None, root_id)
        else:
            parent, target = ws.find_one(
                lists, load_errors, parent_id, list_name
            )
            if target is source:
                source.reparent_item(item, parent)
            else:
                source.remove_item(item)
                target.attach_item(item, parent)

        # every branch keeps the same object, so item.id tracks the
        # renumbering; the resort places the item in default_sort order
        # within its new sibling group, matching add/move/copy. a plain
        # -e deliberately does not resort.
        ws.resort(target)

        if target is not source:
            source_name = ws.name(source)
            target_name = ws.name(target)
            warnings.append(
                f"moved #{given_id} from '{source_name}' to "
                f"'{target_name}' as #{item.id}."
            )
            resolved = [Found(given_id, item, target)]

            # the target is saved first, so an interruption leaves a
            # duplicate rather than losing the item.
            touched = [target, source]

    # built after any resort, so each shows the item's current id.
    result = CommandResult(warnings=warnings, exit_code=1 if failures else 0)
    for _, item, task_list in resolved:
        display_name = ws.name(task_list)
        result.messages.append(f"updated #{item.id} in '{display_name}'.")
        result.changes.append(
            Change("updated", item.id, item.text, display_name)
        )

    ws.save(*touched)
    set_view(result, touched, lists, list_name)

    return result
