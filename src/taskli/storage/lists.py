"""The list files."""

import os
from contextlib import suppress
from pathlib import Path

from ..env import scan_list_names
from ..exceptions import (
    InvalidListNameError,
    ListAlreadyExistsError,
    ListNotFoundError,
    TooManyAncestorListsError,
)
from ..hierarchy import ancestor_chain, descendant_list_names
from ..models.ids import id_key
from ..models.lists import TaskliList
from .documents import LIST
from .ids import list_root_ids, retire_ids


def list_file_path(storage_dir: Path, name: str) -> Path:
    """Return a list's file path, rejecting invalid or too deep names."""

    _reserved = {".", "..", "con", "prn", "aux", "nul"}
    lowered = name.lower()
    if lowered in _reserved or "/" in lowered or "\\" in lowered:
        raise InvalidListNameError(f"'{name}' is not a valid list name.")

    segments = name.split(".")
    if len(segments) > 1 and any(not segment for segment in segments):
        raise InvalidListNameError(f"'{name}' is not a valid list name.")

    if len(ancestor_chain(name)) > 2:
        raise TooManyAncestorListsError(
            f"'{name}' is nested too deep (max 2 sublist levels)."
        )

    return storage_dir / f"{name}.json"


def list_exists(storage_dir: Path, name: str) -> bool:
    """Return whether a list's file exists."""

    return list_file_path(storage_dir, name).exists()


def list_identity(storage_dir: Path, name: str) -> tuple[int, int] | str:
    """Return a key that is equal for names reaching the same file.

    Returns
    -------
    tuple[int, int] | str
        The file's device and inode, or the name when the file is missing.
    """

    # names that differ can share a file through a symlink, or on a
    # filesystem that ignores case or the way accents are encoded.
    path = list_file_path(storage_dir, name)
    try:
        status = os.stat(path)
    except OSError:
        return name

    # some filesystems report no inode, so every file would look the same.
    if not status.st_ino:
        return name

    return status.st_dev, status.st_ino


def _name_on_disk(storage_dir: Path, name: str) -> str:
    """Return the on-disk spelling of an existing list's name."""

    names = scan_list_names(storage_dir)
    if name in names:
        return name

    # a case-insensitive filesystem finds the file in another spelling.
    path = list_file_path(storage_dir, name)
    for other in names:
        # a dangling symlink has no file to compare.
        with suppress(OSError):
            if os.path.samefile(path, storage_dir / f"{other}.json"):
                return other

    return name


def list_all_lists(storage_dir: Path) -> list[str]:
    """Return the names of all existing lists, sorted."""

    return scan_list_names(storage_dir)


def delete_list(storage_dir: Path, name: str) -> list[str]:
    """Delete a list and its descendants, returning the descendants' names."""

    path = list_file_path(storage_dir, name)
    if not path.exists():
        raise ListNotFoundError(f"list '{name}' does not exist.")

    descendants = descendant_list_names(name, list_all_lists(storage_dir))
    paths = [
        *(list_file_path(storage_dir, other) for other in descendants),
        path,
    ]

    # retired before deleting, so the ids are never given out again.
    deleted_ids = {
        item_id
        for deleted_path in paths
        for item_id in list_root_ids(deleted_path)
    }
    retire_ids(storage_dir, deleted_ids)
    for deleted_path in paths:
        deleted_path.unlink()

    return descendants


def plan_rename(
    storage_dir: Path, old_name: str, new_name: str
) -> list[tuple[str, str]]:
    """Validate a rename and return its (old, new) pairs, writing nothing.

    The pairs are empty if the name doesn't change.
    """

    if old_name == new_name:
        return []

    path = list_file_path(storage_dir, old_name)
    if not path.exists():
        raise ListNotFoundError(f"list '{old_name}' does not exist.")

    descendants = descendant_list_names(old_name, list_all_lists(storage_dir))
    renames = [(old_name, new_name)] + [
        (descendant, new_name + descendant[len(old_name) :])
        for descendant in descendants
    ]

    # validate every target before touching any file, so a colliding
    # descendant target doesn't leave a partial rename on disk.
    for _, target in renames:
        if list_exists(storage_dir, target):
            raise ListAlreadyExistsError(f"list '{target}' already exists.")

    return renames


def apply_rename(storage_dir: Path, renames: list[tuple[str, str]]) -> None:
    """Save each list under its new name, then delete its old file."""

    for old, new in renames:
        task_list = load_list(storage_dir, old)
        task_list.name = new

        save_list(storage_dir, task_list)
        list_file_path(storage_dir, old).unlink()

    return None


def load_list(storage_dir: Path, name: str) -> TaskliList:
    """Load a list, named after its file as spelled on disk."""

    path = list_file_path(storage_dir, name)
    if not path.exists():
        raise ListNotFoundError(
            f"list '{name}' does not exist. Run 'tk --lists' to see "
            "available lists."
        )

    task_list = LIST.read(path)

    # a file copied by hand still has the original's name, and saving under
    # that would overwrite the original.
    if task_list.name != name:
        task_list.name = _name_on_disk(storage_dir, name)
    task_list.reindex()

    return task_list


def save_list(storage_dir: Path, task_list: TaskliList) -> None:
    """Persist a list, retiring its ids and those in the file it replaces."""

    if task_list.view_only:
        raise RuntimeError("refusing to save a view-only (filtered) list")

    task_list.sort_by_index()
    path = list_file_path(storage_dir, task_list.name)

    # the counter goes first, so stopping in between only skips a number. no
    # ids leave it alone, so a new empty list can be saved without the lock.
    new_ids = {id_key(item.id)[0] for item in task_list.items}
    retire_ids(storage_dir, new_ids | list_root_ids(path))
    LIST.write(path, task_list)

    return None
