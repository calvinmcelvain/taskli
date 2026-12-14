"""Tasks & task list models."""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, field_serializer, field_validator

from ..exceptions import (
    AmbiguousItemError,
    InvalidReparentError,
    ItemNotFoundError,
)
from . import registry
from .attributes import Color, Priority, Status
from .dates import today
from .paths import path_key
from .query import Filter, Sort

__all__ = ["TaskliItem", "TaskliList", "walk_items"]


class TaskliItem(BaseModel):
    id: str
    text: str
    status: Status = Status.TODO
    priority: Priority = Priority.MEDIUM
    tags: list[str] = Field(default_factory=list)
    created_at: datetime
    modified_at: datetime | None = None
    completed_at: datetime | None = None
    due_date: datetime | None = None
    start_date: datetime | None = None
    description: str | None = None
    children: list["TaskliItem"] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        path_key(value)  # rejects a non-numeric or empty segment.

        return value

    @field_serializer("status")
    def _serialize_status(self, value: Status) -> str:
        return value.label

    @field_serializer("priority")
    def _serialize_priority(self, value: Priority) -> str:
        return value.label

    @property
    def done(self) -> bool:
        """Whether the item's status is ``Status.DONE``.

        Returns
        -------
        bool
            True if the item is done.
        """

        return self.status == Status.DONE

    @property
    def is_root(self) -> bool:
        """Whether the item's id is a top-level one.

        Returns
        -------
        bool
            True if the id has no ``"."``, i.e. the item is not a
            subtask.
        """

        return "." not in self.id

    def starts_after(self, day: date) -> bool:
        """Whether the item is not done and starts later than ``day``.

        Parameters
        ----------
        day : date
            The calendar day to compare against.

        Returns
        -------
        bool
            True if the item is still planned as of ``day``; an item
            with no start date never is.
        """

        return (
            not self.done
            and self.start_date is not None
            and self.start_date.date() > day
        )


TaskliItem.model_rebuild()


def walk_items(items: list[TaskliItem]) -> list[TaskliItem]:
    """Flatten an item forest to pre-order DFS.

    Parameters
    ----------
    items : list[TaskliItem]
        The top-level items to walk.

    Returns
    -------
    list[TaskliItem]
        Every item in the forest, each parent before its own children
        and siblings in list order.
    """

    flat: list[TaskliItem] = []
    for item in items:
        flat.append(item)
        flat.extend(walk_items(item.children))

    return flat


def _reindex(items: list[TaskliItem], prefix: str) -> None:
    """Renumber a group of subtasks and their descendants positionally."""

    for position, item in enumerate(items, start=1):
        item.id = f"{prefix}{position}"
        _reindex(item.children, f"{item.id}.")


def _resolve_root_id(item: TaskliItem, root_id: str | None) -> str:
    """Return ``item``'s id for the top level, rejecting a nested one."""

    new_id = item.id if root_id is None else root_id
    if "." in new_id:
        raise ValueError(f"'{new_id}' is not a top-level item id.")

    return new_id


def _sort_tree(items: list[TaskliItem], sort: Sort) -> list[TaskliItem]:
    """Sort a sibling group by ``sort``, then recurse into children."""

    ordered = sorted(items, key=sort.key, reverse=sort.descending)
    for item in ordered:
        item.children = _sort_tree(item.children, sort)

    return ordered


def _sort_tree_by_path(items: list[TaskliItem]) -> list[TaskliItem]:
    """Reorder a sibling group ascending by path key, recursively."""

    ordered = sorted(items, key=lambda item: path_key(item.id))
    for item in ordered:
        item.children = _sort_tree_by_path(item.children)

    return ordered


def _find_container(
    items: list[TaskliItem], target: TaskliItem
) -> list[TaskliItem] | None:
    """Return the sibling list holding ``target`` by identity, or None."""

    if any(item is target for item in items):
        return items
    for item in items:
        found = _find_container(item.children, target)
        if found is not None:
            return found

    return None


def _prune_tree(
    items: list[TaskliItem],
) -> tuple[list[TaskliItem], list[TaskliItem]]:
    """Drop fully-done subtrees bottom-up; return (survivors, removed)."""

    survivors: list[TaskliItem] = []
    removed: list[TaskliItem] = []
    for item in items:
        kept_children, child_removed = _prune_tree(item.children)
        item.children = kept_children
        removed.extend(child_removed)
        if item.done and not item.children:
            removed.append(item)
        else:
            survivors.append(item)

    return survivors, removed


def _done_roots(items: list[TaskliItem]) -> list[TaskliItem]:
    """Return the root of each maximal fully-done subtree, in pre-order."""

    roots: list[TaskliItem] = []
    for item in items:
        if all(node.done for node in walk_items([item])):
            roots.append(item)
        else:
            roots.extend(_done_roots(item.children))

    return roots


def _narrowed(item: TaskliItem, children: list[TaskliItem]) -> TaskliItem:
    """Copy ``item`` with ``children`` and its own ``tags`` list."""

    return item.model_copy(
        update={"children": children, "tags": list(item.tags)}
    )


def _filter_tree(
    items: list[TaskliItem], item_filter: Filter
) -> list[TaskliItem]:
    """Copy items that match ``item_filter`` or have a kept child.

    Each kept item is a fresh copy with its mutable state (``tags``,
    ``children``) replaced, so the returned forest never aliases the
    originals.
    """

    kept: list[TaskliItem] = []
    for item in items:
        kept_children = _filter_tree(item.children, item_filter)
        if item_filter.matches(item) or kept_children:
            kept.append(_narrowed(item, kept_children))

    return kept


def _started_tree(items: list[TaskliItem], day: date) -> list[TaskliItem]:
    """Copy items, dropping every subtree whose root starts after ``day``."""

    return [
        _narrowed(item, _started_tree(item.children, day))
        for item in items
        if not item.starts_after(day)
    ]


def _planned_roots(items: list[TaskliItem], day: date) -> list[TaskliItem]:
    """Return the topmost items starting after ``day``, in pre-order."""

    roots: list[TaskliItem] = []
    for item in items:
        if item.starts_after(day):
            roots.append(item)
        else:
            roots.extend(_planned_roots(item.children, day))

    return roots


def _planned_tree(
    items: list[TaskliItem], item_filter: Filter, day: date
) -> list[TaskliItem]:
    """Copy the filtered planned subtrees along with their ancestors."""

    kept: list[TaskliItem] = []
    for item in items:
        if item.starts_after(day):
            kept.extend(_filter_tree([item], item_filter))
            continue

        # an ancestor's own match doesn't count, since it isn't planned.
        kept_children = _planned_tree(item.children, item_filter, day)
        if kept_children:
            kept.append(_narrowed(item, kept_children))

    return kept


def _copy_subtree(src: TaskliItem, dest_item: TaskliItem) -> None:
    """Recursively copy ``src``'s children into ``dest_item``'s subtree."""

    now = datetime.now()
    for child in src.children:
        attrs: dict[str, Any] = {
            name: getattr(child, name) for name in registry.modifiable("add")
        }
        attrs["tags"] = list(child.tags)  # own list object per copy.
        new_child = TaskliItem(
            id=f"{dest_item.id}.{len(dest_item.children) + 1}",
            text=child.text,
            created_at=child.created_at,
            modified_at=now,
            **attrs,
        )
        dest_item.children.append(new_child)
        _copy_subtree(child, new_child)


class TaskliList(BaseModel):
    name: str
    color: Color | None = Color.WHITE
    items: list[TaskliItem] = Field(default_factory=list)
    # a filtered (deep-copied) view storage.save_list must refuse to write.
    view_only: bool = Field(default=False, exclude=True)

    def display_name(self, delimiter: str = ".") -> str:
        """Render the name with sublist segments joined by ``delimiter``.

        Parameters
        ----------
        delimiter : str, optional
            Delimiter to substitute for the storage-form ".", by default
            ".".

        Returns
        -------
        str
            The name in display form.
        """

        return self.name.replace(".", delimiter)

    def sort_by(self, sort: Sort) -> None:
        """Sort ``items`` in place under ``sort``.

        Every item's ``children`` are sorted the same way, recursively.

        Parameters
        ----------
        sort : Sort
            The sort mode to apply.
        """

        self.items = _sort_tree(self.items, sort)

        return None

    def set_color(self, color: Color) -> None:
        """Set the list's display color.

        Parameters
        ----------
        color : Color
            The new color.
        """

        self.color = color

        return None

    def reindex(self) -> None:
        """Renumber subtasks to their positional paths under their root.

        Top-level items keep their ids. The children of ``"142"`` become
        ``"142.1"``, ``"142.2"``, ...; recursively. Ids are mutated in
        place so held references survive.
        """

        for root in self.items:
            _reindex(root.children, f"{root.id}.")

        return None

    def sort_by_index(self) -> None:
        """Reorder each group of subtasks ascending by its current path.

        Top-level items keep their current order.
        """

        for root in self.items:
            root.children = _sort_tree_by_path(root.children)

        return None

    def resort(self, sort: Sort) -> None:
        """Sort ``items`` by ``sort``, then reindex to match the new order.

        Top-level items may change position but keep their ids.

        Parameters
        ----------
        sort : Sort
            The sort mode to apply.
        """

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
        parent_path: str | None = None,
    ) -> TaskliItem:
        """Create and append a new item, returning it.

        Parameters
        ----------
        text : str
            The item's description.
        attrs : dict[str, Any] | None, optional
            Typed field values keyed by pydantic field name (e.g.
            ``{"priority": Priority.HIGH, "tags": ["x"]}``). Present
            keys are validated and absent ones defaulted by the
            ``TaskliItem`` constructor. By default none.
        item_id : str | None, optional
            The new item's id, required at the top level. The caller
            must make sure it is unused. Ignored with ``parent_path``.
        created_at : datetime | None, optional
            Creation timestamp, by default ``datetime.now()``. Set by
            ``copy_item`` to preserve the source item's timestamp.
        modified_at : datetime | None, optional
            Last-modified timestamp, by default the resolved
            ``created_at``. Set by ``copy_item`` to the time of copy.
        parent_path : str | None, optional
            The dotted path of an existing item to nest the new item
            under. By default none, appending at the top level. The
            provisional child id is finalised by a later
            ``resort``/``reindex``.

        Returns
        -------
        TaskliItem
            The newly created item.
        """

        resolved_created_at = created_at or datetime.now()
        if parent_path is not None:
            parent = self.get_item(parent_path)
            new_id = f"{parent.id}.{len(parent.children) + 1}"
            container = parent.children
        elif item_id is not None:
            new_id = item_id
            container = self.items
        else:
            raise ValueError("a top-level item needs an item_id.")
        item = TaskliItem(
            id=new_id,
            text=text,
            created_at=resolved_created_at,
            modified_at=modified_at or resolved_created_at,
            **(attrs or {}),
        )
        container.append(item)

        return item

    def get_item(self, item_id: str | int) -> TaskliItem:
        """Return the item anywhere in the tree with the given id.

        Parameters
        ----------
        item_id : str | int
            A top-level item's id, or a subtask's dotted path starting
            with it. An ``int`` is normalised to its string form.

        Returns
        -------
        TaskliItem
            The matching item.
        """

        path = str(item_id)
        matches = [item for item in walk_items(self.items) if item.id == path]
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

    def mark_done_ref(self, item: TaskliItem) -> TaskliItem:
        """Mark a resolved item done and set its completion timestamp.

        Parameters
        ----------
        item : TaskliItem
            The item to mark done.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        now = datetime.now()
        item.status = Status.DONE
        item.completed_at = now
        item.modified_at = now

        return item

    def mark_done(self, item_id: str | int) -> TaskliItem:
        """Mark an item done and set its completion timestamp.

        Parameters
        ----------
        item_id : str | int
            The item's id.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        return self.mark_done_ref(self.get_item(item_id))

    def mark_undone_ref(self, item: TaskliItem) -> TaskliItem:
        """Reset a resolved item to todo and clear its completion timestamp.

        Resets from either ``Status.DONE`` or ``Status.IN_PROGRESS``.

        Parameters
        ----------
        item : TaskliItem
            The item to reset.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        item.status = Status.TODO
        item.completed_at = None
        item.modified_at = datetime.now()

        return item

    def mark_undone(self, item_id: str | int) -> TaskliItem:
        """Reset an item to todo and clear its completion timestamp.

        Resets from either ``Status.DONE`` or ``Status.IN_PROGRESS``.

        Parameters
        ----------
        item_id : str | int
            The item's id.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        return self.mark_undone_ref(self.get_item(item_id))

    def mark_in_progress_ref(self, item: TaskliItem) -> TaskliItem:
        """Mark a resolved item in progress; clear its completion timestamp.

        Parameters
        ----------
        item : TaskliItem
            The item to mark in progress.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        item.status = Status.IN_PROGRESS
        item.completed_at = None
        item.modified_at = datetime.now()

        return item

    def mark_in_progress(self, item_id: str | int) -> TaskliItem:
        """Mark an item in progress and clear its completion timestamp.

        Parameters
        ----------
        item_id : str | int
            The item's id.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        return self.mark_in_progress_ref(self.get_item(item_id))

    def remove_item_ref(self, item: TaskliItem) -> None:
        """Remove a resolved item and its subtree, then reindex.

        Parameters
        ----------
        item : TaskliItem
            The item to remove; its children travel with it.
        """

        container = _find_container(self.items, item)
        if container is None:
            raise ValueError("item is not in the list.")
        container[:] = [
            existing for existing in container if existing is not item
        ]
        self.reindex()

    def remove_item(self, item_id: str | int) -> None:
        """Remove an item and its subtree from the list.

        Parameters
        ----------
        item_id : str | int
            The item's id.
        """

        self.remove_item_ref(self.get_item(item_id))

    def done_subtrees(self) -> list[TaskliItem]:
        """Return the roots of the subtrees ``prune`` would remove.

        A done item with an un-done descendant is not a root itself, but
        its fully-done child subtrees are. Nothing is modified.

        Returns
        -------
        list[TaskliItem]
            The live root of each maximal fully-done subtree, in
            pre-order.
        """

        return _done_roots(self.items)

    def prune(self) -> list[TaskliItem]:
        """Remove every item whose entire subtree is done.

        A done item is kept when it still has a surviving un-done
        descendant; done leaves are always removed.

        Returns
        -------
        list[TaskliItem]
            Every removed item, as one flat list.
        """

        survivors, removed = _prune_tree(self.items)
        self.items = survivors
        self.reindex()

        return removed

    def edit_item(
        self, item_id: str | int, attrs: dict[str, object]
    ) -> TaskliItem:
        """Apply a mapping of typed field values to an existing item.

        Assignment is a bare ``setattr`` with no pydantic validation
        (``TaskliItem`` has no ``validate_assignment``); callers are
        responsible for passing already-valid typed values.

        Parameters
        ----------
        item_id : str | int
            The item's id.
        attrs : dict[str, object]
            Field values keyed by pydantic field name. An empty
            mapping is a no-op and leaves ``modified_at`` untouched.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        item = self.get_item(item_id)
        for name, value in attrs.items():
            setattr(item, name, value)
        if attrs:
            item.modified_at = datetime.now()

        return item

    def started_items(self, day: date) -> list[TaskliItem]:
        """Return fresh copies of the items that have started by ``day``.

        An item starting after ``day`` is dropped with its whole subtree.

        Parameters
        ----------
        day : date
            The last calendar day a start date may fall on.

        Returns
        -------
        list[TaskliItem]
            The remaining items as independent copies.
        """

        return _started_tree(self.items, day)

    def filtered_items(
        self, item_filter: Filter, *, planned: bool | None = None
    ) -> list[TaskliItem]:
        """Return a forest of fresh copies narrowed to matching subtrees.

        An item is kept when it matches ``item_filter`` or any of its
        descendants does. Each kept item is a copy with its mutable state
        replaced, so the originals are left untouched -- these views are
        for rendering only and must never be persisted.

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
            The matching items as independent copies.
        """

        if planned is None:
            return _filter_tree(self.items, item_filter)
        if planned:
            return _planned_tree(self.items, item_filter, today())

        return _filter_tree(self.started_items(today()), item_filter)

    def planned_count(self, item_filter: Filter) -> int:
        """Count the planned subtrees with an item matching a filter.

        Parameters
        ----------
        item_filter : Filter
            The filter to apply; an empty filter counts every planned
            subtree.

        Returns
        -------
        int
            The number of topmost items starting after today whose
            subtree has a match.
        """

        return sum(
            any(item_filter.matches(node) for node in walk_items([root]))
            for root in _planned_roots(self.items, today())
        )

    def add_tags(self, item_id: str | int, tags: list[str]) -> TaskliItem:
        """Append new tags to an item's existing tags, deduplicated.

        Parameters
        ----------
        item_id : str | int
            The item's id.
        tags : list[str]
            Tags to add, in addition to any the item already has.

        Returns
        -------
        TaskliItem
            The updated item.
        """

        item = self.get_item(item_id)
        item.tags = item.tags + [t for t in tags if t not in item.tags]
        item.modified_at = datetime.now()

        return item

    def copy_item_ref(
        self, item: TaskliItem, target: "TaskliList", new_id: str
    ) -> TaskliItem:
        """Copy a resolved item and its subtree into another list.

        The copy becomes a top-level item. It and its descendants are
        fresh items that keep the source's ``created_at``, with
        ``modified_at`` stamped with the time of copy and the status
        reset to the ``TaskliItem`` default.

        Parameters
        ----------
        item : TaskliItem
            The item to copy.
        target : TaskliList
            The list to copy the item into.
        new_id : str
            The copy's top-level id.

        Returns
        -------
        TaskliItem
            The newly created top-level item in ``target``.
        """

        # the add-settable attributes are exactly the ones a copy should
        # carry today; test_add_modifiers_in_column_order pins the set.
        attrs: dict[str, Any] = {
            name: getattr(item, name) for name in registry.modifiable("add")
        }
        attrs["tags"] = list(item.tags)  # own list object per copy.

        new_item = target.add_item(
            item.text,
            attrs,
            item_id=new_id,
            created_at=item.created_at,
            modified_at=datetime.now(),
        )
        _copy_subtree(item, new_item)

        return new_item

    def copy_item(
        self, item_id: str | int, target: "TaskliList", new_id: str
    ) -> TaskliItem:
        """Copy an item and its subtree into another list.

        The copy becomes a top-level item. It and its descendants are
        fresh items that keep the source's ``created_at``, with
        ``modified_at`` stamped with the time of copy and the status
        reset to the ``TaskliItem`` default.

        Parameters
        ----------
        item_id : str | int
            The item's id in ``self``.
        target : TaskliList
            The list to copy the item into.
        new_id : str
            The copy's top-level id.

        Returns
        -------
        TaskliItem
            The newly created top-level item in ``target``.
        """

        return self.copy_item_ref(self.get_item(item_id), target, new_id)

    def move_item_ref(
        self,
        item: TaskliItem,
        target: "TaskliList",
        root_id: str | None = None,
    ) -> TaskliItem:
        """Move a resolved item to the top level of a list.

        The same ``TaskliItem`` object (and its whole subtree) is
        detached from ``self`` and appended to ``target``, so every
        status and timestamp is kept, except that the item's
        ``modified_at`` is stamped with the time of the move.

        Parameters
        ----------
        item : TaskliItem
            The item to move; its subtree travels with it.
        target : TaskliList
            The list to move the item into; may be ``self``.
        root_id : str | None, optional
            The item's new top-level id, required for a subtask. By
            default none, keeping a top-level item's own id.

        Returns
        -------
        TaskliItem
            The moved item.
        """

        root_id = _resolve_root_id(item, root_id)
        self.remove_item_ref(item)
        item.modified_at = datetime.now()

        return target.attach_item_ref(item, None, root_id)

    def move_item(
        self,
        item_id: str | int,
        target: "TaskliList",
        root_id: str | None = None,
    ) -> TaskliItem:
        """Move an item to the top level of a list.

        Every status and timestamp is kept, except that the item's
        ``modified_at`` is stamped with the time of the move.

        Parameters
        ----------
        item_id : str | int
            The item's id in ``self``.
        target : TaskliList
            The list to move the item into; may be ``self``.
        root_id : str | None, optional
            The item's new top-level id, required for a subtask. By
            default none, keeping a top-level item's own id.

        Returns
        -------
        TaskliItem
            The moved item.
        """

        return self.move_item_ref(self.get_item(item_id), target, root_id)

    def attach_item_ref(
        self,
        item: TaskliItem,
        parent: TaskliItem | None,
        root_id: str | None = None,
    ) -> TaskliItem:
        """Append a detached item and its subtree, then reindex.

        The same ``TaskliItem`` object is appended, so its status and
        timestamps are left untouched; only ids change.

        Parameters
        ----------
        item : TaskliItem
            The item to attach; it must not already be in the list.
        parent : TaskliItem | None
            The item to nest ``item`` under, or ``None`` for the top
            level.
        root_id : str | None, optional
            The item's id at the top level, required when its own id is
            a subtask's. By default none, keeping its own id. Ignored
            with a ``parent``.

        Returns
        -------
        TaskliItem
            The attached item.
        """

        if parent is None:
            item.id = _resolve_root_id(item, root_id)
            self.items.append(item)
        else:
            parent.children.append(item)
        self.reindex()

        return item

    def reparent_item_ref(
        self,
        item: TaskliItem,
        parent: TaskliItem | None,
        root_id: str | None = None,
    ) -> TaskliItem:
        """Re-nest a resolved item under ``parent``, then reindex.

        This is an identity splice: the same ``TaskliItem`` object (and
        its whole subtree) is detached and re-appended, so ``status``,
        ``completed_at``, ``modified_at``, and ``created_at`` are all
        left untouched; only ids change.

        Parameters
        ----------
        item : TaskliItem
            The item to move; its children travel with it.
        parent : TaskliItem | None
            The item to nest ``item`` under, or ``None`` for the top
            level.
        root_id : str | None, optional
            The item's new top-level id, required to un-nest a subtask.
            By default none, keeping a top-level item's own id. Ignored
            with a ``parent``.

        Returns
        -------
        TaskliItem
            The re-nested item.
        """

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
        container = _find_container(self.items, item)
        if container is None:
            raise ValueError("item is not in the list.")
        container[:] = [
            existing for existing in container if existing is not item
        ]

        return self.attach_item_ref(item, parent, root_id)

    def reparent_item(
        self,
        item_id: str | int,
        parent_path: str | None,
        root_id: str | None = None,
    ) -> TaskliItem:
        """Re-nest an item under another item in the same list.

        Parameters
        ----------
        item_id : str | int
            The item's id.
        parent_path : str | None
            The dotted path of the item to nest under, or ``None`` to
            un-nest to the top level.
        root_id : str | None, optional
            The item's new top-level id, required to un-nest a subtask.
            By default none, keeping a top-level item's own id. Ignored
            with a ``parent_path``.

        Returns
        -------
        TaskliItem
            The re-nested item.
        """

        item = self.get_item(item_id)
        if parent_path is None:
            parent = None
        else:
            parent = self.get_item(parent_path)

        return self.reparent_item_ref(item, parent, root_id)
