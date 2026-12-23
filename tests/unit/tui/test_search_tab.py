from datetime import datetime

import pytest
from textual.widgets import TabbedContent, Tabs

from taskli.models.attributes import Status
from taskli.models.lists import TaskliList
from taskli.storage.config import config_file_path
from taskli.storage.lists import load_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ItemForm
from taskli.tui.search import SearchTab
from utils import (
    add_item,
    add_subtask,
    record_toasts,
    resolve,
    run_pilot,
    settle,
    wait_for,
)


def seed_lists(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "alpha")
    add_item(work, "parent")
    add_subtask(work, "2", "milk shake")
    add_item(work, "offsite", item_id="3", description="order milk")
    save_list(storage_dir, work)

    home = TaskliList(name="home")
    add_item(home, "milk", item_id="4")
    add_item(home, "old milk", item_id="5").mark_done()
    save_list(storage_dir, home)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


def texts(app: TaskliApp) -> list[str]:
    """Return the text of each result, top to bottom."""

    tree = app.search_tab.results
    nodes = [tree.get_node_at_line(i) for i in range(tree.last_line + 1)]

    return [
        node.data.item.text
        for node in nodes
        if node is not None and node.data is not None and node.data.item
    ]


def cursor_text(app: TaskliApp) -> str:
    row = app.search_tab.results.cursor_row()
    assert row is not None and row.item is not None

    return row.item.text


def active_tab(app: TaskliApp) -> str:
    return app.screen_stack[0].query_one(TabbedContent).active


async def open_search(pilot) -> None:
    await settle(pilot)
    await pilot.press("ctrl+f")
    await settle(pilot)


async def search_for(pilot, text: str) -> None:
    await open_search(pilot)
    await pilot.press(*text)
    await pilot.pause(SearchTab.SEARCH_DELAY * 3)
    await settle(pilot)


class TestOpening:
    def test_lists_open_tasks_with_the_field_focused(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_search(pilot)

            assert active_tab(app) == "search"
            assert app.search_tab.query_field.has_focus
            assert sorted(texts(app)) == [
                "alpha",
                "milk",
                "milk shake",
                "offsite",
                "parent",
            ]

        run_pilot(app, scenario)

    def test_reopening_keeps_the_last_text_selected(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")
            await pilot.press("escape")
            await settle(pilot)

            await open_search(pilot)

            assert app.search_tab.query_field.selected_text == "milk"
            assert len(texts(app)) == 4

        run_pilot(app, scenario)

    def test_ctrl_f_in_the_field_selects_the_text(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")

            await pilot.press("ctrl+f")
            await settle(pilot)

            field = app.search_tab.query_field
            assert field.value == "milk"
            assert field.selected_text == "milk"

        run_pilot(app, scenario)

    def test_does_nothing_in_a_popup(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            await pilot.press("ctrl+f")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert active_tab(app) == "tasks"

        run_pilot(app, scenario)

    def test_unzooms_first(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("z")
            await settle(pilot)

            await open_search(pilot)

            assert app.screen.maximized is None
            assert app.search_tab.query_field.has_focus

        run_pilot(app, scenario)

    def test_a_click_on_the_icon_focuses_the_field(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.click("#--content-tab-search")
            await settle(pilot)

            assert active_tab(app) == "search"
            assert app.search_tab.query_field.has_focus

        run_pilot(app, scenario)

    def test_the_tab_bar_arrows_reach_it(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("up", "left")
            await settle(pilot)

            assert active_tab(app) == "search"
            assert isinstance(app.focused, Tabs)

            await pilot.press("down")
            await settle(pilot)

            assert app.search_tab.query_field.has_focus

        run_pilot(app, scenario)

    def test_jump_mode_reaches_the_field(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("ctrl+o", "g")
            await settle(pilot)

            assert active_tab(app) == "search"
            assert app.search_tab.query_field.has_focus

        run_pilot(app, scenario)


class TestResults:
    def test_show_matches_from_every_list_best_first(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")

            assert texts(app) == ["milk", "old milk", "milk shake", "offsite"]
            assert cursor_text(app) == "milk"

        run_pilot(app, scenario)

    def test_h_hides_and_shows_done_tasks(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")
            await pilot.press("down", "H")
            await settle(pilot)

            assert texts(app) == ["milk", "milk shake", "offsite"]

            await pilot.press("H")
            await settle(pilot)

            assert "old milk" in texts(app)

        run_pilot(app, scenario)

    def test_new_text_moves_the_cursor_to_the_top(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "mil")
            await pilot.press("down", "down")
            await settle(pilot)
            app.search_tab.query_field.focus()
            await settle(pilot)

            await pilot.press("m", "i", "l", "k")
            await pilot.pause(SearchTab.SEARCH_DELAY * 3)
            await settle(pilot)

            assert cursor_text(app) == "milk"

        run_pilot(app, scenario)

    def test_a_reload_keeps_the_cursor(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")
            await pilot.press("down", "down", "down")
            await settle(pilot)

            app.reload_visible()
            await settle(pilot)

            assert cursor_text(app) == "milk shake"

        run_pilot(app, scenario)

    def test_a_failed_search_toasts(self, taskli_env, monkeypatch):
        seed_lists(taskli_env)
        app = make_app()
        # so that only the search itself reads the broken file.
        monkeypatch.setattr(app, "POLL_SECONDS", 1000)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await open_search(pilot)
            config_file_path(taskli_env).write_text("not json")

            await pilot.press("m")
            await pilot.pause(SearchTab.SEARCH_DELAY * 3)
            await settle(pilot)

            assert app.is_running
            assert [severity for _, severity in toasts] == ["error"]

        run_pilot(app, scenario)


class TestFieldKeys:
    def test_enter_jumps_to_the_top_result(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_search(pilot)

            # no pause, so that enter has to run the search itself.
            await pilot.press(*"milk", "enter")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            row = tree.cursor_row()
            assert active_tab(app) == "tasks"
            assert app.tasks_tab.spec.list_name == "home"
            assert row is not None and row.item is not None
            assert row.item.text == "milk"
            assert tree.has_focus

        run_pilot(app, scenario)

    def test_enter_on_an_empty_field_moves_into_the_results(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_search(pilot)

            await pilot.press("enter")
            await settle(pilot)

            assert active_tab(app) == "search"
            assert app.search_tab.results.has_focus

        run_pilot(app, scenario)

    def test_up_and_down_move_between_bar_field_and_results(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")

            await pilot.press("down")
            await settle(pilot)
            assert app.search_tab.results.has_focus

            await pilot.press("up")
            await settle(pilot)
            assert app.search_tab.query_field.has_focus

            await pilot.press("up")
            await settle(pilot)
            assert isinstance(app.focused, Tabs)

        run_pilot(app, scenario)

    def test_app_and_pane_keys_are_typed_or_move_the_caret(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "qhzbdg")

            await pilot.press("left", "x")
            await settle(pilot)

            assert app.is_running
            assert app.screen is app.screen_stack[0]
            assert app.search_tab.query_field.has_focus
            assert app.search_tab.query_field.value == "qhzbdxg"

        run_pilot(app, scenario)

    def test_tab_moves_to_the_results(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_search(pilot)

            await pilot.press("tab")
            await settle(pilot)

            assert app.search_tab.results.has_focus

        run_pilot(app, scenario)


class TestLeaving:
    @pytest.mark.parametrize(
        "keys",
        [
            ("escape",),
            ("shift+tab",),
            ("down", "escape"),
            ("up", "escape"),
        ],
        ids=["field-escape", "shift-tab", "results-escape", "bar-escape"],
    )
    def test_goes_back_to_the_tab_it_came_from(self, taskli_env, keys):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab("agenda")
            await settle(pilot)
            await open_search(pilot)

            await pilot.press(*keys)
            await settle(pilot)

            assert app.is_running
            assert active_tab(app) == "agenda"

        run_pilot(app, scenario)

    def test_escape_clears_marks_first(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_search(pilot)
            await pilot.press("down", "space")
            await settle(pilot)
            assert app.search_tab.results.marks

            await pilot.press("escape")
            await settle(pilot)

            assert not app.search_tab.results.marks
            assert active_tab(app) == "search"

            await pilot.press("escape")
            await settle(pilot)

            assert active_tab(app) == "tasks"

        run_pilot(app, scenario)

    def test_the_palette_leaves_a_zoomed_pane(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_search(pilot)
            await pilot.press("down", "z")
            await settle(pilot)
            assert app.screen.maximized is not None

            await pilot.press("ctrl+p")
            await settle(pilot)
            await pilot.press(*"leave")
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

            assert app.screen.maximized is None
            assert active_tab(app) == "tasks"

        run_pilot(app, scenario)


class TestResultKeys:
    @pytest.mark.parametrize("key", ["enter", "g"])
    def test_jumps_to_the_task(self, taskli_env, key):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "shake")

            await pilot.press("down", key)
            await settle(pilot)

            row = app.tasks_tab.task_tree.cursor_row()
            assert active_tab(app) == "tasks"
            assert row is not None and row.item is not None
            assert row.item.id == "2.1"

        run_pilot(app, scenario)

    def test_enter_on_a_subtask_in_details_jumps_to_it(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "parent")

            await pilot.press("down", "right", "enter")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            row = tree.cursor_row()
            assert active_tab(app) == "tasks"
            assert row is not None and row.item is not None
            assert row.item.id == "2.1"
            assert tree.has_focus

        run_pilot(app, scenario)

    def test_jumping_from_a_zoomed_pane_unzooms(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "shake")
            await pilot.press("down", "z")
            await settle(pilot)
            assert app.screen.maximized is not None

            await pilot.press("enter")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            row = tree.cursor_row()
            assert app.screen.maximized is None
            assert active_tab(app) == "tasks"
            assert row is not None and row.item is not None
            assert row.item.id == "2.1"
            assert tree.has_focus

        run_pilot(app, scenario)

    def test_d_is_saved_to_the_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await search_for(pilot, "milk")

            await pilot.press("down", "d")
            await wait_for(
                pilot,
                lambda: load_list(taskli_env, "home").items[0].status
                is Status.DONE,
            )

        run_pilot(app, scenario)

    def test_warns_when_the_list_hides_the_task(self, taskli_env, monkeypatch):
        work = TaskliList(name="work")
        add_item(work, "later", start_date=datetime(2100, 1, 1))
        save_list(taskli_env, work)
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await search_for(pilot, "later")

            await pilot.press("enter")
            await settle(pilot)

            assert [severity for _, severity in toasts] == ["warning"]
            assert "isn't shown" in toasts[0][0]

        run_pilot(app, scenario)
