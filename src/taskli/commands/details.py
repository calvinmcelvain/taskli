"""One item's details."""

from collections.abc import Sequence

from ..env import resolve_storage_dir
from ..models.items import TaskliItem
from ..models.lists import TaskliList
from ..models.tree import walk_items
from ..workspace import Workspace


def item_details(
    list_name: str | None, item_id: str
) -> tuple[TaskliList, TaskliItem]:
    """Return an item and the list holding it for the detail view."""

    ws = Workspace.for_reading(resolve_storage_dir())
    lists, load_errors = ws.search(list_name)
    item, task_list = ws.find_one(lists, load_errors, item_id, list_name)

    return task_list, item


def current_items(
    list_name: str, item_ids: Sequence[str]
) -> dict[str, TaskliItem]:
    """Return the items that exist now among these ids, from one list load."""

    ws = Workspace.for_reading(resolve_storage_dir())
    wanted = set(item_ids)
    task_list = ws.list(list_name)

    return {
        item.id: item
        for item in walk_items(task_list.items)
        if item.id in wanted
    }
