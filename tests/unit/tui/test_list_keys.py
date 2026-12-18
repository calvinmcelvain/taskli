import pytest
from textual.widgets import Input, OptionList, Static

from taskli.commands.result import CommandResult
from taskli.commands.saved_views import save_view
from taskli.exceptions import TaskliError
from taskli.models.attributes import Color
from taskli.models.config import Config
from taskli.storage.config import save_config
from taskli.storage.lists import list_exists, load_list
from taskli.tui import actions
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ColorPicker, ConfirmDialog, ListMenu, NameForm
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


async def choose(
    app: TaskliApp, pilot, choice: str, screen_type: type
) -> None:
    """Pick an entry of the selected list's menu."""

    await open_form(app, pilot, "e", ListMenu)
    menu = app.screen.query_one("#actions", OptionList)
    menu.highlighted = menu.get_option_index(choice)
    await open_form(app, pilot, "enter", screen_type)


async def submit_name(app: TaskliApp, pilot, name: str) -> None:
    app.screen.query_one("#name", Input).value = name
    await pilot.press("enter")
    await settle(pilot)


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
            assert app.tasks_tab.tree_pane.border_title == "garden"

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


class TestNewListRow:
    def test_is_last_and_there_without_lists(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            sidebar = app.tasks_tab.sidebar
            sidebar.load([], [])

            labels = [str(node.label) for node in sidebar.root.children]
            assert labels == ["+ New list"]

            sidebar.load([("work", None)], ["focus"])

            assert str(sidebar.root.children[-1].label) == "+ New list"

        run_pilot(app, scenario)

    def test_highlighting_it_opens_nothing(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            app.tasks_tab.sidebar.select_target(Target("new", ""))
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert app.tasks_tab.tree_pane.border_title == "work"

        run_pilot(app, scenario)

    def test_enter_creates_a_list_and_opens_it(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            app.tasks_tab.sidebar.select_target(Target("new", ""))
            await pilot.pause()

            await open_form(app, pilot, "enter", NameForm)
            await submit_name(app, pilot, "garden")

            assert list_exists(taskli_env, "garden")
            assert app.tasks_tab.tree_pane.border_title == "garden"

        run_pilot(app, scenario)

    def test_a_click_opens_the_form(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            # under the border and the three list rows.
            await pilot.click("#sidebar", offset=(6, 4))
            await settle(pilot)

            assert isinstance(app.screen, NameForm)

        run_pilot(app, scenario)

    def test_keeps_the_cursor_across_a_reload(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            sidebar = app.tasks_tab.sidebar
            sidebar.select_target(Target("new", ""))

            app.tasks_tab.reload()
            await pilot.pause()

            assert sidebar.selected_target() == Target("new", "")

        run_pilot(app, scenario)


class TestListMenu:
    def test_escape_does_nothing(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await open_form(app, pilot, "e", ListMenu)

            await pilot.press("escape")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert list_exists(taskli_env, "home")

        run_pilot(app, scenario)

    def test_the_sidebar_footer_offers_edit(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            await settle(pilot)

            binding = app.screen.active_bindings["e"].binding
            assert binding.description == "Edit"
            assert binding.action == "edit_list"

        run_pilot(app, scenario)


class TestRenameList:
    def test_renames_the_selected_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await choose(app, pilot, "rename", NameForm)

            assert app.screen.query_one("#name", Input).value == "home"

            await submit_name(app, pilot, "house")

            assert list_exists(taskli_env, "house")
            assert not list_exists(taskli_env, "home")
            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "house"
            )
            assert app.tasks_tab.tree_pane.border_title == "house"

        run_pilot(app, scenario)

    def test_the_configured_delimiter_fills_the_form(self, taskli_env):
        seed_lists(taskli_env)
        save_config(taskli_env, Config(sublist_delimiter="/"))
        app = make_app("work.meetings")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "work.meetings")
            await choose(app, pilot, "rename", NameForm)

            assert app.screen.query_one("#name", Input).value == (
                "work/meetings"
            )

            await submit_name(app, pilot, "work/talks")

            assert list_exists(taskli_env, "work.talks")

        run_pilot(app, scenario)


class TestDeleteList:
    def test_deletes_after_a_yes(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await choose(app, pilot, "delete", ConfirmDialog)

            message = str(app.screen.query_one("#message", Static).content)
            assert message == "delete list 'home' and all its items?"

            await pilot.press("y")
            await settle(pilot)

            assert not list_exists(taskli_env, "home")
            assert app.tasks_tab.tree_pane.border_title == "inbox"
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
            await choose(app, pilot, "delete", ConfirmDialog)
            await pilot.press("y")
            await settle(pilot)

            assert list_exists(taskli_env, "home")
            assert toasts == [("storage is locked.", "error")]
            assert app.tasks_tab.tree_pane.border_title == "home"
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
            await choose(app, pilot, "delete", ConfirmDialog)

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
            await choose(app, pilot, "delete", ConfirmDialog)
            await pilot.press("n")
            await pilot.pause()

            assert list_exists(taskli_env, "home")
            assert app.tasks_tab.tree_pane.border_title == "home"

        run_pilot(app, scenario)


class TestColorList:
    def test_sets_the_picked_color(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await focus_list(app, pilot, "home")
            await choose(app, pilot, "color", ColorPicker)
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
            await choose(app, pilot, "color", ColorPicker)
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
            await choose(app, pilot, "color", ColorPicker)
            await pilot.press("escape")
            await pilot.pause()

            assert load_list(taskli_env, "home").color is Color.BLUE

        run_pilot(app, scenario)


class TestOffTarget:
    @pytest.mark.parametrize(
        "target", [Target("view", "focus"), Target("new", "")]
    )
    def test_only_a_list_row_has_a_menu(self, taskli_env, target):
        seed_lists(taskli_env)
        save_view("focus", "-p high")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            app.tasks_tab.sidebar.select_target(target)
            await pilot.pause()

            await pilot.press("e")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_the_task_pane_ignores_the_list_keys(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.task_tree.focus()
            await pilot.pause()
            await pilot.press("n")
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
            await pilot.press("n")
            await pilot.pause()

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)
