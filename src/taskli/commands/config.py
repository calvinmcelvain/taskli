"""Change a setting, or a saved view."""

from ..env import resolve_storage_dir
from ..storage.config import load_config
from ..workspace import Workspace
from ._run import undoable
from .result import CommandResult


@undoable
def set_config(ws: Workspace, key: str, value: str) -> CommandResult:
    """Set a config value, resorting every list if the sort changed."""

    ws.config.set_value(key, value)
    ws.save_config()

    if key == "default_sort":
        ws.resort_all()

    return CommandResult(messages=[f"set '{key}' to '{value}'."])


@undoable
def save_view(ws: Workspace, name: str, flags: str) -> CommandResult:
    """Save a view's flags under a name, replacing any earlier one."""

    ws.config.save_view(name, flags)
    ws.save_config()

    return CommandResult(messages=[f"saved view '{name}': {flags}"])


@undoable
def drop_view(ws: Workspace, name: str) -> CommandResult:
    """Remove a saved view."""

    ws.config.drop_view(name)
    ws.save_config()

    return CommandResult(messages=[f"dropped view '{name}'."])


def view_flags(name: str) -> str:
    """Return the flags saved under a view's name."""

    return load_config(resolve_storage_dir()).view_flags(name)
