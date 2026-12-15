"""One item's details."""

from ..env import resolve_storage_dir
from ..models.items import TaskliItem
from ..models.lists import TaskliList
from ..workspace import Workspace


def item_details(
    list_name: str | None, item_id: str
) -> tuple[TaskliList, TaskliItem]:
    """Return an item and the list holding it for the detail view."""

    ws = Workspace.for_reading(resolve_storage_dir())
    lists, load_errors = ws.search(list_name)
    item, task_list = ws.find_one(lists, load_errors, item_id, list_name)

    return task_list, item
