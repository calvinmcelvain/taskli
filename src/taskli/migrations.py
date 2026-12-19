"""Versioned migrations for on-disk list, config, and trash files."""

from typing import Any

# the historical label strings below ("done", "todo", "high", ...) are a
# frozen contract: each migration step captures a past on-disk shape, so
# the literals are hard-coded here rather than imported from
# models/attributes.py -- a later enum-label rename must not retroactively
# change what an old migration means.

CURRENT_LIST_VERSION = 2
CURRENT_CONFIG_VERSION = 1
CURRENT_SAVED_VIEWS_VERSION = 1
CURRENT_DAILY_COUNTS_VERSION = 1

# trash entries hold list items, so a list step that changes the item
# shape needs a matching trash step.
CURRENT_TRASH_VERSION = 2
# only a stamp: undo entries are cleared, never migrated.
CURRENT_UNDO_VERSION = 1


def _list_base_to_v1(raw: dict[str, Any], next_id: int) -> dict[str, Any]:
    """Bring a pre-versioned list dict up to the v1 item shape.

    v1 was introduced in #101 and redefined by #92 (recursive subtasks)
    before any real data reached it, so this single step also stringifies
    each ``id`` into a dotted path and defaults ``children``. Ids are still
    positions in v1, so ``next_id`` is unused.
    """

    for item in raw.get("items", []):
        if "done" in item and "status" not in item:
            item["status"] = "done" if item.pop("done") else "todo"
        if item.get("modified_at") is None and "created_at" in item:
            item["modified_at"] = item["created_at"]
        for key in ("priority", "status"):
            value = item.get(key)
            if isinstance(value, dict):
                item[key] = value.get("label")
        if "id" in item:
            item["id"] = str(item["id"])
        # base/v0 files are flat, so no recursion into children here.
        item.setdefault("children", [])

    return raw


def _renumber(item: dict[str, Any], item_id: str) -> None:
    """Set an item's id, and its descendants' ids by position under it."""

    item["id"] = item_id
    for position, child in enumerate(item.get("children", []), start=1):
        _renumber(child, f"{item_id}.{position}")

    return None


def _list_v1_to_v2(raw: dict[str, Any], next_id: int) -> dict[str, Any]:
    """Replace positional top-level ids with global ones from ``next_id``."""

    for root_id, item in enumerate(raw.get("items", []), start=next_id):
        _renumber(item, str(root_id))

    return raw


def _trash_v1_to_v2(raw: dict[str, Any], next_id: int) -> dict[str, Any]:
    """Give every trashed item a global id of its own from ``next_id``."""

    for root_id, entry in enumerate(raw.get("entries", []), start=next_id):
        _renumber(entry["item"], str(root_id))

        # the old path no longer names the parent, which is still found by
        # its creation time.
        entry["parent_path"] = None

    return raw


def _config_base_to_v1(raw: dict[str, Any], next_id: int) -> dict[str, Any]:
    """Bring a pre-versioned config dict up to the v1 field shape."""

    value = raw.get("default_priority")
    if isinstance(value, dict):
        raw["default_priority"] = value.get("label")

    return raw


# index i migrates a file at version i to version i + 1.
LIST_STEPS = (_list_base_to_v1, _list_v1_to_v2)
CONFIG_STEPS = (_config_base_to_v1,)
SAVED_VIEWS_STEPS = ()
DAILY_COUNTS_STEPS = ()
# the trash file started at v1, so index i migrates version i + 1 to i + 2.
TRASH_STEPS = (_trash_v1_to_v2,)
