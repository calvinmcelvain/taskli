"""Add items."""

from collections.abc import Sequence
from typing import NamedTuple

from ..models.items import TaskliItem
from ..models.lists import TaskliList
from ..workspace import Found, LoadErrors, Workspace
from ._run import undoable
from ._shared import per_item, resolve_modifiers, set_view, touched_lists
from .result import Change, CommandResult


class NewItem(NamedTuple):
    text: str
    modifiers: dict[str, object]
    # None takes the parent shared by the call.
    parent_id: str | None = None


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

    searched: list[TaskliList] = []
    load_errors: LoadErrors = []
    if list_name is not None:
        searched = [ws.load_or_create(list_name)]
    elif any(parent is not None for parent in parents):
        searched, load_errors = ws.all_lists()

    # every parent is found before anything is added, since adding and
    # resorting renumber subtasks.
    found_parents: list[tuple[TaskliItem, TaskliList] | None] = [
        (
            None
            if parent is None
            else ws.find_one(searched, load_errors, parent, list_name)
        )
        for parent in parents
    ]

    target: TaskliList | None = None
    if any(found is None for found in found_parents):
        target = ws.load_or_create(list_name or ws.default_list)

    new_ids = ws.new_ids()
    added: list[Found] = []
    for entry, values, found in zip(
        entries, typed, found_parents, strict=True
    ):
        if found is None:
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
