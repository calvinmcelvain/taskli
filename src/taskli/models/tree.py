"""Functions on trees of items."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from .. import clock
from . import registry
from .ids import id_key
from .items import TaskliItem

if TYPE_CHECKING:
    from .query import Filter, Sort

__all__ = [
    "copy_attrs",
    "copy_subtree",
    "done_roots",
    "filter_tree",
    "find_siblings",
    "planned_roots",
    "planned_tree",
    "prune_tree",
    "reindex_tree",
    "repeat_tree",
    "sort_tree",
    "sort_tree_by_id",
    "started_tree",
    "walk_items",
]


def walk_items(items: list[TaskliItem]) -> list[TaskliItem]:
    """Flatten an item forest in pre-order, parents before children."""

    flat: list[TaskliItem] = []
    for item in items:
        flat.append(item)
        flat.extend(walk_items(item.children))

    return flat


def reindex_tree(items: list[TaskliItem], prefix: str) -> None:
    """Renumber a group of subtasks and their descendants positionally."""

    for position, item in enumerate(items, start=1):
        item.id = f"{prefix}{position}"
        reindex_tree(item.children, f"{item.id}.")

    return None


def sort_tree(items: list[TaskliItem], sort: Sort) -> list[TaskliItem]:
    """Sort a sibling group by ``sort``, then recurse into children."""

    ordered = sorted(items, key=sort.key, reverse=sort.descending)
    for item in ordered:
        item.children = sort_tree(item.children, sort)

    return ordered


def sort_tree_by_id(items: list[TaskliItem]) -> list[TaskliItem]:
    """Reorder a sibling group ascending by id, recursively."""

    ordered = sorted(items, key=lambda item: id_key(item.id))
    for item in ordered:
        item.children = sort_tree_by_id(item.children)

    return ordered


def find_siblings(
    items: list[TaskliItem], target: TaskliItem
) -> list[TaskliItem] | None:
    """Return the sibling list holding ``target`` by identity, or None."""

    if any(item is target for item in items):
        return items
    for item in items:
        found = find_siblings(item.children, target)
        if found is not None:
            return found

    return None


def prune_tree(
    items: list[TaskliItem],
) -> tuple[list[TaskliItem], list[TaskliItem]]:
    """Drop fully-done subtrees bottom-up; return (survivors, removed)."""

    survivors: list[TaskliItem] = []
    removed: list[TaskliItem] = []
    for item in items:
        kept_children, child_removed = prune_tree(item.children)
        item.children = kept_children
        removed.extend(child_removed)
        if item.done and not item.children:
            removed.append(item)
        else:
            survivors.append(item)

    return survivors, removed


def done_roots(items: list[TaskliItem]) -> list[TaskliItem]:
    """Return the root of each maximal fully-done subtree, in pre-order."""

    roots: list[TaskliItem] = []
    for item in items:
        if all(node.done for node in walk_items([item])):
            roots.append(item)
        else:
            roots.extend(done_roots(item.children))

    return roots


def _narrowed(item: TaskliItem, children: list[TaskliItem]) -> TaskliItem:
    """Copy ``item`` with ``children`` and its own ``tags`` list."""

    return item.model_copy(
        update={"children": children, "tags": list(item.tags)}
    )


def filter_tree(
    items: list[TaskliItem], item_filter: Filter
) -> list[TaskliItem]:
    """Copy items that match ``item_filter`` or have a kept child."""

    # each copy gets its own tags and children, so none aliases an original.
    kept: list[TaskliItem] = []
    for item in items:
        kept_children = filter_tree(item.children, item_filter)
        if item_filter.matches(item) or kept_children:
            kept.append(_narrowed(item, kept_children))

    return kept


def started_tree(items: list[TaskliItem], day: date) -> list[TaskliItem]:
    """Copy items, dropping every subtree whose root starts after ``day``."""

    return [
        _narrowed(item, started_tree(item.children, day))
        for item in items
        if not item.starts_after(day)
    ]


def planned_roots(items: list[TaskliItem], day: date) -> list[TaskliItem]:
    """Return the topmost items starting after ``day``, in pre-order."""

    roots: list[TaskliItem] = []
    for item in items:
        if item.starts_after(day):
            roots.append(item)
        else:
            roots.extend(planned_roots(item.children, day))

    return roots


def planned_tree(
    items: list[TaskliItem], item_filter: Filter, day: date
) -> list[TaskliItem]:
    """Copy the filtered planned subtrees along with their ancestors."""

    kept: list[TaskliItem] = []
    for item in items:
        if item.starts_after(day):
            kept.extend(filter_tree([item], item_filter))
            continue

        # an ancestor's own match doesn't count, since it isn't planned.
        kept_children = planned_tree(item.children, item_filter, day)
        if kept_children:
            kept.append(_narrowed(item, kept_children))

    return kept


def copy_attrs(item: TaskliItem) -> dict[str, Any]:
    """Return the attributes a copy of ``item`` carries over."""

    # the add-settable attributes are exactly the ones a copy should
    # carry today; test_add_modifiers_in_column_order pins the set.
    attrs: dict[str, Any] = {
        name: getattr(item, name) for name in registry.modifiable("add")
    }
    attrs["tags"] = list(item.tags)  # own list object per copy.

    return attrs


def repeat_tree(item: TaskliItem, new_id: str, days: int) -> TaskliItem:
    """Return a fresh todo copy of a subtree with its dates moved ``days``."""

    attrs = copy_attrs(item)
    shift = timedelta(days=days)
    for name in ("due_date", "start_date"):
        if attrs[name] is not None:
            attrs[name] = attrs[name] + shift

    now = clock.now()
    fresh = TaskliItem(
        id=new_id,
        text=item.text,
        created_at=now,
        modified_at=now,
        **attrs,
    )
    fresh.children = [
        repeat_tree(child, f"{new_id}.{position}", days)
        for position, child in enumerate(item.children, start=1)
    ]

    return fresh


def copy_subtree(src: TaskliItem, dest_item: TaskliItem) -> None:
    """Recursively copy ``src``'s children into ``dest_item``'s subtree."""

    now = clock.now()
    for child in src.children:
        new_child = TaskliItem(
            id=f"{dest_item.id}.{len(dest_item.children) + 1}",
            text=child.text,
            created_at=child.created_at,
            modified_at=now,
            **copy_attrs(child),
        )
        dest_item.children.append(new_child)
        copy_subtree(child, new_child)

    return None
