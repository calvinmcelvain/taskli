"""What a command hands back to the CLI."""

from dataclasses import dataclass, field
from typing import NamedTuple

from ..models.lists import TaskliList


class Change(NamedTuple):
    action: str
    item_id: str
    text: str
    # the display name, not the storage name.
    list_name: str


@dataclass
class CommandResult:
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    # what undoing the command reports, when that isn't ``messages``.
    undo_messages: list[str] = field(default_factory=list)
    exit_code: int = 0
    item_view: TaskliList | None = None
    tree_view: list[TaskliList] | None = None
