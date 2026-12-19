"""Taskli exceptions."""

__all__ = [
    "TaskliError",
    "ListNotFoundError",
    "ListAlreadyExistsError",
    "CorruptedListFileError",
    "OutdatedListFileError",
    "InvalidListNameError",
    "ItemNotFoundError",
    "AmbiguousItemError",
    "TooManyAncestorListsError",
    "UnknownConfigKeyError",
    "InvalidConfigValueError",
    "InvalidModifierValueError",
    "InvalidReparentError",
    "InvalidPlacementError",
    "UnknownViewError",
    "InvalidViewNameError",
    "CorruptedConfigFileError",
    "OutdatedConfigFileError",
    "CorruptedDailyCountsFileError",
    "OutdatedDailyCountsFileError",
    "CorruptedSavedViewsFileError",
    "OutdatedSavedViewsFileError",
    "CorruptedTrashFileError",
    "OutdatedTrashFileError",
    "StorageLockedError",
    "CorruptedUndoFileError",
    "NothingToUndoError",
    "UndoConflictError",
    "UndoInterruptedError",
    "TuiNotInstalledError",
    "UnsupportedViewError",
    "StaleItemError",
]


class TaskliError(Exception):
    """Base for taskli errors."""


class ListNotFoundError(TaskliError):
    """Raised when a requested list file does not exist."""


class ListAlreadyExistsError(TaskliError):
    """Raised when creating a list whose name is already in use."""


class CorruptedListFileError(TaskliError):
    """Raised when a list file exists but cannot be parsed."""


class OutdatedListFileError(TaskliError):
    """Raised when a list file uses an outdated schema version."""


class InvalidListNameError(TaskliError):
    """Raised when a list name can't safely map to a file."""


class ItemNotFoundError(TaskliError):
    """Raised when a task item id does not exist in a list."""


class AmbiguousItemError(TaskliError):
    """Raised when more than one task item has the requested id."""


class TooManyAncestorListsError(TaskliError):
    """Raised when a list name is nested more than 2 levels deep."""


class UnknownConfigKeyError(TaskliError):
    """Raised when a config key does not exist."""


class InvalidConfigValueError(TaskliError):
    """Raised when a config value fails validation."""


class InvalidModifierValueError(TaskliError):
    """Raised when a settable modifier value fails its registry parse."""


class InvalidReparentError(TaskliError):
    """Raised when re-nesting an item under itself or its own descendant."""


class InvalidPlacementError(TaskliError):
    """Raised when --before or --after can't place an item."""


class UnknownViewError(TaskliError):
    """Raised when a saved view does not exist."""


class InvalidViewNameError(TaskliError):
    """Raised when a saved view's name has characters it can't hold."""


class CorruptedConfigFileError(TaskliError):
    """Raised when the config file exists but cannot be parsed."""


class OutdatedConfigFileError(TaskliError):
    """Raised when the config file uses an outdated schema version."""


class CorruptedDailyCountsFileError(TaskliError):
    """Raised when the daily counts file exists but cannot be parsed."""


class OutdatedDailyCountsFileError(TaskliError):
    """Raised when the daily counts file uses an outdated schema version."""


class CorruptedSavedViewsFileError(TaskliError):
    """Raised when the saved views file exists but cannot be parsed."""


class OutdatedSavedViewsFileError(TaskliError):
    """Raised when the saved views file uses an outdated schema version."""


class CorruptedTrashFileError(TaskliError):
    """Raised when the trash file exists but cannot be parsed."""


class OutdatedTrashFileError(TaskliError):
    """Raised when the trash file uses an outdated schema version."""


class StorageLockedError(TaskliError):
    """Raised when another command holds the storage lock for too long."""


class CorruptedUndoFileError(TaskliError):
    """Raised when an undo entry exists but cannot be parsed."""


class NothingToUndoError(TaskliError):
    """Raised when undoing with no recorded change."""


class UndoConflictError(TaskliError):
    """Raised when undoing would overwrite changes made since."""


class UndoInterruptedError(TaskliError):
    """Raised when undoing fails partway and can be run again."""


class UnsupportedViewError(TaskliError):
    """Raised when a saved view can't be shown in the TUI."""

    def __init__(self, name: str) -> None:
        super().__init__(f"saved view '{name}' can't be shown in the TUI")


class StaleItemError(TaskliError):
    """Raised when an item on screen no longer matches what is stored."""

    def __init__(self) -> None:
        super().__init__("that item changed; the view was reloaded")


class TuiNotInstalledError(TaskliError):
    """Raised when --ui runs without the tui extra installed."""

    def __init__(self) -> None:
        super().__init__(
            "the TUI needs the tui extra: uv tool install 'taskli-cli[tui]'"
        )
