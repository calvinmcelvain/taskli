"""Models for removed items kept in the trash."""

from datetime import datetime, timedelta

from pydantic import BaseModel, Field

from .tasks import TaskliItem, TaskliList, walk_items

__all__ = ["Trash", "TrashEntry"]


class TrashEntry(BaseModel):
    item: TaskliItem
    list_name: str
    # both parent fields are None for an item removed from the top level.
    # migrating the trash clears only parent_path, so it can be None while
    # parent_created_at is still set.
    parent_path: str | None = None
    parent_created_at: datetime | None = None
    removed_at: datetime

    @classmethod
    def from_item(
        cls, task_list: TaskliList, item: TaskliItem, removed_at: datetime
    ) -> "TrashEntry":
        """Build an entry for an item that is still in its list.

        The item is deep-copied, so reindexing the list afterwards does
        not change the path recorded in the entry.

        Parameters
        ----------
        task_list : TaskliList
            The list holding the item.
        item : TaskliItem
            The item about to be removed, with its subtree.
        removed_at : datetime
            The time of removal.

        Returns
        -------
        TrashEntry
            The new entry.
        """

        parent_path = item.id.rpartition(".")[0] or None
        parent_created_at = None
        if parent_path is not None:
            # matched by identity, since a hand-edited file can use the
            # parent's id twice, or have a dotted id at the top level.
            parent_created_at = next(
                (
                    node.created_at
                    for node in walk_items(task_list.items)
                    if any(child is item for child in node.children)
                ),
                None,
            )

        return cls(
            item=item.model_copy(deep=True),
            list_name=task_list.name,
            parent_path=parent_path,
            parent_created_at=parent_created_at,
            removed_at=removed_at,
        )

    def find_parent(self, task_list: TaskliList) -> TaskliItem | None:
        """Find the item this entry was nested under.

        The parent is matched on its creation time, since its path may
        have changed. When several items share that time, the one still
        at the recorded path is preferred.

        Parameters
        ----------
        task_list : TaskliList
            The list to search.

        Returns
        -------
        TaskliItem | None
            The parent, or ``None`` when the item was at the top level or
            its parent is gone.
        """

        if self.parent_created_at is None:
            return None
        matches = [
            item
            for item in walk_items(task_list.items)
            if item.created_at == self.parent_created_at
        ]
        for match in matches:
            if match.id == self.parent_path:
                return match

        return matches[0] if matches else None


class Trash(BaseModel):
    # newest first; an entry's trash number is its 1-based position.
    entries: list[TrashEntry] = Field(default_factory=list)

    def add(self, entries: list[TrashEntry]) -> None:
        """Put new entries at the front, keeping their order.

        Parameters
        ----------
        entries : list[TrashEntry]
            The entries to add.
        """

        self.entries = [*entries, *self.entries]

        return None

    def take(self, numbers: list[str]) -> tuple[list[TrashEntry], list[str]]:
        """Remove and return entries by trash number.

        Every number refers to a position before anything is removed, and
        repeated numbers count once.

        Parameters
        ----------
        numbers : list[str]
            The trash numbers to take.

        Returns
        -------
        tuple[list[TrashEntry], list[str]]
            The taken entries in trash order, then the numbers matching
            no entry in the order given.
        """

        wanted = list(dict.fromkeys(numbers))
        numbered = {
            str(position): entry
            for position, entry in enumerate(self.entries, start=1)
        }
        taken = [entry for n, entry in numbered.items() if n in wanted]
        unknown = [n for n in wanted if n not in numbered]
        self.entries = [
            entry for n, entry in numbered.items() if n not in wanted
        ]

        return taken, unknown

    def purge(self, days: int, now: datetime) -> None:
        """Drop entries removed more than ``days`` days ago.

        Parameters
        ----------
        days : int
            The retention window; ``0`` keeps every entry.
        now : datetime
            The time to measure the window from.
        """

        if days == 0:
            return None
        cutoff = now - timedelta(days=days)
        self.entries = [
            entry for entry in self.entries if entry.removed_at >= cutoff
        ]

        return None

    def rename_lists(self, renames: dict[str, str]) -> bool:
        """Update the origin list name of entries from renamed lists.

        Parameters
        ----------
        renames : dict[str, str]
            New list names keyed by old name, both in dotted form.

        Returns
        -------
        bool
            True when any entry changed.
        """

        changed = False
        for entry in self.entries:
            new_name = renames.get(entry.list_name, entry.list_name)
            if new_name != entry.list_name:
                entry.list_name = new_name
                changed = True

        return changed
