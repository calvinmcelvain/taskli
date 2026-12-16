"""Add items."""

from collections.abc import Sequence
from typing import NamedTuple

from ..models.items import TaskliItem
from ..models.lists import TaskliList
from ..workspace import Found, LoadErrors, Workspace
from ._run import undoable
from ._shared import (
    per_item,
    require_manual,
    resolve_modifiers,
    set_view,
    touched_lists,
)
from .result import Change, CommandResult


class NewItem(NamedTuple):
    text: str
    modifiers: dict[str, object]
    # None takes the parent shared by the call.
    parent_id: str | None = None
    # None takes the anchor shared by the call, and after comes with it.
    anchor: str | None = None
    after: bool = False


def _merge(
    shared: dict[str, object], own: dict[str, object]
) -> dict[str, object]:
    """Overlay an item's own modifiers on the shared ones, merging tags."""

    merged = {**shared, **own}
    shared_tags = shared.get("tags")
    own_tags = own.get("tags")
    if isinstance(shared_tags, list) and isinstance(own_tags, list):
        merged["tags"] = list(dict.fromkeys([*shared_tags, *own_tags]))

    return merged


@undoable
def add(
    ws: Workspace,
    list_name: str | None,
    items: Sequence[str | NewItem],
    modifiers: dict[str, object],
    parent_id: str | None = None,
    anchor: str | None = None,
    after: bool = False,
) -> CommandResult:
    """Add items, creating the list they go to if missing."""

    entries = [
        NewItem(item, {}) if isinstance(item, str) else item for item in items
    ]

    # resolve before load_or_create so a bad value doesn't leave an empty
    # list file behind.
    shared = resolve_modifiers(
        {"priority": ws.config.default_priority.label, **modifiers}
    )
    typed = [
        _merge(shared, resolve_modifiers(entry.modifiers)) for entry in entries
    ]
    parents = [
        parent_id if entry.parent_id is None else entry.parent_id
        for entry in entries
    ]
    # an item's own anchor brings its own after.
    anchors = [
        (
            (entry.anchor, entry.after)
            if entry.anchor is not None
            else (anchor, after)
        )
        for entry in entries
    ]
    anchored = any(anchor_id is not None for anchor_id, _ in anchors)
    if anchored:
        require_manual(ws)

    searched: list[TaskliList] = []
    load_errors: LoadErrors = []
    if list_name is not None:
        # an anchor can't be in a new list, so don't leave an empty file
        # behind when it isn't found.
        only_anchors = anchored and all(
            anchor_id is not None for anchor_id, _ in anchors
        )
        searched = [
            (
                ws.list(list_name)
                if only_anchors
                else ws.load_or_create(list_name)
            )
        ]
    elif anchored or any(parent is not None for parent in parents):
        searched, load_errors = ws.all_lists()

    # every parent and anchor is found before anything is added, since
    # adding and resorting renumber subtasks.
    found_parents: list[tuple[TaskliItem, TaskliList] | None] = []
    found_anchors: list[tuple[TaskliItem, TaskliList] | None] = []
    for parent_ref, (anchor_ref, _) in zip(parents, anchors, strict=True):
        found_anchors.append(
            None
            if anchor_ref is None
            else ws.find_one(searched, load_errors, anchor_ref, list_name)
        )
        found_parents.append(
            None
            if parent_ref is None or anchor_ref is not None
            else ws.find_one(searched, load_errors, parent_ref, list_name)
        )

    target: TaskliList | None = None
    if any(
        parent is None and beside is None
        for parent, beside in zip(found_parents, found_anchors, strict=True)
    ):
        target = ws.load_or_create(list_name or ws.default_list)

    new_ids = ws.new_ids()
    added: list[Found] = []
    # the last item placed after each anchor, so several keep their order.
    last_after: dict[int, TaskliItem] = {}
    for entry, values, found, beside, (_, is_after) in zip(
        entries, typed, found_parents, found_anchors, anchors, strict=True
    ):
        if beside is not None:
            anchor_item, anchor_list = beside
            previous = last_after.get(id(anchor_item), anchor_item)
            item = anchor_list.add_beside(
                entry.text,
                per_item(values),
                previous if is_after else anchor_item,
                after=is_after,
                item_id=next(new_ids) if anchor_item.is_root else None,
            )
            if is_after:
                last_after[id(anchor_item)] = item
            added.append(Found(item.id, item, anchor_list))
        elif found is None:
            assert target is not None
            item = target.add_item(
                entry.text, per_item(values), item_id=next(new_ids)
            )
            added.append(Found(item.id, item, target))
        else:
            parent, parent_list = found
            item = parent_list.add_item(
                entry.text, per_item(values), parent=parent
            )
            added.append(Found(item.id, item, parent_list))

    touched = touched_lists(added)
    # resort before reading ids back: reindex can renumber new subtasks.
    ws.resort(*touched)

    result = CommandResult()
    for _, item, task_list in added:
        result.changes.append(
            Change("added", item.id, item.text, ws.name(task_list))
        )
    set_view(result, touched, touched, list_name)

    ws.save(*touched)

    return result
