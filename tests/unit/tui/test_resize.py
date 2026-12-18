import pytest
from textual.geometry import Offset
from textual.widget import Widget

from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.resize import Divider
from utils import add_item, resolve, run_pilot, settle


def seed_work(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "first", description="notes")
    save_list(storage_dir, work)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


async def drag(pilot, start: Offset, x: int = 0, y: int = 0) -> None:
    await pilot.mouse_down(offset=start)
    await pilot.mouse_up(offset=start + Offset(x, y))
    await settle(pilot)


async def drag_divider(pilot, x: int) -> None:
    divider = pilot.app.tasks_tab.query_one(Divider)

    await drag(pilot, divider.region.offset + Offset(0, 3), x=x)


async def drag_title(pilot, pane: Widget, y: int) -> None:
    await drag(pilot, pane.region.offset + Offset(4, 0), y=y)


class TestSidebarWidth:
    def test_follows_the_divider(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            sidebar = app.tasks_tab.sidebar
            before = sidebar.region.width

            await drag_divider(pilot, 8)
            wider = sidebar.region.width
            await drag_divider(pilot, -4)

            assert wider > before
            assert before < sidebar.region.width < wider
            assert not app.screen.selections

        run_pilot(app, scenario)

    def test_stops_following_after_release(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            sidebar = app.tasks_tab.sidebar
            await drag_divider(pilot, 8)
            dragged = sidebar.region.width

            await pilot.hover(offset=(60, 10))
            await settle(pilot)

            assert sidebar.region.width == dragged

        run_pilot(app, scenario)

    def test_stays_within_a_narrower_terminal(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            sidebar = app.tasks_tab.sidebar
            await drag_divider(pilot, 100)
            dragged = sidebar.region.width

            await pilot.resize_terminal(60, 40)
            await settle(pilot)

            assert sidebar.region.width < dragged
            assert app.tasks_tab.task_tree.region.width > 0

        run_pilot(app, scenario)

    def test_is_set_aside_while_zoomed(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            sidebar = app.tasks_tab.sidebar
            await drag_divider(pilot, 8)
            dragged = sidebar.region.width
            sidebar.focus()

            await pilot.press("z")
            await settle(pilot)
            assert sidebar.region.width < dragged

            await pilot.press("z")
            await settle(pilot)
            assert sidebar.region.width == dragged

        run_pilot(app, scenario)

    def test_the_divider_hides_with_the_sidebar(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            divider = app.tasks_tab.query_one(Divider)

            await pilot.press("b")
            assert not divider.display

            await pilot.press("b")
            assert divider.display

        run_pilot(app, scenario)


class TestDetailsHeight:
    def test_follows_its_title_bar(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            before = details.region.height

            await drag_title(pilot, details, -6)
            taller = details.region.height
            await drag_title(pilot, details, 3)

            assert taller > before
            assert before < details.region.height < taller
            assert not app.screen.selections

        run_pilot(app, scenario)

    def test_ignores_a_drag_below_the_title_bar(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            before = details.region.height

            await drag(pilot, details.region.offset + Offset(4, 1), y=-6)

            assert details.region.height == before

        run_pilot(app, scenario)

    @pytest.mark.parametrize("key", ["z", "escape"])
    def test_is_set_aside_while_zoomed(self, taskli_env, key):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            before = details.region.height
            await drag_title(pilot, details, 3)
            dragged = details.region.height
            details.focus()

            await pilot.press("z")
            await settle(pilot)
            assert details.region.height > before

            await pilot.press(key)
            await settle(pilot)
            assert details.region.height == dragged

        run_pilot(app, scenario)

    def test_is_separate_in_each_tab(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            before = app.tasks_tab.details.region.height
            app.action_show_tab("agenda")
            await settle(pilot)
            details = app.agenda_tab.details
            agenda_before = details.region.height

            await drag_title(pilot, details, -6)
            assert details.region.height > agenda_before

            app.action_show_tab("tasks")
            await settle(pilot)
            assert app.tasks_tab.details.region.height == before

        run_pilot(app, scenario)
