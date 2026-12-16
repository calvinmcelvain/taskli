"""The saved views file."""

from pathlib import Path

from ..env import SAVED_VIEWS_FILE_NAME
from ..models.saved_views import SavedViews
from .documents import SAVED_VIEWS


def saved_views_file_path(storage_dir: Path) -> Path:
    """Return the saved views file's path."""

    return storage_dir / SAVED_VIEWS_FILE_NAME


def load_saved_views(storage_dir: Path) -> SavedViews:
    """Load the saved views, without creating the file if missing."""

    path = saved_views_file_path(storage_dir)
    if not path.exists():
        return SavedViews()

    return SAVED_VIEWS.read(path)


def save_saved_views(storage_dir: Path, saved_views: SavedViews) -> None:
    """Persist the saved views."""

    SAVED_VIEWS.write(saved_views_file_path(storage_dir), saved_views)

    return None
