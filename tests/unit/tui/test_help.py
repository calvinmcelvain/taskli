import importlib
import inspect
import pkgutil

import pytest
from textual.binding import Binding
from textual.widgets import Input, Tree
from textual.widgets._footer import FooterKey

import taskli.tui
from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import HELP_KEYS, HelpScreen, ItemForm
from utils import add_item, resolve, run_pilot, settle


def seed_work(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "first")
    save_list(storage_dir, work)


def bound_keys() -> set[str]:
    """Return every key in the BINDINGS of the TUI's own classes."""

    found: set[str] = set()
    for info in pkgutil.iter_modules(taskli.tui.__path__):
        module = importlib.import_module(f"taskli.tui.{info.name}")
        for _, owner in inspect.getmembers(module, inspect.isclass):
            if owner.__module__ != module.__name__:
                continue
            for binding in owner.__dict__.get("BINDINGS", []):
                assert isinstance(binding, Binding)
                found.update(binding.key.split(","))

    return found


class TestHelpKeys:
    def test_list_every_bound_key(self):
        listed = {
            key for _, rows in HELP_KEYS for keys, _ in rows for key in keys
        }

        assert bound_keys() - listed == set()

    def test_lists_section_has_the_keys_inherited_from_the_tree(self):
        inherited = {
            key
            for binding in Tree.BINDINGS
            if isinstance(binding, Binding)
            for key in binding.key.split(",")
        }
        sections = dict(HELP_KEYS)
        listed = {
            key
            for name in ("Global", "Lists")
            for keys, _ in sections[name]
            for key in keys
        }

        assert inherited - listed == set()


class TestHelpScreen:
    @pytest.mark.parametrize("key", ["escape", "h"])
    def test_h_opens_it_and_the_key_closes_it(self, taskli_env, key):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("h")
            await settle(pilot)

            assert isinstance(app.screen, HelpScreen)

            await pilot.press(key)
            await settle(pilot)

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_h_in_a_form_is_typed(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            await pilot.press("h")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert app.screen.query_one("#text", Input).value == "h"

        run_pilot(app, scenario)


class TestFooter:
    def test_shows_the_task_tree_keys_in_order(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)

            shown = [key.description for key in app.screen.query(FooterKey)]

            assert shown == [
                "Done",
                "In progress",
                "Undone",
                "Remove",
                "Edit",
                "Move",
                "Add",
                "Subtask",
                "Filter",
                "Help",
                "Quit",
            ]

        run_pilot(app, scenario)
