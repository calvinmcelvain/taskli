"""The record of the most recent view: throwaway state, never migrated."""

import json
from pathlib import Path

from ..env import LAST_VIEW_FILE_NAME
from .files import atomic_write


def last_view_file_path(storage_dir: Path) -> Path:
    """Return the last-view file's path."""

    return storage_dir / LAST_VIEW_FILE_NAME


def save_last_view(storage_dir: Path, view: dict[str, object]) -> None:
    """Save the most recent view's parameters, ignoring a failed write."""

    path = last_view_file_path(storage_dir)
    try:
        atomic_write(path, json.dumps(view, indent=2).encode())
    except OSError:
        # throwaway state, so this must not fail the command being run.
        return None

    return None


def load_last_view(storage_dir: Path) -> dict[str, object] | None:
    """Load the saved view parameters, or None without a valid file."""

    path = last_view_file_path(storage_dir)
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return None

    if not isinstance(raw, dict):
        return None

    return raw
