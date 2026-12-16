"""Edit items."""

from typing import cast

from ..models.items import TaskliItem
from ..workspace import Found, Workspace
from ._run import undoable
from ._shared import (
    per_item,
    require_manual,
    resolve_modifiers,
    set_view,
    touched_lists,
)
from .result import Change, CommandResult


@undoable
def edit(
    ws: Workspace,
    list_name: str | None,
    item_ids: list[str],
    modifiers: dict[str, object],
    parent_id: str | None = None,
    anchor: str | None = None,
    after: bool = False,
) -> CommandResult:
    """Apply the same modifiers to one or more items."""

    if anchor is not None:
        require_manual(ws)
    lists, load_errors = ws.search(list_name)

    mods = dict(modifiers)
    add_tag = cast(list[str] | None, mods.pop("add_tag", None))

    # resolve the values before the ids so a bad value fails first, with
    # nothing changed.
    typed = resolve_modifiers(mods)
    resolved, failures = ws.find(lists, item_ids, list_name)
    warnings = ws.settle(failures, load_errors, required=len(item_ids) == 1)

    # placed before any edit, so a bad anchor leaves every item untouched.
    anchor_item: TaskliItem | None = None
    if anchor is not None:
        anchor_item, _ = ws.find_one(lists, load_errors, anchor, list_name)
        [(_, placed, source)] = resolved
        source.place_item(placed, anchor_item, after=after)

    for _, item, _ in resolved:
        item.edit(per_item(typed))
        if add_tag:
            item.add_tags(add_tag)

    touched = touched_lists(resolved)
    notes: tuple[str, ...] = ()
    if parent_id is not None and anchor_item is None:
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
            notes = (
                f"moved from '{ws.name(source)}', where it was #{given_id}",
            )
            resolved = [Found(given_id, item, target)]

            # the target is saved first, so an interruption leaves a
            # duplicate rather than losing the item.
            touched = [target, source]

    # built after any resort, so each shows the item's current id.
    result = CommandResult(warnings=warnings, exit_code=1 if failures else 0)
    for _, item, task_list in resolved:
        display_name = ws.name(task_list)
        result.changes.append(
            Change("updated", item.id, item.text, display_name, notes)
        )

    ws.save(*touched)
    set_view(result, touched, lists, list_name)

    return result
