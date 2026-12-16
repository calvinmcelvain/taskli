"""Undo entries and file snapshots. Callers must hold the storage lock."""

import json
import stat
from collections.abc import Iterable
from pathlib import Path

from pydantic import ValidationError

from .. import migrations
from ..env import (
    CONFIG_FILE_NAME,
    NEXT_ID_FILE_NAME,
    SAVED_VIEWS_FILE_NAME,
    TRASH_FILE_NAME,
    UNDO_DIR_NAME,
    scan_list_names,
)
from ..exceptions import CorruptedUndoFileError
from ..models.undo import FileState, UndoEntry, diff_states
from .files import atomic_write


def read_file_states(
    storage_dir: Path, names: Iterable[str] | None = None
) -> dict[str, FileState | None]:
    """Read the named files, or the config, counter, saved views, trash, lists.

    Returns
    -------
    dict[str, FileState | None]
        The files that exist, with ``None`` for one that can't be read.
    """

    if names is None:
        names = [
            CONFIG_FILE_NAME,
            NEXT_ID_FILE_NAME,
            SAVED_VIEWS_FILE_NAME,
            TRASH_FILE_NAME,
            *(f"{name}.json" for name in scan_list_names(storage_dir)),
        ]
    states: dict[str, FileState | None] = {}
    for name in names:
        # keyed by the name asked for, even when a case-insensitive
        # filesystem stores it as another: `Work.json` finds `work.json`.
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
    """Save any changes since ``before``, keeping the newest ``depth`` entries.

    Returns
    -------
    bool
        False when writing or deleting an entry failed, or when the entry
        may lack a file that was readable only before or only after.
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
    """Add changes to ``names`` since ``before`` to the newest undo entry."""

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
        # never raises, since this runs during a view. the next undo finds
        # changes it doesn't know and refuses to overwrite them.
        return None

    return None


def load_undo(storage_dir: Path) -> UndoEntry | None:
    """Load the newest undo entry, or return None when there is none."""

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
    """Restore and delete the newest entry, without checking for conflicts."""

    created_paths = []
    for name, change in entry.files.items():
        path = storage_dir / name
        if change.before is None:
            created_paths.append(path)
            continue

        # an edited file keeps its mode, which may have changed since. one
        # recreated after a delete has the default mode, so use the saved one.
        keep_mode = change.after is not None and path.exists()
        atomic_write(
            path,
            change.before.text.encode("latin-1"),
            None if keep_mode else change.before.mode,
        )

    # only once the others are restored, so stopping in between leaves an item
    # moved to a new list in both lists rather than in neither.
    for path in created_paths:
        path.unlink(missing_ok=True)

    # last, so an undo that fails partway can be run again.
    for newest_path in _undo_entry_paths(storage_dir)[-1:]:
        newest_path.unlink(missing_ok=True)

    return None


def clear_undo(storage_dir: Path) -> None:
    """Delete every undo entry."""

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
    atomic_write(path, json.dumps(raw, indent=2).encode())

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
