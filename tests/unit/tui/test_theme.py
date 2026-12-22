from textual.command import CommandPalette
from textual.widgets import Input

from taskli.commands.config import set_config
from taskli.commands.session import display_settings
from taskli.models.lists import TaskliList
from taskli.storage.config import config_file_path
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import HelpScreen, ItemForm
from utils import add_item, record_toasts, resolve, run_pilot, settle, wait_for


def seed_work(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "first")
    save_list(storage_dir, work)


async def pick(pilot, name: str) -> None:
    await pilot.press("t")
    await settle(pilot)
    assert isinstance(pilot.app.screen, CommandPalette)

    await pilot.press(*name)
    await settle(pilot)
    await pilot.press("enter")
    await settle(pilot)


class TestThemePicker:
    def test_saves_the_pick_for_the_next_app(self, taskli_env):
        seed_work(taskli_env)
        first = TaskliApp("work", resolve)
        second = TaskliApp("work", resolve)

        async def choose(pilot):
            await settle(pilot)

            await pick(pilot, "nord")

            await wait_for(pilot, lambda: first.theme == "nord")
            assert display_settings().theme == "nord"

        async def reopen(pilot):
            await settle(pilot)

            assert second.theme == "nord"

        run_pilot(first, choose)
        run_pilot(second, reopen)

    def test_undo_restores_the_old_theme(self, taskli_env):
        seed_work(taskli_env)
        set_config("tui_theme", "gruvbox")
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pick(pilot, "nord")
            await wait_for(pilot, lambda: app.theme == "nord")

            await pilot.press("ctrl+z")
            await settle(pilot)

            assert app.theme == "gruvbox"

        run_pilot(app, scenario)

    def test_t_in_a_form_is_typed(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            await pilot.press("t")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert app.screen.query_one("#text", Input).value == "t"

        run_pilot(app, scenario)

    def test_t_in_a_popup_does_nothing(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("h")
            await settle(pilot)

            await pilot.press("t")
            await settle(pilot)

            assert isinstance(app.screen, HelpScreen)

        run_pilot(app, scenario)


class TestSavedTheme:
    def test_applies_an_outside_change_on_poll(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 0.05

        async def scenario(pilot):
            await settle(pilot)

            set_config("tui_theme", "nord")

            await wait_for(pilot, lambda: app.theme == "nord")

        run_pilot(app, scenario)

    def test_none_restores_the_default(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        default = app.theme
        set_config("tui_theme", "nord")
        app.POLL_SECONDS = 0.05

        async def scenario(pilot):
            await settle(pilot)
            assert app.theme == "nord"

            set_config("tui_theme", "none")

            await wait_for(pilot, lambda: app.theme == default)

        run_pilot(app, scenario)

    def test_corrupted_config_shows_an_error(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        config_file_path(taskli_env).write_text("not json")
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)

            assert app.is_running
            assert "error" in [severity for _, severity in toasts]

        run_pilot(app, scenario)

    def test_config_corrupted_while_running_shows_an_error(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            toasts.clear()

            config_file_path(taskli_env).write_text("not json")
            app.reload_visible()
            await settle(pilot)

            assert app.is_running
            assert "error" in [severity for _, severity in toasts]

        run_pilot(app, scenario)

    def test_unknown_name_warns_once_and_falls_back(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        set_config("tui_theme", "no-such-theme")
        app = TaskliApp("work", resolve)
        default = app.theme
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)

            app.reload_visible()
            await settle(pilot)

            assert app.theme == default
            assert [severity for _, severity in toasts] == ["warning"]

        run_pilot(app, scenario)
