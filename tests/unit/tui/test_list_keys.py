import pytest
from textual.widgets import Input, OptionList, Static

from taskli.commands.history import undo
from taskli.commands.result import CommandResult
from taskli.commands.saved_views import save_view
from taskli.exceptions import TaskliError
from taskli.models.attributes import Color
from taskli.models.config import Config
from taskli.storage.config import save_config
from taskli.storage.lists import list_exists, load_list
from taskli.tui import actions
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ColorPicker, ConfirmDialog, NameForm
from taskli.tui.sidebar import Target
from utils import (
    create_list,
    record_toasts,
    resolve,
    run_pilot,
    save_items,
    settle,
    wait_for,
)


def make_app(initial: str | None = "work") -> TaskliApp:
    return TaskliApp(initial, resolve)


def seed_lists(storage_dir) -> None:
    save_items(storage_dir, "work", "1")
    create_list(storage_dir, "work.meetings")
    create_list(storage_dir, "home")


async def focus_list(app: TaskliApp, pilot, name: str) -> None:
    sidebar = app.tasks_tab.sidebar
    sidebar.focus()
    sidebar.select_target(Target("list", name))
    # the highlighted list opens after a short rest.
    await wait_for(pilot, lambda: app.tasks_tab.spec.list_name == name)
    await settle(pilot)


async def open_form(app: TaskliApp, pilot, key: str, screen_type) -> None:
    await pilot.press(key)
    await settle(pilot)

    assert isinstance(app.screen, screen_type)


async def submit_name(app: TaskliApp, pilot, name: str) -> None:
    app.screen.query_one("#name", Input).value = name
    await pilot.press("enter")
    await settle(pilot)


def form_error(app: TaskliApp) -> str:
    return str(app.screen.query_one("#error", Static).content)


class TestNewList:
    def test_n_creates_a_list_and_opens_it(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "n", NameForm)
            await submit_name(app, pilot, "garden")

            assert list_exists(taskli_env, "garden")
            assert app.screen is app.screen_stack[0]
            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "garden"
            )
            assert app.tasks_tab.task_tree.border_title == "garden"

        run_pilot(app, scenario)

    def test_a_dotted_name_creates_a_sublist(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "n", NameForm)
            await submit_name(app, pilot, "home.chores")

            assert list_exists(taskli_env, "home.chores")
            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "home.chores"
            )

        run_pilot(app, scenario)

    def test_the_configured_delimiter_makes_a_sublist(self, taskli_env):
        seed_lists(taskli_env)
        save_config(taskli_env, Config(sublist_delimiter="/"))
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "n", NameForm)
            await submit_name(app, pilot, "home/chores")

            assert list_exists(taskli_env, "home.chores")

        run_pilot(app, scenario)

    def test_an_existing_name_keeps_the_form_open(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work")
            await open_form(app, pilot, "n", NameForm)
            await submit_name(app, pilot, "home")

            assert isinstance(app.screen, NameForm)
            assert "already exists" in form_error(app)

        run_pilot(app, scenario)

    def test_an_empty_name_keeps_the_form_open(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work")
            await open_form(app, pilot, "n", NameForm)
            await submit_name(app, pilot, "")

            assert isinstance(app.screen, NameForm)
            assert form_error(app) == "a name is required."

        run_pilot(app, scenario)

    def test_escape_creates_nothing(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work")
            await open_form(app, pilot, "n", NameForm)
            app.screen.query_one("#name", Input).value = "garden"
            await pilot.press("escape")
            await pilot.pause()

            assert app.screen is app.screen_stack[0]
            assert not list_exists(taskli_env, "garden")

        run_pilot(app, scenario)

    def test_undo_removes_the_new_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work")
            await open_form(app, pilot, "n", NameForm)
            await submit_name(app, pilot, "garden")

            undo()

            assert not list_exists(taskli_env, "garden")

        run_pilot(app, scenario)

    def test_n_works_on_a_view_row(self, taskli_env):
        seed_lists(taskli_env)
        save_view("focus", "-p high")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            app.tasks_tab.sidebar.select_target(Target("view", "focus"))
            await pilot.pause()

            await open_form(app, pilot, "n", NameForm)

        run_pilot(app, scenario)


class TestRenameList:
    def test_capital_r_renames_the_selected_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "R", NameForm)

            assert app.screen.query_one("#name", Input).value == "home"

            await submit_name(app, pilot, "house")

            assert list_exists(taskli_env, "house")
            assert not list_exists(taskli_env, "home")
            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "house"
            )
            assert app.tasks_tab.task_tree.border_title == "house"

        run_pilot(app, scenario)

    def test_renaming_the_open_list_takes_its_sublists_along(
        self, taskli_env, monkeypatch
    ):
        seed_lists(taskli_env)
        app = make_app("work")
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work")
            await open_form(app, pilot, "R", NameForm)
            await submit_name(app, pilot, "team")

            assert list_exists(taskli_env, "team")
            assert list_exists(taskli_env, "team.meetings")
            assert not list_exists(taskli_env, "work")
            assert app.tasks_tab.task_tree.border_title == "team"
            assert [s for _, s in toasts if s == "error"] == []

        run_pilot(app, scenario)

    def test_the_configured_delimiter_fills_the_form(self, taskli_env):
        seed_lists(taskli_env)
        save_config(taskli_env, Config(sublist_delimiter="/"))
        app = make_app("work.meetings")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work.meetings")
            await open_form(app, pilot, "R", NameForm)

            assert app.screen.query_one("#name", Input).value == (
                "work/meetings"
            )

            await submit_name(app, pilot, "work/talks")

            assert list_exists(taskli_env, "work.talks")

        run_pilot(app, scenario)

    def test_a_taken_name_keeps_the_form_open(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "R", NameForm)
            await submit_name(app, pilot, "work")

            assert isinstance(app.screen, NameForm)
            assert "already exists" in form_error(app)
            assert list_exists(taskli_env, "home")

        run_pilot(app, scenario)

    def test_undo_restores_the_name(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "R", NameForm)
            await submit_name(app, pilot, "house")

            undo()

            assert list_exists(taskli_env, "home")
            assert not list_exists(taskli_env, "house")

        run_pilot(app, scenario)


class TestDeleteList:
    def test_capital_d_deletes_after_a_yes(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "D", ConfirmDialog)

            message = str(app.screen.query_one("#message", Static).content)
            assert message == "delete list 'home' and all its items?"

            await pilot.press("y")
            await settle(pilot)

            assert not list_exists(taskli_env, "home")
            assert app.tasks_tab.task_tree.border_title == "inbox"
            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "inbox"
            )

        run_pilot(app, scenario)

    def test_a_failed_delete_returns_to_the_list(
        self, taskli_env, monkeypatch
    ):
        seed_lists(taskli_env)
        app = make_app("home")
        toasts = record_toasts(monkeypatch, app)

        def refuse(name: str) -> CommandResult:
            raise TaskliError("storage is locked.")

        monkeypatch.setattr(actions, "delete_list", refuse)

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "D", ConfirmDialog)
            await pilot.press("y")
            await settle(pilot)

            assert list_exists(taskli_env, "home")
            assert toasts == [("storage is locked.", "error")]
            assert app.tasks_tab.task_tree.border_title == "home"
            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "home"
            )

        run_pilot(app, scenario)

    def test_the_prompt_counts_the_sublists(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work")
            await open_form(app, pilot, "D", ConfirmDialog)

            message = str(app.screen.query_one("#message", Static).content)
            assert "1 sublist(s) (work.meetings)" in message

            await pilot.press("y")
            await settle(pilot)

            assert not list_exists(taskli_env, "work")
            assert not list_exists(taskli_env, "work.meetings")

        run_pilot(app, scenario)

    def test_a_no_keeps_the_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "D", ConfirmDialog)
            await pilot.press("n")
            await pilot.pause()

            assert list_exists(taskli_env, "home")
            assert app.tasks_tab.task_tree.border_title == "home"

        run_pilot(app, scenario)

    def test_escape_keeps_the_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "D", ConfirmDialog)
            await pilot.press("escape")
            await pilot.pause()

            assert list_exists(taskli_env, "home")

        run_pilot(app, scenario)

    def test_undo_brings_the_list_back(self, taskli_env):
        seed_lists(taskli_env)
        save_items(taskli_env, "kept", "9")
        app = make_app("kept")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "kept")
            await open_form(app, pilot, "D", ConfirmDialog)
            await pilot.press("y")
            await settle(pilot)

            assert not list_exists(taskli_env, "kept")

            undo()

            assert [i.text for i in load_list(taskli_env, "kept").items] == [
                "task 9"
            ]

        run_pilot(app, scenario)


class TestColorList:
    def test_c_sets_the_picked_color(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "c", ColorPicker)
            names = [color.name.lower() for color in Color]
            colors = app.screen.query_one("#colors", OptionList)
            colors.highlighted = names.index("red")
            await pilot.press("enter")
            await pilot.pause()

            assert load_list(taskli_env, "home").color is Color.RED
            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_the_picker_starts_on_the_current_color(self, taskli_env):
        create_list(taskli_env, "home", Color.BLUE)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "c", ColorPicker)
            names = [color.name.lower() for color in Color]

            assert app.screen.query_one("#colors", OptionList).highlighted == (
                names.index("blue")
            )

        run_pilot(app, scenario)

    def test_escape_keeps_the_color(self, taskli_env):
        create_list(taskli_env, "home", Color.BLUE)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "c", ColorPicker)
            await pilot.press("escape")
            await pilot.pause()

            assert load_list(taskli_env, "home").color is Color.BLUE

        run_pilot(app, scenario)

    def test_undo_restores_the_color(self, taskli_env):
        create_list(taskli_env, "home", Color.BLUE)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "c", ColorPicker)
            app.screen.query_one("#colors", OptionList).highlighted = 1
            await pilot.press("enter")
            await pilot.pause()

            undo()

            assert load_list(taskli_env, "home").color is Color.BLUE

        run_pilot(app, scenario)


class TestOffTarget:
    @pytest.mark.parametrize("key", ["R", "D", "c"])
    def test_a_view_row_is_not_a_list(self, taskli_env, monkeypatch, key):
        seed_lists(taskli_env)
        save_view("focus", "-p high")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            app.tasks_tab.sidebar.select_target(Target("view", "focus"))
            await pilot.pause()

            await pilot.press(key)
            await pilot.pause()

            assert toasts == [("select a list first", "warning")]
            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_the_task_pane_ignores_the_list_keys(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.task_tree.focus()
            await pilot.pause()
            await pilot.press("n", "R", "D", "c")
            await pilot.pause()

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_the_details_pane_ignores_the_list_keys(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()
            await pilot.pause()
            await pilot.press("n", "R", "D", "c")
            await pilot.pause()

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)
