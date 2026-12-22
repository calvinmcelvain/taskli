"""The storage path, last view, change signature, and display settings."""

from pathlib import Path
from typing import NamedTuple

from ..env import resolve_storage_dir
from ..storage.files import change_signature
from ..storage.last_view import load_last_view, save_last_view
from ..workspace import Workspace


class DisplaySettings(NamedTuple):
    """The config values for showing lists and theming the TUI."""

    delimiter: str
    default_list: str
    default_sort: str
    theme: str | None


def storage_path() -> Path:
    """Return the storage directory currently in use."""

    return resolve_storage_dir()


def storage_signature() -> dict[str, tuple[int, int]]:
    """Return each storage file's modified time and size, by name."""

    return change_signature(resolve_storage_dir())


def display_settings() -> DisplaySettings:
    """Read the config values for showing lists and theming the TUI."""

    ws = Workspace.for_reading(resolve_storage_dir())

    return DisplaySettings(
        ws.config.sublist_delimiter,
        ws.default_list,
        ws.config.default_sort,
        ws.config.tui_theme,
    )


def record_view(view: dict[str, object]) -> None:
    """Save the parameters of the view just shown."""

    save_last_view(resolve_storage_dir(), view)

    return None


def last_view() -> dict[str, object] | None:
    """Return the parameters of the most recently recorded view."""

    return load_last_view(resolve_storage_dir())
