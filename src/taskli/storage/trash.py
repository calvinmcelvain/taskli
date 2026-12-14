"""The trash file."""

from pathlib import Path

from ..env import TRASH_FILE_NAME
from ..models.trash import Trash
from .documents import TRASH
from .ids import retire_ids, trash_root_ids


def trash_file_path(storage_dir: Path) -> Path:
    """Return the trash file's path."""

    return storage_dir / TRASH_FILE_NAME


def load_trash(storage_dir: Path) -> Trash:
    """Load the trash from disk, without creating the file if missing."""

    path = trash_file_path(storage_dir)
    if not path.exists():
        return Trash()

    return TRASH.read(path)


def save_trash(storage_dir: Path, trash: Trash) -> None:
    """Persist the trash, retiring the ids in the file it replaces."""

    # the counter goes first, so stopping in between only skips a number. a
    # new entry's id is counted when the list it came from is saved.
    retire_ids(storage_dir, trash_root_ids(storage_dir))
    TRASH.write(trash_file_path(storage_dir), trash)

    return None
