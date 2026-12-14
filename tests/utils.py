"""Shared builders and helpers for test call sites."""

import json
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import pytest

from taskli.models.attributes import Operator, Priority
from taskli.models.config import SortBy
from taskli.models.query import Criterion, Sort
from taskli.models.tasks import TaskliItem, TaskliList
from taskli.storage.lists import save_list

_RESOURCES = Path(__file__).parent / "resources"


def resource_text(name: str) -> str:
    """Return the raw text of a JSON fixture from ``tests/resources``.

    Parameters
    ----------
    name : str
        The fixture file name.

    Returns
    -------
    str
        The file contents.
    """

    return (_RESOURCES / name).read_text()


def resource_dict(name: str) -> dict[str, Any]:
    """Return a JSON fixture from ``tests/resources`` parsed to a dict.

    Parameters
    ----------
    name : str
        The fixture file name.

    Returns
    -------
    dict[str, Any]
        The parsed JSON object.
    """

    data: dict[str, Any] = json.loads(resource_text(name))

    return data


def freeze_today(monkeypatch: pytest.MonkeyPatch, value: date) -> None:
    """Freeze the clock at midnight on ``value``."""

    frozen = datetime.combine(value, time())
    monkeypatch.setattr("taskli.clock.now", lambda: frozen)


def tag_criterion(name: str) -> Criterion:
    """Build a ``CONTAINS`` criterion matching ``name`` against tags.

    Parameters
    ----------
    name : str
        The tag to look for.

    Returns
    -------
    Criterion
        A criterion testing membership in an item's ``tags``.
    """

    return Criterion("tags", Operator.CONTAINS, name)


def priority_criterion(p: Priority) -> Criterion:
    """Build an ``EQ`` criterion matching ``p`` against an item's priority.

    Parameters
    ----------
    p : Priority
        The priority to match.

    Returns
    -------
    Criterion
        A criterion testing an item's ``priority`` for equality.
    """

    return Criterion("priority", Operator.EQ, p)


def sort(name: SortBy) -> Sort:
    """Build the ``Sort`` for a config ``default_sort`` mode.

    Delegates to ``Sort.from_default_sort`` so the direction rule has a
    single definition.

    Parameters
    ----------
    name : SortBy
        The sort attribute key.

    Returns
    -------
    Sort
        The sort ``Sort.from_default_sort`` produces for ``name``.
    """

    return Sort.from_default_sort(name)


def add_item(
    task_list: TaskliList,
    text: str,
    *,
    item_id: str | None = None,
    created_at: datetime | None = None,
    modified_at: datetime | None = None,
    **attrs: object,
) -> TaskliItem:
    """Add an item to ``task_list`` from keyword attributes.

    Wraps ``TaskliList.add_item`` so tests can pass ``priority=`` /
    ``tags=`` as keywords instead of assembling the ``attrs`` mapping
    at every call site.

    Parameters
    ----------
    task_list : TaskliList
        The list to append to.
    text : str
        The item text.
    item_id : str | None
        An explicit top-level id, or ``None`` for one more than the
        highest top-level id in the list.
    created_at : datetime | None
        An explicit creation timestamp, or ``None`` for "now".
    modified_at : datetime | None
        An explicit modification timestamp, or ``None`` for "now".
    **attrs : object
        Settable item attributes, forwarded as the ``attrs`` mapping.

    Returns
    -------
    TaskliItem
        The newly added item.
    """

    if item_id is None:
        highest = max((int(item.id) for item in task_list.items), default=0)
        item_id = str(highest + 1)

    return task_list.add_item(
        text,
        attrs or None,
        item_id=item_id,
        created_at=created_at,
        modified_at=modified_at,
    )


def edit_item(
    task_list: TaskliList, item_id: str | int, **attrs: object
) -> TaskliItem:
    """Edit an item on ``task_list`` from keyword attributes.

    Wraps ``TaskliList.edit_item`` so tests can pass ``text=`` /
    ``priority=`` / ``tags=`` as keywords instead of the ``attrs``
    mapping; an empty call forwards ``{}``.

    Parameters
    ----------
    task_list : TaskliList
        The list owning the item.
    item_id : str | int
        The id of the item to edit.
    **attrs : object
        Field values to apply, forwarded as the ``attrs`` mapping.

    Returns
    -------
    TaskliItem
        The edited item.
    """

    return task_list.edit_item(item_id, attrs)


def add_subtask(
    task_list: TaskliList, parent_path: str, text: str, **attrs: object
) -> TaskliItem:
    """Add a child item under ``parent_path`` on ``task_list``.

    Parameters
    ----------
    task_list : TaskliList
        The list owning the parent item.
    parent_path : str
        The dotted path of the parent item.
    text : str
        The subtask text.
    **attrs : object
        Settable item attributes, forwarded as the ``attrs`` mapping.

    Returns
    -------
    TaskliItem
        The newly added child item.
    """

    return task_list.add_item(text, attrs or None, parent_path=parent_path)


def save_items(storage_dir: Path, name: str, *item_ids: str) -> TaskliList:
    """Save a list holding one item for each top-level id."""

    task_list = TaskliList(name=name)
    for item_id in item_ids:
        add_item(task_list, f"task {item_id}", item_id=item_id)
    save_list(storage_dir, task_list)

    return task_list
