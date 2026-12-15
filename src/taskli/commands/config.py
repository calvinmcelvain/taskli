"""Change a setting."""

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
