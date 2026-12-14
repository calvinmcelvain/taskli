"""Global item ids: the ones in use and the saved counter."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..env import NEXT_ID_FILE_NAME, TRASH_FILE_NAME, scan_list_names
from ..models.paths import path_key
from .documents import LIST, TRASH, Document
from .files import atomic_write


def root_ids(storage_dir: Path) -> set[int]:
    """Return the top-level ids in every list that is current and readable."""

    ids: set[int] = set()
    for name in scan_list_names(storage_dir):
        ids |= list_root_ids(storage_dir / f"{name}.json")

    return ids


def load_next_id(storage_dir: Path) -> int:
    """Return the next free id, which isn't reserved until a list is saved."""

    # ids in the files count too, so a lost or damaged counter never leads
    # to an id that an existing item has.
    used_ids = root_ids(storage_dir) | trash_root_ids(storage_dir)
    highest = max(used_ids, default=0)

    return max(1, _read_counter(storage_dir), highest + 1)


def _file_root_ids(
    path: Path,
    document: Document[Any],
    find_items: Callable[[dict[str, Any]], list[dict[str, Any]]],
) -> set[int]:
    """Return a file's root ids, or none if it is outdated or malformed."""

    # not `Document.read`: building the models is slow, and the ids in a file
    # that fails validation are still in use.
    try:
        raw = json.loads(path.read_text())
        if document.is_outdated(raw):
            # ids on an older schema are positions, not global ids.
            return set()

        return {path_key(item["id"])[0] for item in find_items(raw)}
    except (
        AttributeError,
        LookupError,
        OSError,
        RecursionError,
        TypeError,
        ValueError,
    ):
        return set()


def list_root_ids(path: Path) -> set[int]:
    """Return a list file's root ids, like ``_file_root_ids``."""

    return _file_root_ids(path, LIST, lambda raw: raw["items"])


def trash_root_ids(storage_dir: Path) -> set[int]:
    """Return the trash file's root ids, like ``_file_root_ids``."""

    return _file_root_ids(
        storage_dir / TRASH_FILE_NAME,
        TRASH,
        lambda raw: [entry["item"] for entry in raw["entries"]],
    )


def _read_counter(storage_dir: Path) -> int:
    """Return the saved next id, or 0 when it is missing or damaged."""

    try:
        return int((storage_dir / NEXT_ID_FILE_NAME).read_text())
    except (OSError, ValueError):
        return 0


def advance_counter(storage_dir: Path, next_id: int) -> None:
    """Save ``next_id`` as the next id, unless the saved one is as high."""

    if next_id > _read_counter(storage_dir):
        atomic_write(storage_dir / NEXT_ID_FILE_NAME, str(next_id).encode())

    return None


def retire_ids(storage_dir: Path, ids: set[int]) -> None:
    """Advance the counter past ``ids``, leaving it alone without any."""

    if ids:
        advance_counter(storage_dir, max(ids) + 1)

    return None
