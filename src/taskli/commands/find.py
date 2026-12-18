"""Search and collect items across every list."""

from ..env import resolve_storage_dir
from ..models.fuzzy import fuzzy_score
from ..models.ids import id_key
from ..models.items import TaskliItem
from ..models.tree import walk_items
from ..workspace import Workspace


def find(text: str) -> list[tuple[str, TaskliItem]]:
    """Return items matching ``text`` fuzzily, best match first."""

    ws = Workspace.for_reading(resolve_storage_dir())
    lists, _ = ws.all_lists()

    scored = []
    for task_list in lists:
        for item in walk_items(task_list.items):
            score = fuzzy_score(text, item.text, item.description)
            if score is not None:
                scored.append((score, task_list.name, item))
    scored.sort(key=lambda row: (-row[0], row[1], id_key(row[2].id)))

    return [(name, item) for _, name, item in scored]


def open_items() -> list[tuple[str, TaskliItem]]:
    """Return every item that is not done, in list then tree order."""

    ws = Workspace.for_reading(resolve_storage_dir())
    lists, _ = ws.all_lists()

    return [
        (task_list.name, item)
        for task_list in lists
        for item in walk_items(task_list.items)
        if not item.done
    ]
