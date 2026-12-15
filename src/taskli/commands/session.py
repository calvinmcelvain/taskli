"""The storage path and the record of the last view."""

from pathlib import Path

from ..env import resolve_storage_dir
from ..storage.last_view import load_last_view, save_last_view


def storage_path() -> Path:
    """Return the storage directory currently in use."""

    return resolve_storage_dir()


def record_view(view: dict[str, object]) -> None:
    """Save the parameters of the view just shown."""

    save_last_view(resolve_storage_dir(), view)

    return None


def last_view() -> dict[str, object] | None:
    """Return the parameters of the most recently recorded view."""

    return load_last_view(resolve_storage_dir())
