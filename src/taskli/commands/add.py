"""Add items."""

from ..workspace import Workspace
from ._run import undoable
from ._shared import per_item, resolve_modifiers
from .result import Change, CommandResult


@undoable
def add(
    ws: Workspace,
    list_name: str | None,
    texts: list[str],
    modifiers: dict[str, object],
    parent_id: str | None = None,
) -> CommandResult:
    """Add one or more items to a list, creating the list if missing."""

    # resolve before load_or_create so a bad value doesn't leave an empty
    # list file behind.
    raw = dict(modifiers)
    raw.setdefault("priority", ws.config.default_priority.label)
    typed = resolve_modifiers(raw)

    if list_name is not None:
        task_list = ws.load_or_create(list_name)
        parent = None if parent_id is None else task_list.get_item(parent_id)
    else:
        assert parent_id is not None
        lists, load_errors = ws.all_lists()
        parent, task_list = ws.find_one(lists, load_errors, parent_id, None)
    display_name = ws.name(task_list)

    if parent is None:
        new_ids = ws.new_ids()
        added = [
            task_list.add_item(text, per_item(typed), item_id=next(new_ids))
            for text in texts
        ]
    else:
        added = [
            task_list.add_item(text, per_item(typed), parent=parent)
            for text in texts
        ]

    # resort before reading ids back: reindex can renumber new subtasks.
    ws.resort(task_list)

    result = CommandResult(item_view=task_list)
    for item in added:
        result.messages.append(f"added #{item.id} to '{display_name}'.")
        result.changes.append(
            Change("added", item.id, item.text, display_name)
        )

    ws.save(task_list)

    return result
