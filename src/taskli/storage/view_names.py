"""The saved view names, read raw so tab completion skips pydantic."""

import json
from pathlib import Path

from ..env import SAVED_VIEWS_FILE_NAME


def read_view_names(storage_dir: Path) -> list[str]:
    """Return the saved view names, or none for an unreadable file."""

    try:
        raw = json.loads((storage_dir / SAVED_VIEWS_FILE_NAME).read_text())
    except (OSError, ValueError):
        return []

    views = raw.get("views") if isinstance(raw, dict) else None
    if not isinstance(views, dict):
        return []

    return sorted(views)
