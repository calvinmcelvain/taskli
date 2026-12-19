"""The daily counts file."""

from pathlib import Path

from ..env import DAILY_COUNTS_FILE_NAME
from ..models.daily_counts import DailyCounts
from .documents import DAILY_COUNTS


def daily_counts_file_path(storage_dir: Path) -> Path:
    """Return the daily counts file's path."""

    return storage_dir / DAILY_COUNTS_FILE_NAME


def load_daily_counts(storage_dir: Path) -> DailyCounts:
    """Load the daily counts, without creating the file if missing."""

    path = daily_counts_file_path(storage_dir)
    if not path.exists():
        return DailyCounts()

    return DAILY_COUNTS.read(path)


def save_daily_counts(storage_dir: Path, counts: DailyCounts) -> None:
    """Persist the daily counts."""

    DAILY_COUNTS.write(daily_counts_file_path(storage_dir), counts)

    return None
