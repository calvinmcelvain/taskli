"""The list files."""

import os
from contextlib import suppress
from pathlib import Path

from ..env import scan_list_names
from ..exceptions import (
    InvalidListNameError,
    ListAlreadyExistsError,
    ListNotFoundError,
    TaskliError,
    TooManyAncestorListsError,
)
from ..hierarchy import ancestor_chain, descendant_list_names
from ..models.attributes import Color
from ..models.config import Config
from ..models.paths import path_key
from ..models.query import Sort
from ..models.tasks import TaskliList
from .config import load_config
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


def _inherited_color(storage_dir: Path, name: str) -> Color | None:
    """Return the color of the nearest ancestor that loads, or None."""

    for ancestor in reversed(ancestor_chain(name)):
        if not list_exists(storage_dir, ancestor):
            continue
        try:
            return load_list(storage_dir, ancestor).color
        except TaskliError:
            continue

    return None


def _new_list_color(
    storage_dir: Path,
    name: str,
    explicit: Color | None,
    config: Config | None,
) -> Color | None:
    """Resolve a new list's color: explicit > inherited > default."""

    if explicit is not None:
        return explicit
    if config is None:
        # without a config, nothing is inherited and there is no default.
        return None
    if config.inherit_sublist_color:
        inherited = _inherited_color(storage_dir, name)
        if inherited is not None:
            return inherited

    return config.default_color


def ensure_ancestors(
    storage_dir: Path,
    name: str,
    *,
    config: Config | None = None,
) -> None:
    """Create any missing ancestor lists."""

    for ancestor in ancestor_chain(name):
        if not list_exists(storage_dir, ancestor):
            if config is None:
                # without a config, the model's default color applies.
                save_list(storage_dir, TaskliList(name=ancestor))
            else:
                save_list(
                    storage_dir,
                    TaskliList(
                        name=ancestor,
                        color=_new_list_color(
                            storage_dir, ancestor, None, config
                        ),
                    ),
                )

    return None


def list_exists(storage_dir: Path, name: str) -> bool:
    """Return whether a list's file exists."""

    return list_file_path(storage_dir, name).exists()


def is_same_list(storage_dir: Path, name: str, other: str) -> bool:
    """Return whether two list names reach the same file.

    Returns
    -------
    bool
        When either file is missing, whether the names are equal.
    """

    # names that differ can share a file through a symlink, or on a
    # filesystem that ignores case or the way accents are encoded.
    path = list_file_path(storage_dir, name)
    other_path = list_file_path(storage_dir, other)
    try:
        return os.path.samefile(path, other_path)
    except OSError:
        return name == other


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


def create_list(
    storage_dir: Path,
    name: str,
    *,
    color: Color | None = None,
    config: Config | None = None,
) -> TaskliList:
    """Create an empty list. Without ``config``, an unset color stays None."""

    if list_exists(storage_dir, name):
        raise ListAlreadyExistsError(f"list '{name}' already exists.")

    ensure_ancestors(storage_dir, name, config=config)

    task_list = TaskliList(
        name=name,
        color=_new_list_color(storage_dir, name, color, config),
    )
    save_list(storage_dir, task_list)

    return task_list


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


def rename_list(
    storage_dir: Path, old_name: str, new_name: str
) -> list[tuple[str, str]]:
    """Rename a list and all of its descendants.

    Returns
    -------
    list[tuple[str, str]]
        (old, new) name pairs, sorted by old name. Empty if the name
        doesn't change.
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

    ensure_ancestors(storage_dir, new_name)

    for old, new in renames:
        task_list = load_list(storage_dir, old)
        task_list.name = new

        save_list(storage_dir, task_list)
        list_file_path(storage_dir, old).unlink()

    return renames


def load_list(storage_dir: Path, name: str) -> TaskliList:
    """Load a list, named after its file as spelled on disk."""

    path = list_file_path(storage_dir, name)
    if not path.exists():
        config = load_config(storage_dir)
        canonical_default = config.default_list.replace(
            config.sublist_delimiter, "."
        )
        if name == canonical_default:
            task_list = TaskliList(name=name)
            save_list(storage_dir, task_list)

            return task_list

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


def load_or_create_list(
    storage_dir: Path,
    name: str,
    *,
    config: Config | None = None,
) -> TaskliList:
    """Load a list, creating it empty if it doesn't exist yet."""

    if list_exists(storage_dir, name):
        return load_list(storage_dir, name)

    ensure_ancestors(storage_dir, name, config=config)

    if config is None:
        # without a config, the model's default color applies.
        task_list = TaskliList(name=name)
    else:
        task_list = TaskliList(
            name=name,
            color=_new_list_color(storage_dir, name, None, config),
        )
    save_list(storage_dir, task_list)

    return task_list


def save_list(storage_dir: Path, task_list: TaskliList) -> None:
    """Persist a list, retiring its ids and those in the file it replaces."""

    if task_list.view_only:
        raise RuntimeError("refusing to save a view-only (filtered) list")

    task_list.sort_by_index()
    path = list_file_path(storage_dir, task_list.name)

    # the counter goes first, so stopping in between only skips a number. no
    # ids leave it alone, so a new empty list can be saved without the lock.
    new_ids = {path_key(item.id)[0] for item in task_list.items}
    retire_ids(storage_dir, new_ids | list_root_ids(path))
    LIST.write(path, task_list)

    return None


def resort_all_lists(storage_dir: Path, sort: Sort) -> None:
    """Resort and reindex every list on disk by ``sort``."""

    for name in list_all_lists(storage_dir):
        try:
            task_list = load_list(storage_dir, name)
        except TaskliError:
            continue

        task_list.resort(sort)
        save_list(storage_dir, task_list)

    return None
