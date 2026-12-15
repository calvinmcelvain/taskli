"""List the trash and restore items from it."""

from ..env import resolve_storage_dir
from ..models.lists import TaskliList
from ..models.trash import TrashEntry
from ..storage.ids import root_ids
from ..storage.trash import load_trash
from ..workspace import Workspace
from ._run import undoable
from .result import Change, CommandResult


def trash_entries() -> list[TrashEntry]:
    """Return every entry in the trash."""

    return load_trash(resolve_storage_dir()).entries


@undoable
def restore(ws: Workspace, numbers: list[str]) -> CommandResult:
    """Put items from the trash back in the lists they came from."""

    taken, unknown = ws.trash.take(numbers)

    result = CommandResult(
        warnings=[f"no item numbered {n} in the trash." for n in unknown],
        exit_code=1 if unknown else 0,
    )
    if not taken:
        return result

    # entries can spell one list's name differently, e.g. in another case.
    # the workspace gives those one object, or saving both would lose
    # changes.
    lists: dict[str, TaskliList] = {}
    for name in dict.fromkeys(entry.list_name for entry in taken):
        lists[name] = ws.load_or_create(name)
    affected = list(
        {id(task_list): task_list for task_list in lists.values()}.values()
    )

    used_ids = root_ids(ws.storage_dir)
    new_ids = ws.new_ids()

    # trash order puts a parent before a child removed earlier, so the
    # child finds it when both are restored together.
    for entry in taken:
        item = entry.item
        task_list = lists[entry.list_name]
        parent = entry.find_parent(task_list)
        if parent is not None:
            task_list.attach_item(item, parent)
            continue

        keeps_id = item.is_root and int(item.id) not in used_ids
        task_list.attach_item(item, None, None if keeps_id else next(new_ids))
        used_ids.add(int(item.id))

    # resort before reading ids back: reindex can renumber subtasks.
    ws.resort(*affected)

    for entry in taken:
        item = entry.item
        display_name = ws.name(lists[entry.list_name])
        result.messages.append(f"restored #{item.id} to '{display_name}'.")
        result.changes.append(
            Change("restored", item.id, item.text, display_name)
        )

    # save the lists first, so an interrupted restore leaves a duplicate
    # rather than losing the item.
    ws.save(*affected)
    ws.save_trash()

    result.tree_view = affected

    return result
