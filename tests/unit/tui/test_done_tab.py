from datetime import date, datetime

import pytest
from textual.widgets import TabbedContent

from taskli.commands.status import batch_actions
from taskli.models.attributes import Status
from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from taskli.models.stats import Stats
from taskli.storage.lists import load_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.done import stats_summary
from taskli.tui.forms import ItemForm
from utils import (
    add_item,
    add_subtask,
    create_list,
    file_contents,
    freeze_today,
    resolve,
    run_pilot,
    settle,
)

TODAY = date(2030, 6, 15)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


def finish(item: TaskliItem, day: int) -> None:
    item.status = Status.DONE
    item.completed_at = datetime(2030, 6, day, 12)


@pytest.fixture
def done_env(taskli_env, monkeypatch):
    freeze_today(monkeypatch, TODAY)
    work = TaskliList(name="work")
    finish(add_item(work, "older"), 12)
    finish(add_item(work, "newer"), 14)
    add_item(work, "open")
    save_list(taskli_env, work)

    return taskli_env


def rows(app: TaskliApp) -> list[tuple[str, str, bool]]:
    found = []
    for header in app.done_tab.done_tree.root.children:
        for node in header.children:
            row = node.data
            assert row is not None
            assert row.item is not None
            found.append((str(header.label), row.item.text, row.trashed))

    return found


def current_row(app: TaskliApp) -> tuple[str, bool]:
    row = app.done_tab.done_tree.cursor_row()
    assert row is not None
    assert row.item is not None

    return row.item.text, row.trashed


def summary(app: TaskliApp) -> str:
    return str(app.done_tab.summary.content)


async def open_done(app: TaskliApp, pilot) -> None:
    await settle(pilot)
    app.action_show_tab("done")
    await settle(pilot)


class TestStatsSummary:
    def test_puts_each_value_in_its_place(self):
        stats = Stats(
            total=9,
            per_list=[("work.meetings", 7), ("home", 2)],
            per_tag=[("ops", 6), ("deep", 4)],
            current_streak=1,
            longest_streak=5,
            velocity=4.5,
            late=2,
            overdue=3,
            trend=[(date(2030, 6, 1), 7, 14), (date(2030, 6, 2), 1, 8)],
        )

        content = stats_summary(stats, "/")

        assert str(content).splitlines() == [
            "completed 9 · 4.5/week · 2 late · 3 overdue now",
            "streak    1 current · 5 longest",
            "lists     work/meetings 7 · home 2",
            "tags      #ops 6 · #deep 4",
            "trend since 2030-06-01",
            "overdue   █▂ 1",
            "open      █▅ 8",
        ]


class TestLog:
    def test_groups_done_tasks_by_day_newest_first(self, done_env):
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)

            assert app.done_tab.done_tree.has_focus
            assert rows(app) == [
                ("2030-06-14 Fri", "newer", False),
                ("2030-06-12 Wed", "older", False),
            ]
            assert "completed " in summary(app)
            assert "work 2" in summary(app)

        run_pilot(app, scenario)

    def test_an_empty_window_says_so(self, taskli_env):
        create_list(taskli_env, "work")
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)

            assert rows(app) == []
            assert "nothing completed in this window" in summary(app)

        run_pilot(app, scenario)

    def test_enter_on_a_day_header_collapses_it(self, done_env):
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)
            tree = app.done_tab.done_tree
            header = tree.root.children[0]
            tree.move_cursor(header)
            await settle(pilot)

            await pilot.press("enter")
            await settle(pilot)

            assert not header.is_expanded

        run_pilot(app, scenario)

    def test_a_trashed_row_is_marked_and_keeps_the_cursor(
        self, taskli_env, monkeypatch
    ):
        freeze_today(monkeypatch, TODAY)
        work = TaskliList(name="work")
        finish(add_item(work, "gone"), 14)
        save_list(taskli_env, work)
        batch_actions("work", remove=["1"])
        work = load_list(taskli_env, "work")
        finish(add_item(work, "kept", item_id="1"), 14)
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)
            tree = app.done_tab.done_tree
            trashed = tree.root.children[0].children[1]
            tree.move_cursor(trashed)
            await settle(pilot)

            app.done_tab.reload()
            await settle(pilot)

            assert current_row(app) == ("gone", True)
            assert "(trashed)" in str(tree.root.children[0].children[1].label)

        run_pilot(app, scenario)


class TestReadOnly:
    def test_no_key_changes_a_task(self, done_env):
        batch_actions("work", done=["3"])
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)
            before = file_contents(done_env)

            await pilot.press("space", "d", "i", "u", "r", "e", "m", "a")
            await pilot.press("enter", "ctrl+z")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert not isinstance(app.screen, ItemForm)
            assert app.done_tab.done_tree.marks == set()
            assert file_contents(done_env) == before

        run_pilot(app, scenario)

    def test_the_details_change_nothing(self, done_env):
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)
            before = file_contents(done_env)
            app.done_tab.details.focus()
            await settle(pilot)

            await pilot.press("enter", "d", "r", "ctrl+z")
            await settle(pilot)

            assert app.query_one(TabbedContent).active == "done"
            assert app.screen is app.screen_stack[0]
            assert file_contents(done_env) == before

        run_pilot(app, scenario)


class TestOpenInTasks:
    def test_g_opens_the_task_in_its_list(self, done_env):
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)

            await pilot.press("g")
            await settle(pilot)

            assert app.query_one(TabbedContent).active == "tasks"
            assert app.tasks_tab.task_tree.cursor_row().item.text == "newer"

        run_pilot(app, scenario)

    def test_enter_on_a_subtask_in_the_details_jumps_to_it(
        self, taskli_env, monkeypatch
    ):
        freeze_today(monkeypatch, TODAY)
        work = TaskliList(name="work")
        parent = add_item(work, "parent")
        add_subtask(work, "1", "kid")
        finish(parent, 14)
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)
            app.done_tab.details.focus()
            await settle(pilot)

            await pilot.press("enter")
            await settle(pilot)

            assert app.query_one(TabbedContent).active == "tasks"
            assert app.tasks_tab.task_tree.cursor_row().item.id == "1.1"

        run_pilot(app, scenario)

    def test_a_trashed_row_does_not_jump(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, TODAY)
        work = TaskliList(name="work")
        gone = add_item(work, "gone")
        add_subtask(work, "1", "kid")
        finish(gone, 14)
        save_list(taskli_env, work)
        batch_actions("work", remove=["1"])
        app = make_app()

        async def scenario(pilot):
            await open_done(app, pilot)

            await pilot.press("g")
            await settle(pilot)
            app.done_tab.details.focus()
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

            assert app.query_one(TabbedContent).active == "done"

        run_pilot(app, scenario)
