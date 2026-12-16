"""Save, drop, and read saved views."""

from ..env import resolve_storage_dir
from ..workspace import Workspace
from ._run import undoable
from .result import CommandResult


@undoable
def save_view(ws: Workspace, name: str, flags: str) -> CommandResult:
    """Save flags as a view, replacing any view of that name."""

    ws.views.save(name, flags)
    ws.save_views()

    return CommandResult(messages=[f"saved view '{name}': {flags}"])


@undoable
def drop_view(ws: Workspace, name: str) -> CommandResult:
    """Remove a saved view."""

    ws.views.drop(name)
    ws.save_views()

    return CommandResult(messages=[f"dropped view '{name}'."])


def view_flags(name: str) -> str:
    """Return a saved view's flags."""

    return Workspace.for_reading(resolve_storage_dir()).views.flags(name)


def list_views() -> dict[str, str]:
    """Return every saved view's flags by name."""

    return dict(Workspace.for_reading(resolve_storage_dir()).views.views)
