"""Versioned migrations for on-disk list, config, and trash files."""

import copy
from collections.abc import Callable
from typing import Any

# the historical label strings below ("done", "todo", "high", ...) are a
# frozen contract: each migration step captures a past on-disk shape, so
# the literals are hard-coded here rather than imported from
# models/attributes.py -- a later enum-label rename must not retroactively
# change what an old migration means.

CURRENT_LIST_VERSION = 2
CURRENT_CONFIG_VERSION = 1

# trash entries hold list items, so a list step that changes the item
# shape needs a matching trash step.
CURRENT_TRASH_VERSION = 2
# only a stamp: undo entries are cleared, never migrated.
CURRENT_UNDO_VERSION = 1


def file_version(raw: dict[str, Any]) -> int:
    """Return the schema version recorded in a parsed file dict.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a list, config, or trash file.

    Returns
    -------
    int
        The recorded ``version``, or 0 when the key is absent, ``null``,
        or not an integer.
    """

    version = raw.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        return 0

    return version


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


def _config_base_to_v1(raw: dict[str, Any]) -> dict[str, Any]:
    """Bring a pre-versioned config dict up to the v1 field shape."""

    value = raw.get("default_priority")
    if isinstance(value, dict):
        raw["default_priority"] = value.get("label")

    return raw


# index i migrates a file at version i to version i + 1.
_LIST_MIGRATIONS: list[Callable[[dict[str, Any], int], dict[str, Any]]] = [
    _list_base_to_v1,
    _list_v1_to_v2,
]
_CONFIG_MIGRATIONS: list[Callable[[dict[str, Any]], dict[str, Any]]] = [
    _config_base_to_v1
]
# the trash file started at v1, so index i migrates version i + 1 to i + 2.
_TRASH_MIGRATIONS: list[Callable[[dict[str, Any], int], dict[str, Any]]] = [
    _trash_v1_to_v2
]


def migrate_list(raw: dict[str, Any], next_id: int = 1) -> dict[str, Any]:
    """Return a copy of a list dict migrated to the current schema.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a list file.
    next_id : int, optional
        The first unused global item id, by default 1. A file that still
        has positional ids gets its top-level ids from here on.

    Returns
    -------
    dict[str, Any]
        A new dict with every pending migration applied and ``version``
        stamped to ``CURRENT_LIST_VERSION``. An input already at or above
        the current version is returned unchanged.
    """

    working = copy.deepcopy(raw)
    for migration in _LIST_MIGRATIONS[file_version(working) :]:
        working = migration(working, next_id)
    if file_version(working) < CURRENT_LIST_VERSION:
        working["version"] = CURRENT_LIST_VERSION

    return working


def migrate_config(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a config dict migrated to the current schema.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a config file.

    Returns
    -------
    dict[str, Any]
        A new dict with every pending migration applied and ``version``
        stamped to ``CURRENT_CONFIG_VERSION``. An input already at or above
        the current version is returned unchanged.
    """

    working = copy.deepcopy(raw)
    for migration in _CONFIG_MIGRATIONS[file_version(working) :]:
        working = migration(working)
    if file_version(working) < CURRENT_CONFIG_VERSION:
        working["version"] = CURRENT_CONFIG_VERSION

    return working


def migrate_trash(raw: dict[str, Any], next_id: int = 1) -> dict[str, Any]:
    """Return a copy of a trash dict migrated to the current schema.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a trash file.
    next_id : int, optional
        The first unused global item id, by default 1. The items of a
        file that still has positional ids get their ids from here on.

    Returns
    -------
    dict[str, Any]
        A new dict with every pending migration applied and ``version``
        stamped to ``CURRENT_TRASH_VERSION``. An input already at or above
        the current version is returned unchanged.
    """

    working = copy.deepcopy(raw)
    # trash files were always stamped, so a missing version means v1.
    version = max(file_version(working), 1)
    for migration in _TRASH_MIGRATIONS[version - 1 :]:
        working = migration(working, next_id)
    if version < CURRENT_TRASH_VERSION:
        working["version"] = CURRENT_TRASH_VERSION

    return working


def list_needs_migration(raw: dict[str, Any]) -> bool:
    """Return whether a parsed list dict is on an older schema.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a list file.

    Returns
    -------
    bool
        True when the file's version is below ``CURRENT_LIST_VERSION``.
    """

    return file_version(raw) < CURRENT_LIST_VERSION


def config_needs_migration(raw: dict[str, Any]) -> bool:
    """Return whether a parsed config dict is on an older schema.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a config file.

    Returns
    -------
    bool
        True when the file's version is below ``CURRENT_CONFIG_VERSION``.
    """

    return file_version(raw) < CURRENT_CONFIG_VERSION


def trash_needs_migration(raw: dict[str, Any]) -> bool:
    """Return whether a parsed trash dict is on an older schema.

    Parameters
    ----------
    raw : dict[str, Any]
        The parsed JSON contents of a trash file.

    Returns
    -------
    bool
        True when the file's version is below ``CURRENT_TRASH_VERSION``.
    """

    return file_version(raw) < CURRENT_TRASH_VERSION
