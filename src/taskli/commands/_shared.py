"""Helpers shared by more than one command."""

from datetime import date
from typing import cast

from .. import clock
from ..exceptions import (
    InvalidModifierValueError,
    InvalidPlacementError,
    TaskliError,
)
from ..models import registry
from ..models.items import TaskliItem
from ..models.lists import TaskliList
from ..models.stats import count_open_overdue
from ..models.trash import TrashEntry
from ..models.tree import walk_items
from ..workspace import Found, Workspace
from .result import CommandResult


def resolve_modifiers(raw: dict[str, object]) -> dict[str, object]:
    """Turn raw string modifier values into typed field values."""

    typed: dict[str, object] = {}
    for name, value in raw.items():
        attr = registry.ATTRIBUTES.get(name)
        if attr is None:
            raise InvalidModifierValueError(f"unknown modifier '{name}'.")
        parse = attr.parse
        if parse is None:
            typed[name] = value
            continue
        try:
            # the cli only ever supplies str modifier values.
            typed[name] = parse(cast(str, value))
        except InvalidModifierValueError:
            raise
        except (KeyError, ValueError, TaskliError) as error:
            raise InvalidModifierValueError(
                f"invalid value for '{name}': {value!r}."
            ) from error

    return typed


def per_item(typed: dict[str, object]) -> dict[str, object]:
    """Copy a typed modifier mapping, duplicating its list values."""

    return {
        key: list(value) if isinstance(value, list) else value
        for key, value in typed.items()
    }


def require_manual(ws: Workspace) -> None:
    """Raise unless default_sort is manual, which --before/--after need."""

    if ws.config.default_sort != registry.MANUAL_SORT:
        raise InvalidPlacementError(
            "--before/--after need default_sort manual; run "
            "'tk --config default_sort manual'."
        )

    return None


def touched_lists(resolved: list[Found]) -> list[TaskliList]:
    """Return the lists holding the resolved items, each once."""

    return list(
        {id(found.task_list): found.task_list for found in resolved}.values()
    )


def set_view(
    result: CommandResult,
    touched: list[TaskliList],
    searched: list[TaskliList],
    list_name: str | None,
) -> None:
    """Show the touched lists, or a named list no id was found in."""

    shown = touched
    if not shown and list_name is not None:
        shown = searched
    if len(shown) == 1:
        result.item_view = shown[0]
    elif shown:
        result.tree_view = shown

    return None


def walk_started(lists: list[TaskliList], today: date) -> list[TaskliItem]:
    """Return every started item across the lists, flattened."""

    return [
        item
        for task_list in lists
        for item in walk_items(task_list.started_items(today))
    ]


def open_overdue(lists: list[TaskliList], today: date) -> tuple[int, int]:
    """Return the overdue and open counts across the lists."""

    items = [
        item for task_list in lists for item in walk_items(task_list.items)
    ]

    # a planned item and its subtasks can't be overdue yet.
    return count_open_overdue(items, walk_started(lists, today))


def prune_list(ws: Workspace, task_list: TaskliList) -> list[TaskliItem]:
    """Prune a list without saving it, trashing the items if configured."""

    if ws.config.prune_to_trash:
        removed_at = clock.now()
        entries = [
            TrashEntry.from_item(task_list, item, removed_at)
            for item in task_list.done_subtrees()
        ]
        ws.send_to_trash(entries)

    return task_list.prune()
