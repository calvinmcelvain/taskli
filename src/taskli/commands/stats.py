"""The done log and completion statistics."""

from typing import NamedTuple

from .. import clock
from ..env import resolve_storage_dir
from ..models.dates import log_start
from ..models.lists import TaskliList
from ..models.stats import Row, Stats, build_stats, done_between
from ..models.tree import walk_items
from ..storage.daily_counts import load_daily_counts
from ..workspace import LoadErrors, Workspace
from ._shared import open_overdue


class DoneReport(NamedTuple):
    """The done log and stats from one read, and the sublist delimiter."""

    rows: list[Row]
    stats: Stats
    # rides along so the Done tab loads once.
    delimiter: str


def done_log(window: str | None) -> list[Row]:
    """Return the items completed within a window, newest first."""

    ws, lists, _ = _load()

    return _log(ws, _rows(ws, lists), window)


def stats(window: str | None) -> Stats:
    """Summarize completions within a window, across lists and the trash."""

    ws, lists, load_errors = _load()

    return _stats(ws, lists, load_errors, _rows(ws, lists), window)


def done_report(window: str | None) -> DoneReport:
    """Return both the done log and the stats, reading the files once."""

    ws, lists, load_errors = _load()
    rows = _rows(ws, lists)

    return DoneReport(
        _log(ws, rows, window),
        _stats(ws, lists, load_errors, rows, window),
        ws.config.sublist_delimiter,
    )


def _load() -> tuple[Workspace, list[TaskliList], LoadErrors]:
    """Open a read-only workspace and load every list."""

    ws = Workspace.for_reading(resolve_storage_dir())
    lists, load_errors = ws.all_lists()

    return ws, lists, load_errors


def _log(ws: Workspace, rows: list[Row], window: str | None) -> list[Row]:
    """Return the rows completed within a window, newest first."""

    start = log_start(window or ws.config.log_window)

    return done_between(rows, start, clock.today())


def _stats(
    ws: Workspace,
    lists: list[TaskliList],
    load_errors: LoadErrors,
    rows: list[Row],
    window: str | None,
) -> Stats:
    """Summarize the rows, with today's counts taken from the lists."""

    today = clock.today()
    overdue, open_count = open_overdue(lists, today)
    history = load_daily_counts(ws.storage_dir)
    # never saved; counts that skip a list would be wrong.
    if not load_errors:
        history.record(today, overdue, open_count)

    return build_stats(
        rows,
        history,
        start=log_start(window or ws.config.log_window),
        today=today,
        overdue=overdue,
    )


def _rows(ws: Workspace, lists: list[TaskliList]) -> list[Row]:
    """Return every item in the lists, then every item in the trash."""

    listed = [
        (task_list.name, item, False)
        for task_list in lists
        for item in walk_items(task_list.items)
    ]
    trashed = [
        (entry.list_name, item, True)
        for entry in ws.trash.entries
        for item in walk_items([entry.item])
    ]

    return listed + trashed
