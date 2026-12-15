"""The agenda and reminders."""

from datetime import datetime

from .. import clock
from ..env import resolve_storage_dir
from ..models import registry
from ..models.attributes import Operator
from ..models.items import TaskliItem
from ..models.query import (
    Criterion,
    Filter,
    agenda_criteria,
    agenda_end,
    due_to_criteria,
    planned_criteria,
)
from ..models.tree import walk_items
from ..workspace import Workspace


def check_reminders() -> tuple[int, int]:
    """Count overdue and due-today items across every list on disk.

    An item that starts after today isn't counted, nor is its subtree.

    Returns
    -------
    tuple[int, int]
        (overdue, due_today) item counts, including nested subtasks.
        A list that fails to load is skipped rather than raising.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    overdue_filter = Filter(due_to_criteria("overdue"))
    today_filter = Filter(
        due_to_criteria("today") + (Criterion("done", Operator.EQ, False),)
    )

    lists, _ = ws.all_lists()
    overdue = due_today = 0
    for task_list in lists:
        for item in walk_items(task_list.started_items(clock.today())):
            if overdue_filter.matches(item):
                overdue += 1
            elif today_filter.matches(item):
                due_today += 1

    return overdue, due_today


def agenda(
    window: str | None,
) -> tuple[list[tuple[str, TaskliItem]], list[tuple[str, TaskliItem]]]:
    """Return the items due and starting within a window, across every list.

    Parameters
    ----------
    window : str | None
        An explicit window token (``today``/``week``/``overdue``/``N``),
        or None to fall back to ``config.agenda_window``.

    Returns
    -------
    tuple[list[tuple[str, TaskliItem]], list[tuple[str, TaskliItem]]]
        (due, planned), each a list of (list name, item) rows including
        nested subtasks. ``due`` holds the started items due within the
        window, sorted by due date. ``planned`` holds the other items
        starting from today through the window's last day, sorted by
        start date, and is empty for ``overdue``. A list that fails to
        load is skipped rather than raising.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    token = window or ws.config.agenda_window
    due_filter = Filter(
        agenda_criteria(
            token, include_overdue=ws.config.agenda_include_overdue
        )
    )

    lists, _ = ws.all_lists()
    due = [
        (task_list.name, item)
        for task_list in lists
        for item in walk_items(task_list.started_items(clock.today()))
        if due_filter.matches(item)
    ]
    sort_key = registry.ATTRIBUTES["due_date"].sort_key
    assert sort_key is not None
    due.sort(key=lambda pair: sort_key(pair[1]))

    last_day = agenda_end(token)
    if last_day is None:
        return due, []

    planned_filter = Filter(planned_criteria())
    # keyed by id, since each `started_items` call returns fresh copies.
    due_keys = {(name, item.id) for name, item in due}
    planned = [
        (task_list.name, item)
        for task_list in lists
        for item in walk_items(task_list.started_items(last_day))
        if planned_filter.matches(item)
        and (task_list.name, item.id) not in due_keys
    ]
    planned.sort(key=lambda pair: pair[1].start_date or datetime.max)

    return due, planned
