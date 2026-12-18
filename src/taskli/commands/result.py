"""What a command hands back to the CLI."""

from dataclasses import dataclass, field
from typing import NamedTuple

from ..models.items import short_title
from ..models.lists import TaskliList


class Change(NamedTuple):
    action: str
    item_id: str
    text: str
    # the display name, not the storage name.
    list_name: str
    # lines about this change, printed as branches under it.
    notes: tuple[str, ...] = ()

    @property
    def summary(self) -> str:
        """Return the change as plain text, as the cli prints it."""

        title = short_title(self.text)

        return f"{self.action} #{self.item_id} {title} ({self.list_name})"


@dataclass
class CommandResult:
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    exit_code: int = 0
    item_view: TaskliList | None = None
    tree_view: list[TaskliList] | None = None
