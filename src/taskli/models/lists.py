"""The task list model and its changes."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from .. import clock
from ..exceptions import (
    AmbiguousItemError,
    InvalidModifierValueError,
    InvalidPlacementError,
    InvalidReparentError,
    ItemNotFoundError,
)
from .attributes import Color
from .dates import midnight, next_due
from .items import TaskliItem
from .tree import (
    copy_attrs,
    copy_subtree,
    done_roots,
    filter_tree,
    find_siblings,
    planned_roots,
    planned_tree,
    prune_tree,
    reindex_tree,
    repeat_tree,
    sort_tree,
    sort_tree_by_id,
    started_tree,
    walk_items,
)

if TYPE_CHECKING:
    from .query import Filter, Sort

__all__ = ["TaskliList"]


def _resolve_root_id(item: TaskliItem, root_id: str | None) -> str:
    """Return ``root_id``, the top-level id a subtask needs, or ``item.id``."""

    new_id = item.id if root_id is None else root_id
    if "." in new_id:
        raise ValueError(f"'{new_id}' is not a top-level item id.")

    return new_id


def _index_of(siblings: list[TaskliItem], target: TaskliItem) -> int:
    """Return the position of ``target`` in ``siblings`` by identity."""

    return next(i for i, item in enumerate(siblings) if item is target)


def _build_item(
    item_id: str,
    text: str,
    attrs: dict[str, Any] | None,
    created_at: datetime | None,
    modified_at: datetime | None,
) -> TaskliItem:
    """Build a new item, stamping the times that aren't given."""

    resolved_created_at = created_at or clock.now()

    return TaskliItem(
        id=item_id,
        text=text,
        created_at=resolved_created_at,
        modified_at=modified_at or resolved_created_at,
        **(attrs or {}),
    )


class TaskliList(BaseModel):
    name: str
    color: Color | None = Color.WHITE
    items: list[TaskliItem] = Field(default_factory=list)
    # a filtered (deep-copied) view storage.save_list must refuse to write.
    view_only: bool = Field(default=False, exclude=True)

    def display_name(self, delimiter: str = ".") -> str:
        """Return the name with sublist segments joined by ``delimiter``."""

        return self.name.replace(".", delimiter)

    def sort_by(self, sort: Sort) -> None:
        """Sort ``items`` and every item's children in place by ``sort``."""

        self.items = sort_tree(self.items, sort)

        return None

    def set_color(self, color: Color) -> None:
        """Set the list's display color."""

        self.color = color

        return None

    def reindex(self) -> None:
        """Renumber subtasks to their positions; top-level ids are kept."""

        # ids are changed in place so references held by callers survive.
        for root in self.items:
            reindex_tree(root.children, f"{root.id}.")

        return None

    def sort_by_index(self) -> None:
        """Reorder each group of subtasks ascending by its current id."""

        for root in self.items:
            root.children = sort_tree_by_id(root.children)

        return None

    def resort(self, sort: Sort | None) -> None:
        """Sort by ``sort`` (None keeps the order), then reindex."""

        if sort is not None:
            self.sort_by(sort)
        self.reindex()

        return None

    def add_item(
        self,
        text: str,
        attrs: dict[str, Any] | None = None,
        *,
        item_id: str | None = None,
        created_at: datetime | None = None,
        modified_at: datetime | None = None,
        parent: TaskliItem | None = None,
    ) -> TaskliItem:
        """Append a new item under ``parent`` or at the top level."""

        # the caller must ensure item_id is unused; a parent ignores it.
        if parent is not None:
            # a later resort or reindex finalises this provisional id.
            new_id = f"{parent.id}.{len(parent.children) + 1}"
            container = parent.children
        elif item_id is not None:
            new_id = item_id
            container = self.items
        else:
            raise ValueError("a top-level item needs an item_id.")
        item = _build_item(new_id, text, attrs, created_at, modified_at)
        container.append(item)

        return item

    def add_beside(
        self,
        text: str,
        attrs: dict[str, Any] | None,
        anchor: TaskliItem,
        *,
        after: bool,
        item_id: str | None = None,
    ) -> TaskliItem:
        """Insert a new item next to ``anchor`` in its sibling group."""

        # the caller must ensure item_id is unused; a subtask ignores it.
        # a later resort or reindex finalises the ids, as with add_item.
        siblings = find_siblings(self.items, anchor)
        if siblings is None:
            raise ValueError("anchor is not in the list.")
        if siblings is self.items:
            if item_id is None:
                raise ValueError("a top-level item needs an item_id.")
            new_id = item_id
        else:
            parent_id = anchor.id.rpartition(".")[0]
            new_id = f"{parent_id}.{len(siblings) + 1}"
        item = _build_item(new_id, text, attrs, None, None)
        position = _index_of(siblings, anchor) + (1 if after else 0)
        siblings.insert(position, item)

        return item

    def place_item(
        self, item: TaskliItem, anchor: TaskliItem, *, after: bool
    ) -> None:
        """Move ``item`` next to its sibling ``anchor``, then reindex."""

        siblings = find_siblings(self.items, item)
        if siblings is None:
            raise ValueError("item is not in the list.")
        if anchor is item:
            raise InvalidPlacementError(
                f"cannot place #{item.id} next to itself."
            )
        if find_siblings(self.items, anchor) is not siblings:
            raise InvalidPlacementError(
                f"#{item.id} and #{anchor.id} are not under the same "
                "parent; an item can only be placed among its siblings."
            )
        self._detach(item)
        position = _index_of(siblings, anchor) + (1 if after else 0)
        siblings.insert(position, item)
        item.modified_at = clock.now()
        self.reindex()

        return None

    def get_item(self, item_id: str) -> TaskliItem:
        """Return the item anywhere in the tree with the given id."""

        matches = [
            item for item in walk_items(self.items) if item.id == item_id
        ]
        if not matches:
            raise ItemNotFoundError(
                f"no item with id {item_id} in list '{self.name}'."
            )

        # only a hand-edited file can hold the same id twice.
        if len(matches) > 1:
            raise AmbiguousItemError(
                f"id {item_id} is used more than once in list '{self.name}'; "
                "give each item its own id in the list's file."
            )

        return matches[0]

    def _detach(self, item: TaskliItem) -> None:
        """Take ``item`` and its subtree out of its sibling group."""

        container = find_siblings(self.items, item)
        if container is None:
            raise ValueError("item is not in the list.")
        container[:] = [
            existing for existing in container if existing is not item
        ]

        return None

    def remove_item(self, item: TaskliItem) -> None:
        """Remove ``item`` and its subtree, then reindex."""

        self._detach(item)
        self.reindex()

        return None

    def done_subtrees(self) -> list[TaskliItem]:
        """Return the roots of the subtrees ``prune`` would remove."""

        return done_roots(self.items)

    def prune(self) -> list[TaskliItem]:
        """Remove every fully-done subtree and return the removed items."""

        survivors, removed = prune_tree(self.items)
        self.items = survivors
        self.reindex()

        return removed

    def started_items(self, day: date) -> list[TaskliItem]:
        """Return copies of the items that have started by ``day``."""

        return started_tree(self.items, day)

    def filtered_items(
        self, item_filter: Filter, *, planned: bool | None = None
    ) -> list[TaskliItem]:
        """Return copies of the items narrowed to matching subtrees.

        Parameters
        ----------
        item_filter : Filter
            The filter to apply; an empty filter keeps every item.
        planned : bool | None, optional
            ``False`` drops the subtrees of items starting after today,
            and ``True`` keeps only those subtrees, along with their
            ancestors. By default ``None``, ignoring start dates.

        Returns
        -------
        list[TaskliItem]
            The matching items, and their ancestors, as copies.
        """

        # the copies are for rendering only and must never be saved.
        if planned is None:
            return filter_tree(self.items, item_filter)
        if planned:
            return planned_tree(self.items, item_filter, clock.today())

        return filter_tree(self.started_items(clock.today()), item_filter)

    def planned_count(self, item_filter: Filter) -> int:
        """Count the planned subtrees with an item matching a filter."""

        return sum(
            any(item_filter.matches(node) for node in walk_items([root]))
            for root in planned_roots(self.items, clock.today())
        )

    def copy_item(self, item: TaskliItem, new_id: str) -> TaskliItem:
        """Copy ``item`` and its subtree to the top level as ``new_id``."""

        new_item = self.add_item(
            item.text,
            copy_attrs(item),
            item_id=new_id,
            created_at=item.created_at,
            modified_at=clock.now(),
        )
        copy_subtree(item, new_item)

        return new_item

    def repeat_item(
        self, item: TaskliItem, root_id: str | None = None
    ) -> TaskliItem:
        """Add ``item``'s next occurrence beside it and move the rule there."""

        siblings = find_siblings(self.items, item)
        if siblings is None:
            raise ValueError("item is not in the list.")
        if item.recurrence is None:
            raise ValueError("item has no recurrence.")
        if siblings is self.items:
            if root_id is None:
                raise ValueError("a top-level item needs a root_id.")
            new_id = _resolve_root_id(item, root_id)
        else:
            # reindex finalises this provisional id.
            new_id = item.id

        # nothing changes until the date math and the copy have succeeded.
        old_due = item.due_date.date() if item.due_date else None
        due = next_due(item.recurrence, old_due)
        days = (due - (old_due or clock.today())).days
        try:
            fresh = repeat_tree(item, new_id, days)
        except OverflowError as error:
            raise InvalidModifierValueError(
                "a date in the repeated item is past the last date "
                "supported."
            ) from error
        fresh.due_date = midnight(due)

        siblings.append(fresh)
        self.reindex()
        for node in walk_items([item]):
            if node.recurrence is not None:
                node.edit({"recurrence": None})

        return fresh

    def move_item(
        self,
        item: TaskliItem,
        target: TaskliList,
        root_id: str | None = None,
    ) -> None:
        """Move ``item`` to the top level of ``target``, which may be self."""

        root_id = _resolve_root_id(item, root_id)
        self.remove_item(item)
        item.modified_at = clock.now()
        target.attach_item(item, None, root_id)

        return None

    def attach_item(
        self,
        item: TaskliItem,
        parent: TaskliItem | None,
        root_id: str | None = None,
    ) -> None:
        """Append a detached item under ``parent``, then reindex."""

        if parent is None:
            item.id = _resolve_root_id(item, root_id)
            self.items.append(item)
        else:
            parent.children.append(item)
        self.reindex()

        return None

    def reparent_item(
        self,
        item: TaskliItem,
        parent: TaskliItem | None,
        root_id: str | None = None,
    ) -> None:
        """Re-nest ``item`` under ``parent`` in this list, then reindex."""

        if parent is not None and (
            parent is item
            or any(node is parent for node in walk_items(item.children))
        ):
            message = (
                f"cannot nest #{item.id} under #{parent.id}: "
                "a task cannot be its own ancestor."
            )
            raise InvalidReparentError(message)
        if parent is None:
            root_id = _resolve_root_id(item, root_id)
        self._detach(item)
        self.attach_item(item, parent, root_id)

        return None
