"""Storage-directory resolution and a dependency-free list-name scan."""

import os
from pathlib import Path
from typing import NamedTuple

CONFIG_FILE_NAME = ".taskli.json"
DAILY_COUNTS_FILE_NAME = ".daily-counts.json"
LAST_VIEW_FILE_NAME = ".taskli-last-view.json"
LOCK_FILE_NAME = ".taskli.lock"
NEXT_ID_FILE_NAME = ".taskli.next-id"
SAVED_VIEWS_FILE_NAME = ".saved-views.json"
TRASH_FILE_NAME = ".trash.json"
UNDO_DIR_NAME = ".undo"


class Reserved(NamedTuple):
    names: frozenset[str]
    prefixes: tuple[str, ...]


# names that can't be a list, and the prefixes a new list name can't start
# with. `names` is matched without regard to case.
RESERVED = Reserved(
    names=frozenset({".", "..", "con", "prn", "aux", "nul"}),
    prefixes=("@",),
)


def resolve_storage_dir() -> Path:
    """Return the directory task lists are stored in, creating it.

    Returns
    -------
    Path
        The storage directory, guaranteed to exist.
    """

    path = Path(os.environ.get("TASKLI_PATH", Path.home() / ".taskli"))
    storage_dir = path.expanduser()

    storage_dir.mkdir(parents=True, exist_ok=True)

    return storage_dir


def scan_list_names(storage_dir: Path) -> list[str]:
    """Return the stems of all list files in the storage directory.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    list[str]
        Sorted list names, excluding the config, daily-counts, last-view,
        saved-views, and trash files.
    """

    return sorted(
        p.stem
        for p in storage_dir.glob("*.json")
        if p.name
        not in (
            CONFIG_FILE_NAME,
            DAILY_COUNTS_FILE_NAME,
            LAST_VIEW_FILE_NAME,
            SAVED_VIEWS_FILE_NAME,
            TRASH_FILE_NAME,
        )
    )
