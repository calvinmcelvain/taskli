"""Shared builders and helpers for test call sites."""

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable, Sequence
from contextlib import contextmanager
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

import pytest

from taskli.commands.trash import trash_entries
from taskli.env import DAILY_COUNTS_FILE_NAME
from taskli.hierarchy import ancestor_chain
from taskli.models.attributes import Color, Operator, Priority
from taskli.models.config import SortBy
from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from taskli.models.query import Criterion, Sort
from taskli.storage.lists import (
    list_exists,
    list_file_path,
    load_list,
    save_list,
)
from taskli.tui.state import ViewSpec
from taskli.tui.style import Cell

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

    result = Sort.from_default_sort(name)
    assert result is not None

    return result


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


def add_subtask(
    task_list: TaskliList, parent_id: str, text: str, **attrs: object
) -> TaskliItem:
    """Add a child item under the item ``parent_id`` on ``task_list``."""

    parent = task_list.get_item(parent_id)

    return task_list.add_item(text, attrs or None, parent=parent)


def create_list(
    storage_dir: Path, name: str, color: Color | None = None
) -> TaskliList:
    """Save an empty list and any missing ancestors, without a config."""

    for ancestor in ancestor_chain(name):
        if not list_exists(storage_dir, ancestor):
            save_list(storage_dir, TaskliList(name=ancestor))
    task_list = TaskliList(name=name, color=color)
    save_list(storage_dir, task_list)

    return task_list


def save_items(storage_dir: Path, name: str, *item_ids: str) -> TaskliList:
    """Save a list holding one item for each top-level id."""

    task_list = TaskliList(name=name)
    for item_id in item_ids:
        add_item(task_list, f"task {item_id}", item_id=item_id)
    save_list(storage_dir, task_list)

    return task_list


def trashed_texts():
    return [entry.item.text for entry in trash_entries()]


def file_contents(storage_dir):
    paths = [*storage_dir.glob("*.json"), *storage_dir.glob("*.next-id")]

    # the daily counts are left out: undo doesn't restore them.
    return {
        path.name: path.read_bytes()
        for path in paths
        if path.name != DAILY_COUNTS_FILE_NAME
    }


def copy_file(storage_dir, name, new_name):
    contents = list_file_path(storage_dir, name).read_bytes()
    list_file_path(storage_dir, new_name).write_bytes(contents)


def link_list(storage_dir, name, target_name):
    target = list_file_path(storage_dir, target_name)
    list_file_path(storage_dir, name).symlink_to(target)


def save_shared_id(storage_dir):
    work = TaskliList(name="work")
    add_item(work, "a", item_id="1")
    add_item(work, "b", item_id="1")
    add_item(work, "c", item_id="2")
    save_list(storage_dir, work)


def block_reads(monkeypatch, file_name):
    read_text = Path.read_text

    def fail_on_file(path, *args, **kwargs):
        if path.name == file_name:
            raise PermissionError("read refused")
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fail_on_file)


def ids_and_texts(storage_dir, name):
    return [(i.id, i.text) for i in load_list(storage_dir, name).items]


def item_texts(storage_dir, name):
    return [i.text for i in load_list(storage_dir, name).items]


@contextmanager
def failing_writes(monkeypatch, file_name):
    replace = os.replace

    def fail_on_file(source, target):
        if target.name == file_name:
            raise OSError("disk full")
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr("taskli.storage.files.os.replace", fail_on_file)
        yield


def seed_priority_lists() -> None:
    from taskli.cli import main

    main(["work", "-a", "alpha", "-p", "high", "--tag", "planned"])
    main(["work", "-a", "beta", "-p", "low"])
    main(["home", "-a", "gamma", "-p", "high"])


def seed_due_items() -> None:
    from taskli.cli import main

    main(["-a", "t1", "--due", "today"])
    main(["-a", "t2", "--due", "tomorrow"])
    main(["-a", "t3"])


def complete_line(line: str, tmp_path: Path) -> list[str]:
    """Return what tab completion offers at the end of a command line."""

    # argcomplete ends in os._exit, so it runs in its own process.
    out_file = tmp_path / "completions.txt"
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            "from taskli.cli import main; main()",
        ],
        capture_output=True,
        env={
            **os.environ,
            "_ARGCOMPLETE": "1",
            "_ARGCOMPLETE_IFS": "\n",
            "_ARGCOMPLETE_STDOUT_FILENAME": str(out_file),
            "COMP_LINE": line,
            "COMP_POINT": str(len(line)),
        },
    )

    assert result.returncode == 0, result.stderr.decode()

    return out_file.read_text(encoding="utf-8").split("\n")


async def settle(pilot: Any) -> None:
    """Wait until the app has handled its messages and finished its workers."""

    await pilot.pause()
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


async def wait_for(
    pilot: Any, condition: Callable[[], bool], timeout: float = 3.0
) -> None:
    """Wait until ``condition`` holds, failing once ``timeout`` passes."""

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        assert loop.time() < deadline, "timed out waiting for the condition"
        await pilot.pause(0.05)


def cell_texts(cells: Sequence[Cell]) -> list[str]:
    """Return the plain text of an outline row's cells."""

    return [cell.content.plain for cell in cells]


def resolve(name: str) -> ViewSpec:
    """Resolve a saved view name to the list of that name."""

    return ViewSpec("list", list_name=name)


def record_toasts(monkeypatch: Any, app: Any) -> list[tuple[str, str]]:
    """Capture the app's toasts as (message, severity) pairs."""

    toasts: list[tuple[str, str]] = []

    def notify(message: str, **kwargs: Any) -> None:
        toasts.append((message, kwargs.get("severity", "information")))

    monkeypatch.setattr(app, "notify", notify)

    return toasts


def run_pilot(
    app: Any,
    scenario: Callable[[Any], Awaitable[None]],
    size: tuple[int, int] = (140, 40),
) -> None:
    """Run ``scenario(pilot)`` against a Textual app, sync."""

    async def main() -> None:
        async with app.run_test(size=size) as pilot:
            await scenario(pilot)

    asyncio.run(main())
