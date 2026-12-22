import importlib
import inspect
import pkgutil

import pytest
from textual.command import CommandList, CommandPalette
from textual.content import Content
from textual.widgets import TabbedContent

import taskli.tui
from taskli.models.lists import TaskliList
from taskli.storage.config import config_file_path
from taskli.storage.lists import delete_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import HelpScreen, ItemForm
from taskli.tui.palette import (
    KEY_ONLY,
    TITLES,
    Commands,
    action_commands,
    list_commands,
)
from utils import add_item, record_toasts, resolve, run_pilot, settle


def seed_work(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "first")
    save_list(storage_dir, work)


def focused_commands(app):
    commands = action_commands(app, app.screen.active_bindings)

    return {command.name: command for command in commands}


def bound_actions() -> set[str]:
    """Return every action in the BINDINGS of the TUI's non-popup classes."""

    found: set[str] = set()
    for info in pkgutil.iter_modules(taskli.tui.__path__):
        if info.name in ("forms", "suggest", "fields", "jump"):
            continue
        module = importlib.import_module(f"taskli.tui.{info.name}")
        for _, owner in inspect.getmembers(module, inspect.isclass):
            if owner.__module__ != module.__name__:
                continue
            for binding in owner.__dict__.get("BINDINGS", []):
                found.add(binding.action)

    return found


class TestTitles:
    def test_cover_every_bound_action(self):
        assert bound_actions() - set(TITLES) - KEY_ONLY == set()


class TestActionCommands:
    def test_follow_the_focused_pane(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            assert "Add" in focused_commands(app)

            app.tasks_tab.sidebar.focus()
            await settle(pilot)

            assert "Add" not in focused_commands(app)
            assert "New list" in focused_commands(app)

        run_pilot(app, scenario)

    def test_show_the_shortest_key(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            commands = focused_commands(app)

            assert commands["Quit"].help_text == "q"

        run_pilot(app, scenario)

    def test_running_one_acts(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            await focused_commands(app)["Add"].callback()
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)

        run_pilot(app, scenario)


class TestListCommands:
    def test_show_the_delimiter_and_open_by_dotted_name(self):
        opened: list[str] = []

        (command,) = list_commands(["work.meetings"], "/", opened.append)
        command.callback()

        assert command.name == "work/meetings"
        assert command.help_text == "List"
        assert opened == ["work.meetings"]


class TestPaletteKey:
    def test_runs_an_action(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("ctrl+p")
            await settle(pilot)
            await pilot.press(*"help")
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

            assert isinstance(app.screen, HelpScreen)

        run_pilot(app, scenario)

    def test_opens_a_list_from_another_tab(self, taskli_env):
        seed_work(taskli_env)
        save_list(taskli_env, TaskliList(name="home"))
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab("agenda")
            await settle(pilot)

            await pilot.press("ctrl+p")
            await settle(pilot)
            await pilot.press(*"home")
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

            assert app.screen.query_one(TabbedContent).active == "tasks"
            assert app.tasks_tab.spec.list_name == "home"
            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_runs_a_pane_action(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("ctrl+p")
            await settle(pilot)
            await pilot.press(*"add")
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)

        run_pilot(app, scenario)

    def test_opens_a_list_while_zoomed(self, taskli_env):
        seed_work(taskli_env)
        save_list(taskli_env, TaskliList(name="home"))
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("z")
            await settle(pilot)

            assert app.screen.maximized is not None

            await pilot.press("ctrl+p")
            await settle(pilot)
            await pilot.press(*"home")
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

            assert app.screen.maximized is None
            assert app.tasks_tab.spec.list_name == "home"
            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_offers_the_lists_on_disk_from_another_tab(self, taskli_env):
        seed_work(taskli_env)
        save_list(taskli_env, TaskliList(name="old"))
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab("agenda")
            await settle(pilot)
            save_list(taskli_env, TaskliList(name="new"))
            delete_list(taskli_env, "old")
            app.poll()
            await settle(pilot)

            await pilot.press("ctrl+p")
            await settle(pilot)

            options = app.screen.query_one(CommandList)
            names = {
                options.get_option_at_index(index).prompt.plain.split("\n")[0]
                for index in range(options.option_count)
            }
            assert "new" in names
            assert "old" not in names

        run_pilot(app, scenario)

    def test_opens_when_the_lists_cannot_be_read(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab("agenda")
            await settle(pilot)
            config_file_path(taskli_env).write_text("not json")
            app.poll()
            await settle(pilot)
            toasts.clear()

            await pilot.press("ctrl+p")
            await settle(pilot)

            assert isinstance(app.screen, CommandPalette)
            assert [severity for _, severity in toasts] == ["error"]

        run_pilot(app, scenario)

    def test_does_nothing_in_a_form(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            await pilot.press("ctrl+p")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)

        run_pilot(app, scenario)


class TestCommands:
    @pytest.mark.parametrize("query", ["", "old"], ids=["discover", "search"])
    def test_bracketed_names_survive(self, taskli_env, query):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            commands = list_commands(["[bold]"], ".", lambda name: None)
            provider = Commands(app.screen, commands)

            app.push_screen(CommandPalette(providers=[provider]))
            await settle(pilot)
            await pilot.press(*query)
            await settle(pilot)

            option = app.screen.query_one(CommandList).get_option_at_index(0)
            assert isinstance(option.prompt, Content)
            assert option.prompt.plain.split("\n")[0] == "[bold]"

        run_pilot(app, scenario)
