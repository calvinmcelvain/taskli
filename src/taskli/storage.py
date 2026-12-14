"""List storage functions."""

import json
import os
import stat
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from . import migrations
from .env import (
    CONFIG_FILE_NAME,
    LAST_VIEW_FILE_NAME,
    LOCK_FILE_NAME,
    NEXT_ID_FILE_NAME,
    TRASH_FILE_NAME,
    UNDO_DIR_NAME,
    scan_list_names,
)
from .exceptions import (
    CorruptedConfigFileError,
    CorruptedListFileError,
    CorruptedTrashFileError,
    CorruptedUndoFileError,
    InvalidListNameError,
    ListAlreadyExistsError,
    ListNotFoundError,
    OutdatedConfigFileError,
    OutdatedListFileError,
    OutdatedTrashFileError,
    StorageLockedError,
    TaskliError,
    TooManyAncestorListsError,
)
from .hierarchy import ancestor_chain, descendant_list_names
from .models.attributes import Color
from .models.config import Config
from .models.paths import path_key
from .models.query import Sort
from .models.tasks import TaskliList
from .models.trash import Trash
from .models.undo import FileState, UndoEntry, diff_states

# seconds to wait for another command to release the storage lock.
LOCK_TIMEOUT = 10.0

if sys.platform == "win32":  # pragma: no cover
    import msvcrt

    def _try_lock(fd: int) -> None:
        """Take an exclusive lock on ``fd``, raising if it is held."""

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

        return None

    def _unlock(fd: int) -> None:
        """Release the lock ``_try_lock`` took on ``fd``."""

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

        return None

else:
    import fcntl

    # flock rather than lockf: lockf locks belong to the whole process, so
    # a second lock taken in the same process would wrongly succeed.
    def _try_lock(fd: int) -> None:
        """Take an exclusive lock on ``fd``, raising if it is held."""

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        return None

    def _unlock(fd: int) -> None:
        """Release the lock ``_try_lock`` took on ``fd``."""

        fcntl.flock(fd, fcntl.LOCK_UN)

        return None


@contextmanager
def storage_lock(storage_dir: Path) -> Iterator[None]:
    """Hold the storage directory's exclusive lock for a `with` block.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Yields
    ------
    None
        Control, once the lock is held.

    Notes
    -----
    Waits up to `LOCK_TIMEOUT` seconds for another command to finish. Not
    re-entrant: code already holding the lock must not call anything that
    takes it, or it waits on itself until the timeout. On a filesystem
    that doesn't support locks, the block runs unlocked.
    """

    # the lock file is never deleted: a command still waiting on a deleted
    # file and one that recreated it would each hold a different lock.
    with (storage_dir / LOCK_FILE_NAME).open("a") as file:
        locked = _wait_for_lock(file.fileno(), storage_dir)
        try:
            yield
        finally:
            if locked:
                _unlock(file.fileno())


def _wait_for_lock(fd: int, storage_dir: Path) -> bool:
    """Lock ``fd``, or return False when locks are unsupported."""

    deadline = time.monotonic() + LOCK_TIMEOUT
    while True:
        try:
            _try_lock(fd)
        except (BlockingIOError, PermissionError) as e:
            if time.monotonic() >= deadline:
                raise StorageLockedError(
                    "another taskli command is still changing files in "
                    f"'{storage_dir}'; try again."
                ) from e
        except OSError:
            return False
        else:
            return True

        time.sleep(0.05)


def config_file_path(storage_dir: Path) -> Path:
    """Return the config file path within the storage directory.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    Path
        Path to the config file, `.taskli.json`.
    """

    return storage_dir / CONFIG_FILE_NAME


def load_config(storage_dir: Path) -> Config:
    """Load the config from disk, creating it with defaults if missing.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    Config
        The loaded, or newly created and saved, config.
    """

    path = config_file_path(storage_dir)
    if not path.exists():
        config = Config()
        save_config(storage_dir, config)

        return config

    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise CorruptedConfigFileError(
            f"config file '{path}' is corrupted and could not be read."
        ) from e

    if not isinstance(raw, dict):
        raise CorruptedConfigFileError(
            f"config file '{path}' is corrupted and could not be read."
        )

    if migrations.config_needs_migration(raw):
        raise OutdatedConfigFileError(
            f"config file '{path}' is on an older schema; run 'tk --migrate'."
        )

    try:
        return _validate_config(raw)
    except ValidationError as e:
        raise CorruptedConfigFileError(
            f"config file '{path}' is corrupted and could not be read."
        ) from e


def _validate_config(raw: dict[str, Any]) -> Config:
    """Build a config from a saved file's contents."""

    return Config.model_validate(raw, context={"saved": True})


def save_config(storage_dir: Path, config: Config) -> None:
    """Persist the config to its JSON file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    config : Config
        The config to save.
    """

    path = config_file_path(storage_dir)
    raw = config.model_dump(mode="json")
    raw["version"] = migrations.CURRENT_CONFIG_VERSION
    _atomic_write(path, json.dumps(raw, indent=2).encode())

    return None


def last_view_file_path(storage_dir: Path) -> Path:
    """Return the last-view state file path within the storage directory.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    Path
        Path to the last-view file, `.taskli-last-view.json`.
    """

    return storage_dir / LAST_VIEW_FILE_NAME


def save_last_view(storage_dir: Path, view: dict[str, object]) -> None:
    """Persist the most recent view's parameters to the last-view file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    view : dict[str, object]
        The JSON-serialisable view parameters to save.

    Notes
    -----
    The file is unversioned, throwaway state: it is never migrated, and
    an unreadable one is simply treated as absent by `load_last_view`.
    This never raises: the write goes through a temp file and rename,
    and any `OSError` is swallowed, so a failed write just leaves no
    recorded view rather than failing the command that produced it.
    """

    path = last_view_file_path(storage_dir)
    try:
        _atomic_write(path, json.dumps(view, indent=2).encode())
    except OSError:
        return None

    return None


def load_last_view(storage_dir: Path) -> dict[str, object] | None:
    """Load the most recent view's parameters from the last-view file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    dict[str, object] | None
        The saved view parameters, or `None` when the file is missing,
        unreadable, not valid JSON, or not a JSON object.
    """

    path = last_view_file_path(storage_dir)
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return None

    if not isinstance(raw, dict):
        return None

    return raw


def trash_file_path(storage_dir: Path) -> Path:
    """Return the trash file path within the storage directory.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    Path
        Path to the trash file, `.trash.json`.
    """

    return storage_dir / TRASH_FILE_NAME


def load_trash(storage_dir: Path) -> Trash:
    """Load the trash from disk, without creating the file if missing.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    Trash
        The loaded trash, empty when the file does not exist.
    """

    path = trash_file_path(storage_dir)
    if not path.exists():
        return Trash()

    try:
        raw = json.loads(path.read_text())
        if isinstance(raw, dict) and migrations.trash_needs_migration(raw):
            raise OutdatedTrashFileError(
                f"trash file '{path}' is on an older schema; "
                "run 'tk --migrate'."
            )

        # a payload that isn't a JSON object fails validation too.
        return Trash.model_validate(raw)
    except (json.JSONDecodeError, UnicodeDecodeError, ValidationError) as e:
        raise CorruptedTrashFileError(
            f"trash file '{path}' is corrupted and could not be read."
        ) from e


def save_trash(storage_dir: Path, trash: Trash) -> None:
    """Persist the trash to its JSON file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    trash : Trash
        The trash to save.

    Notes
    -----
    Unlike `save_last_view`, a failed write is not swallowed: the caller
    must not go on to remove an item from its list when the trash holding
    the only other copy was not written.

    The saved id counter is first advanced past the ids in the file being
    replaced, so the id of an entry that expired is never given out again.
    With no entries there, the counter isn't touched.
    """

    raw = trash.model_dump(mode="json")
    raw["version"] = migrations.CURRENT_TRASH_VERSION

    # the counter goes first, so stopping in between only skips a number. an
    # entry being added needs no counting: its id is still in its list's
    # file, and saving that list counts it.
    _retire_ids(storage_dir, _trash_root_ids(storage_dir))
    _atomic_write(
        trash_file_path(storage_dir), json.dumps(raw, indent=2).encode()
    )

    return None


def root_ids(storage_dir: Path) -> set[int]:
    """Return the ids of the top-level items in every list.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    set[int]
        The ids in use.

    Notes
    -----
    A list on an older schema is left out, since its ids are positions
    rather than global ids. So is one that can't be read.
    """

    ids: set[int] = set()
    for name in scan_list_names(storage_dir):
        ids |= _list_root_ids(storage_dir / f"{name}.json")

    return ids


def load_next_id(storage_dir: Path) -> int:
    """Return the first global item id that is free to use.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    int
        The id for the next top-level item, at least 1.

    Notes
    -----
    This is the saved counter, or a higher number when an item in a list
    or in the trash has already reached it. A lost or damaged counter
    therefore never leads to an id that an existing item has. Nothing is
    reserved: the result stays the same until a list using it is saved.
    """

    used_ids = root_ids(storage_dir) | _trash_root_ids(storage_dir)
    highest = max(used_ids, default=0)

    return max(1, _read_counter(storage_dir), highest + 1)


def _file_root_ids(
    path: Path,
    needs_migration: Callable[[dict[str, Any]], bool],
    find_items: Callable[[dict[str, Any]], list[dict[str, Any]]],
) -> set[int]:
    """Return a file's root ids, or none if it is outdated or malformed."""

    # read as plain JSON, since building the models only to look at the ids
    # would be slow.
    try:
        raw = json.loads(path.read_text())
        if needs_migration(raw):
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


def _list_root_ids(path: Path) -> set[int]:
    """Return a list file's root ids, like ``_file_root_ids``."""

    return _file_root_ids(
        path, migrations.list_needs_migration, lambda raw: raw["items"]
    )


def _trash_root_ids(storage_dir: Path) -> set[int]:
    """Return the trash file's root ids, like ``_file_root_ids``."""

    return _file_root_ids(
        trash_file_path(storage_dir),
        migrations.trash_needs_migration,
        lambda raw: [entry["item"] for entry in raw["entries"]],
    )


def _read_counter(storage_dir: Path) -> int:
    """Return the saved next id, or 0 when it is missing or damaged."""

    try:
        return int((storage_dir / NEXT_ID_FILE_NAME).read_text())
    except (OSError, ValueError):
        return 0


def _advance_counter(storage_dir: Path, next_id: int) -> None:
    """Save ``next_id`` as the next id, unless the saved one is as high."""

    if next_id > _read_counter(storage_dir):
        _atomic_write(storage_dir / NEXT_ID_FILE_NAME, str(next_id).encode())

    return None


def _retire_ids(storage_dir: Path, ids: set[int]) -> None:
    """Advance the counter past ``ids``, leaving it alone without any."""

    if ids:
        _advance_counter(storage_dir, max(ids) + 1)

    return None


def read_file_states(
    storage_dir: Path, names: Iterable[str] | None = None
) -> dict[str, FileState | None]:
    """Read the raw contents of the config, id counter, trash, and lists.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    names : Iterable[str] | None, optional
        The only file names to read, by default all of them.

    Returns
    -------
    dict[str, FileState | None]
        The existing files keyed by file name, with ``None`` for one that
        could not be read.

    Notes
    -----
    A file is keyed by the name asked for, even when a case-insensitive
    filesystem stores it as another: `Work.json` finds `work.json`.
    """

    if names is None:
        names = [
            CONFIG_FILE_NAME,
            NEXT_ID_FILE_NAME,
            TRASH_FILE_NAME,
            *(f"{name}.json" for name in scan_list_names(storage_dir)),
        ]
    states: dict[str, FileState | None] = {}
    for name in names:
        path = storage_dir / name
        try:
            if not path.is_file():
                continue

            # latin-1 maps every byte to one character and back, so even a
            # corrupted file can be restored exactly.
            states[name] = FileState(
                text=path.read_bytes().decode("latin-1"),
                mode=stat.S_IMODE(path.stat().st_mode),
            )
        except OSError:
            states[name] = None

    return states


def record_undo(
    storage_dir: Path,
    before: dict[str, FileState | None],
    messages: list[str],
    depth: int,
) -> bool:
    """Save an undo entry for the files changed since a snapshot.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    before : dict[str, FileState | None]
        The files as `read_file_states` returned them before the change.
    messages : list[str]
        The messages describing the change.
    depth : int
        The number of entries to keep; ``0`` deletes them all.

    Returns
    -------
    bool
        False when the entry could not be written, old ones could not be
        deleted, or a file could be read only before or only after the
        change, so the entry may be missing it.

    Notes
    -----
    Nothing is saved when no file changed. None of the undo functions
    take the storage lock: the caller must already hold it.
    """

    try:
        if depth == 0:
            clear_undo(storage_dir)

            return True

        after = read_file_states(storage_dir)
        changes = diff_states(before, after)
        paths = _undo_entry_paths(storage_dir)
        if changes:
            number = int(paths[-1].stem) + 1 if paths else 1
            path = storage_dir / UNDO_DIR_NAME / f"{number:08d}.json"

            # private, since entries hold copies of possibly private lists.
            path.parent.mkdir(mode=0o700, exist_ok=True)
            _save_undo_entry(path, UndoEntry(messages=messages, files=changes))
            paths.append(path)
        for old_path in paths[:-depth]:
            old_path.unlink(missing_ok=True)
    except OSError:
        return False

    # a file unreadable both before and after is most likely untouched, and
    # counting it would return False for every command until it is fixed.
    return _unreadable_names(before) == _unreadable_names(after)


def extend_undo(
    storage_dir: Path,
    before: dict[str, FileState | None],
    names: Iterable[str],
) -> None:
    """Add the files changed since a snapshot to the newest undo entry.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    before : dict[str, FileState | None]
        The files as `read_file_states` returned them for ``names``
        before the change.
    names : Iterable[str]
        The names of the files that may have changed.

    Notes
    -----
    This never raises, since it runs while a list is being viewed. When
    the entry can't be updated, the next undo finds changes it doesn't
    know and refuses to overwrite them.
    """

    try:
        entry = load_undo(storage_dir)
        if entry is None:
            return None

        changes = diff_states(before, read_file_states(storage_dir, names))
        if not changes:
            return None

        entry.absorb(changes)
        _save_undo_entry(_undo_entry_paths(storage_dir)[-1], entry)
    except (OSError, CorruptedUndoFileError):
        return None

    return None


def load_undo(storage_dir: Path) -> UndoEntry | None:
    """Load the newest undo entry.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    UndoEntry | None
        The newest entry, or ``None`` when there is none.
    """

    paths = _undo_entry_paths(storage_dir)
    if not paths:
        return None

    message = f"undo file '{paths[-1]}' is corrupted and could not be read."
    try:
        entry = UndoEntry.model_validate(
            json.loads(paths[-1].read_text(encoding="utf-8"))
        )
    except (json.JSONDecodeError, UnicodeDecodeError, ValidationError) as e:
        raise CorruptedUndoFileError(message) from e

    # restoring must never reach outside the storage directory.
    if not all(_is_bare_name(name) for name in entry.files):
        raise CorruptedUndoFileError(message)

    return entry


def apply_undo(storage_dir: Path, entry: UndoEntry) -> None:
    """Restore the files of the newest undo entry, then delete the entry.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    entry : UndoEntry
        The newest entry, as `load_undo` returned it.

    Notes
    -----
    The entry is deleted last, so an undo that fails partway can be run
    again. Files the command created are deleted only once the others are
    restored, so stopping in between leaves an item that was moved to a
    new list in both lists rather than in neither. Files are overwritten
    without checking `UndoEntry.conflicts`.
    """

    created_paths = []
    for name, change in entry.files.items():
        path = storage_dir / name
        if change.before is None:
            created_paths.append(path)
            continue

        # a file the command only edited keeps its current mode, which may
        # have been changed since. one in place of a deleted file was
        # recreated with the default mode, so it gets the saved one.
        keep_mode = change.after is not None and path.exists()
        _atomic_write(
            path,
            change.before.text.encode("latin-1"),
            None if keep_mode else change.before.mode,
        )

    for path in created_paths:
        path.unlink(missing_ok=True)

    for newest_path in _undo_entry_paths(storage_dir)[-1:]:
        newest_path.unlink(missing_ok=True)

    return None


def clear_undo(storage_dir: Path) -> None:
    """Delete every undo entry.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    """

    for path in _undo_entry_paths(storage_dir):
        path.unlink(missing_ok=True)

    return None


def _undo_entry_paths(storage_dir: Path) -> list[Path]:
    """Return the undo entry files, oldest first."""

    return sorted(
        (
            path
            for path in (storage_dir / UNDO_DIR_NAME).glob("*.json")
            if path.stem.isdecimal()
        ),
        key=lambda path: int(path.stem),
    )


def _save_undo_entry(path: Path, entry: UndoEntry) -> None:
    """Write an undo entry to ``path``, stamped with its version."""

    raw = entry.model_dump(mode="json")
    raw["version"] = migrations.CURRENT_UNDO_VERSION
    _atomic_write(path, json.dumps(raw, indent=2).encode())

    return None


def _unreadable_names(states: dict[str, FileState | None]) -> set[str]:
    """Return the names of the files a snapshot could not read."""

    return {name for name, state in states.items() if state is None}


def _is_bare_name(name: str) -> bool:
    """Return whether ``name`` is a plain file name, not a path."""

    # `Path.name` also drops a windows drive, as in "c:work.json".
    return (
        Path(name).name == name and name not in {"", ".."} and "\\" not in name
    )


def list_file_path(storage_dir: Path, name: str) -> Path:
    """Return the JSON file path for a given list name.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name.

    Returns
    -------
    Path
        Path to the list's JSON file.

    Notes
    -----
    Cannot have descendant lists with a depth greater than 2.
    """

    _reserved = {".", "..", "con", "prn", "aux", "nul"}
    lowered = name.lower()
    if lowered in _reserved or "/" in lowered or "\\" in lowered:
        raise InvalidListNameError(f"'{name}' is not a valid list name.")

    # reject empty segments in a nested name.
    segments = name.split(".")
    if len(segments) > 1 and any(not segment for segment in segments):
        raise InvalidListNameError(f"'{name}' is not a valid list name.")

    # restrict depth to 2.
    if len(ancestor_chain(name)) > 2:
        raise TooManyAncestorListsError(
            f"'{name}' is nested too deep (max 2 sublist levels)."
        )

    return storage_dir / f"{name}.json"


def _inherited_color(storage_dir: Path, name: str) -> Color | None:
    """Return the nearest existing ancestor list's color, or None.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name whose ancestor colors to inspect.

    Returns
    -------
    Color | None
        The color of the nearest existing ancestor list, or None when
        no ancestor exists or the nearest ones cannot be loaded.
    """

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
    """Resolve a new list's color: explicit > inherited > default.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The new list's name.
    explicit : Color | None
        A caller-supplied color, which always wins when set.
    config : Config | None
        The active config, or None to keep the pre-inheritance behavior
        (an explicit color, else None).

    Returns
    -------
    Color | None
        The resolved color for the new list.
    """

    if explicit is not None:
        return explicit
    if config is None:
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
    """Create any missing ancestor lists in `name`'s dot-chain.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name whose ancestors should exist.
    config : Config | None, optional
        When given, each auto-created ancestor resolves its color via
        `_new_list_color`; when None (the default), ancestors are
        created with the bare model default, byte-identical to the
        pre-inheritance behavior.
    """

    for ancestor in ancestor_chain(name):
        if not list_exists(storage_dir, ancestor):
            if config is None:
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
    """Return whether a list file already exists.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name.

    Returns
    -------
    bool
        True if the list's file exists.
    """

    return list_file_path(storage_dir, name).exists()


def is_same_list(storage_dir: Path, name: str, other: str) -> bool:
    """Return whether two list names reach the same file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        A list name.
    other : str
        The list name to compare it with.

    Returns
    -------
    bool
        True if both names lead to one file. When either file is missing,
        the names themselves are compared.

    Notes
    -----
    Names that differ can share a file through a symlink, or on a
    filesystem that ignores case or the way accents are encoded.
    """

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

    path = list_file_path(storage_dir, name)
    for other in names:
        # a dangling symlink has no file to compare.
        with suppress(OSError):
            if os.path.samefile(path, storage_dir / f"{other}.json"):
                return other

    return name


def list_all_lists(storage_dir: Path) -> list[str]:
    """Return the names of all existing lists, sorted.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    list[str]
        Sorted list names.
    """

    return scan_list_names(storage_dir)


def create_list(
    storage_dir: Path,
    name: str,
    *,
    color: Color | None = None,
    config: Config | None = None,
) -> TaskliList:
    """Create and persist a new, empty list.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The new list's name.
    color : Color | None, optional
        The list's display color, by default none.
    config : Config | None, optional
        When given, an unset `color` is resolved via `_new_list_color`
        (nearest existing ancestor's color, else `config.default_color`);
        when None (the default), an unset `color` stays None.

    Returns
    -------
    TaskliList
        The newly created, empty list.
    """

    if list_exists(storage_dir, name):
        raise ListAlreadyExistsError(f"list '{name}' already exists.")

    # if a descendant list (e.g., sublist), ensure all lists before it have
    # already been created.
    ensure_ancestors(storage_dir, name, config=config)

    task_list = TaskliList(
        name=name,
        color=_new_list_color(storage_dir, name, color, config),
    )
    save_list(storage_dir, task_list)

    return task_list


def delete_list(storage_dir: Path, name: str) -> list[str]:
    """Delete a list's file and all of its descendant lists.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name.

    Returns
    -------
    list[str]
        Names of descendant lists that were also deleted.

    Notes
    -----
    The id counter is first advanced past the top-level items in every
    deleted file, so their ids are never given out again.
    """

    path = list_file_path(storage_dir, name)
    if not path.exists():
        raise ListNotFoundError(f"list '{name}' does not exist.")

    descendants = descendant_list_names(name, list_all_lists(storage_dir))
    paths = [
        *(list_file_path(storage_dir, other) for other in descendants),
        path,
    ]

    deleted_ids = {
        item_id
        for deleted_path in paths
        for item_id in _list_root_ids(deleted_path)
    }
    _retire_ids(storage_dir, deleted_ids)
    for deleted_path in paths:
        deleted_path.unlink()

    return descendants


def rename_list(
    storage_dir: Path, old_name: str, new_name: str
) -> list[tuple[str, str]]:
    """Rename a list's file and all of its descendant lists.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    old_name : str
        The list's current name.
    new_name : str
        The list's new name.

    Returns
    -------
    list[tuple[str, str]]
        (old, new) name pairs for the list and every renamed descendant,
        in old-name-ascending order. Empty if `old_name` == `new_name`.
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
    """Load a list from disk, parsing its JSON file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name.

    Returns
    -------
    TaskliList
        The loaded list, named after its file as spelled on disk.
    """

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
            f"list '{name}' does not exist. Run 'task --lists' to see "
            "available lists."
        )

    try:
        raw = json.loads(path.read_text())
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise CorruptedListFileError(
            f"list file '{path}' is corrupted and could not be read."
        ) from e

    if not isinstance(raw, dict):
        raise CorruptedListFileError(
            f"list file '{path}' is corrupted and could not be read."
        )

    if migrations.list_needs_migration(raw):
        raise OutdatedListFileError(
            f"list file '{path}' is on an older schema; run 'tk --migrate'."
        )

    try:
        task_list = TaskliList.model_validate(raw)
    except ValidationError as e:
        raise CorruptedListFileError(
            f"list file '{path}' is corrupted and could not be read."
        ) from e

    # a file copied by hand still has the original's name, and saving under
    # that would overwrite the original. ``name`` can also reach the file in
    # another spelling, e.g. on a case-insensitive filesystem.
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
    """Load a list, creating it empty if it doesn't exist yet.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    name : str
        The list name.
    config : Config | None, optional
        When given, a newly created list resolves its color via
        `_new_list_color`; when None (the default), it is created with
        the bare model default.

    Returns
    -------
    TaskliList
        The loaded or newly created list.
    """

    if list_exists(storage_dir, name):
        return load_list(storage_dir, name)

    ensure_ancestors(storage_dir, name, config=config)

    # `config is None` is the legacy path (bare model default); every
    # current caller in `logic` passes a config.
    if config is None:
        task_list = TaskliList(name=name)
    else:
        task_list = TaskliList(
            name=name,
            color=_new_list_color(storage_dir, name, None, config),
        )
    save_list(storage_dir, task_list)

    return task_list


def save_list(storage_dir: Path, task_list: TaskliList) -> None:
    """Persist a list to its JSON file.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    task_list : TaskliList
        The list to save.

    Notes
    -----
    The saved id counter is advanced past every top-level item in the list
    and in the file being replaced, so the id of an item that is gone from
    the list is never given out again. With no items in either, the
    counter isn't touched, so a new empty list can be saved without the
    storage lock.
    """

    if task_list.view_only:
        raise RuntimeError("refusing to save a view-only (filtered) list")

    task_list.sort_by_index()
    path = list_file_path(storage_dir, task_list.name)
    raw = task_list.model_dump(mode="json")
    raw["version"] = migrations.CURRENT_LIST_VERSION

    # the counter goes first, so stopping in between only skips a number.
    new_ids = {path_key(item.id)[0] for item in task_list.items}
    _retire_ids(storage_dir, new_ids | _list_root_ids(path))
    _atomic_write(path, json.dumps(raw, indent=2).encode())

    return None


def resort_all_lists(storage_dir: Path, sort: Sort) -> None:
    """Resort and reindex every list on disk by ``sort``.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.
    sort : Sort
        The sort mode to apply.
    """

    for name in list_all_lists(storage_dir):
        try:
            task_list = load_list(storage_dir, name)
        except TaskliError:
            continue

        task_list.resort(sort)
        save_list(storage_dir, task_list)

    return None


def _atomic_write(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write ``data`` to ``path``, keeping its mode unless one is given."""

    # replacing a symlink would drop the link, so replace what it points to.
    target = Path(os.path.realpath(path))
    tmp = target.with_name(f".taskli-{uuid4().hex}.tmp")
    try:
        with tmp.open("xb") as file:
            if mode is None and target.exists():
                mode = stat.S_IMODE(target.stat().st_mode)

            # before writing, so a private list's contents never sit in a
            # file others can read. skipped when the modes already match,
            # since some network drives refuse every chmod.
            if mode is not None and mode != stat.S_IMODE(tmp.stat().st_mode):
                os.chmod(tmp, mode)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)

    return None


def _migrate_file(
    path: Path,
    needs_migration: Callable[[dict[str, Any]], bool],
    migrate: Callable[[dict[str, Any]], dict[str, Any]],
    validate: Callable[[dict[str, Any]], object],
) -> str:
    """Migrate one file in place, returning its outcome string.

    Parameters
    ----------
    path : Path
        The file to migrate.
    needs_migration : Callable[[dict[str, Any]], bool]
        Predicate telling whether the parsed dict is on an older schema.
    migrate : Callable[[dict[str, Any]], dict[str, Any]]
        The migration to apply when it is.
    validate : Callable[[dict[str, Any]], object]
        A model validator run on the migrated dict before it is written;
        its return value is ignored, only a raised ``ValidationError``
        matters.

    Returns
    -------
    str
        ``"current"`` when nothing was pending, ``"migrated"`` when a
        migration was applied and written, or ``"unreadable"`` when the
        file could not be read or parsed, its structure was too malformed
        for the migration to run, or the migrated form failed to validate
        (the file is left untouched in every failing case).
    """

    try:
        raw = json.loads(path.read_text())
        if not isinstance(raw, dict):
            return "unreadable"
        if not needs_migration(raw):
            return "current"
        migrated = migrate(raw)
        validate(migrated)
        _atomic_write(path, json.dumps(migrated, indent=2).encode())
    except Exception:
        # any failure on one file is reported and skipped rather than
        # aborting the whole --migrate walk.
        return "unreadable"

    return "migrated"


def migrate_all(storage_dir: Path) -> list[tuple[str, str]]:
    """Migrate every on-disk file to the current schema, in place.

    Walks the config file first, then every list, then the trash, migrating
    any that is on an older schema and leaving current ones untouched.
    Idempotent: a second call over an already-migrated directory reports
    every file as ``"current"`` and writes nothing.

    Parameters
    ----------
    storage_dir : Path
        The storage directory.

    Returns
    -------
    list[tuple[str, str]]
        One ``(name, outcome)`` pair per file: config first, then lists in
        name order, then the trash as ``"trash"``. ``outcome`` is
        ``"migrated"``, ``"current"``, or ``"unreadable"`` (see
        ``_migrate_file``).

    Notes
    -----
    Global ids are handed out in that same order. The next free one is
    looked up again for each file that needs it, so a run that stopped
    partway can be repeated without giving two items the same id.
    """

    results: list[tuple[str, str]] = []

    config_path = config_file_path(storage_dir)
    if config_path.exists():
        results.append(
            (
                "config",
                _migrate_file(
                    config_path,
                    migrations.config_needs_migration,
                    migrations.migrate_config,
                    _validate_config,
                ),
            )
        )

    for name in list_all_lists(storage_dir):
        try:
            path = list_file_path(storage_dir, name)
        except TaskliError:
            # e.g. a legacy file nested too deep to be a valid list name;
            # report it and keep walking rather than aborting the run.
            results.append((name, "unreadable"))
            continue

        results.append(
            (
                name,
                _migrate_file(
                    path,
                    migrations.list_needs_migration,
                    lambda raw: migrations.migrate_list(
                        raw, load_next_id(storage_dir)
                    ),
                    TaskliList.model_validate,
                ),
            )
        )

    trash_path = trash_file_path(storage_dir)
    if trash_path.exists():
        results.append(
            (
                "trash",
                _migrate_file(
                    trash_path,
                    migrations.trash_needs_migration,
                    lambda raw: migrations.migrate_trash(
                        raw, load_next_id(storage_dir)
                    ),
                    Trash.model_validate,
                ),
            )
        )

    # a run with nothing to migrate changes no file, this one included.
    if any(outcome == "migrated" for _, outcome in results):
        _advance_counter(storage_dir, load_next_id(storage_dir))

    return results
