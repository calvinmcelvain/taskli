"""Upgrade the files to the current schema."""

from pathlib import Path

from ..env import resolve_storage_dir
from ..exceptions import TaskliError
from ..storage.config import config_file_path
from ..storage.daily_counts import daily_counts_file_path
from ..storage.documents import (
    CONFIG,
    DAILY_COUNTS,
    LIST,
    SAVED_VIEWS,
    TRASH,
)
from ..storage.ids import advance_counter, load_next_id
from ..storage.lists import list_all_lists, list_file_path
from ..storage.saved_views import saved_views_file_path
from ..storage.trash import trash_file_path
from ..storage.undo import clear_undo
from ._run import locked
from .result import CommandResult


def _migrate_files(storage_dir: Path) -> list[tuple[str, str]]:
    """Migrate every file in place, returning each one's name and outcome."""

    def next_id() -> int:
        # looked up for each file, so a run that stopped partway can be
        # repeated without giving two items the same id.
        return load_next_id(storage_dir)

    outcomes: list[tuple[str, str]] = []
    config_path = config_file_path(storage_dir)
    if config_path.exists():
        outcomes.append(("config", CONFIG.migrate(config_path, next_id)))

    views_path = saved_views_file_path(storage_dir)
    if views_path.exists():
        outcomes.append(
            ("saved views", SAVED_VIEWS.migrate(views_path, next_id))
        )

    counts_path = daily_counts_file_path(storage_dir)
    if counts_path.exists():
        outcomes.append(
            ("daily counts", DAILY_COUNTS.migrate(counts_path, next_id))
        )

    for name in list_all_lists(storage_dir):
        try:
            path = list_file_path(storage_dir, name)
        except TaskliError:
            # e.g. an old file nested too deep to be a valid list name.
            outcomes.append((name, "unreadable"))
            continue

        outcomes.append((name, LIST.migrate(path, next_id)))

    trash_path = trash_file_path(storage_dir)
    if trash_path.exists():
        outcomes.append(("trash", TRASH.migrate(trash_path, next_id)))

    # a run with nothing to migrate changes no file, the counter included.
    if any(outcome == "migrated" for _, outcome in outcomes):
        advance_counter(storage_dir, load_next_id(storage_dir))

    return outcomes


@locked
def migrate() -> CommandResult:
    """Bring the config, list, and trash files up to the current schema."""

    # the undo history holds old-schema copies, so it is cleared
    # once any file migrates.
    storage_dir = resolve_storage_dir()
    outcomes = _migrate_files(storage_dir)
    if any(outcome == "migrated" for _, outcome in outcomes):
        clear_undo(storage_dir)

    result = CommandResult()
    for name, outcome in outcomes:
        if outcome == "migrated":
            result.messages.append(f"migrated '{name}'.")
        elif outcome == "current":
            result.messages.append(f"'{name}' already current.")
        else:
            result.warnings.append(f"could not read '{name}'; skipped.")

    result.exit_code = 1 if result.warnings else 0

    return result
