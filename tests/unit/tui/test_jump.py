import pytest
from textual.widgets import Label, Tab, TabbedContent, Tabs

from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ItemForm
from taskli.tui.jump import JumpScreen
from utils import add_item, resolve, run_pilot, settle


def seed_work(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "first")
    save_list(storage_dir, work)


class TestJumpScreen:
    @pytest.mark.parametrize(
        ("key", "index"),
        [("s", 1), ("j", 4), ("semicolon", 7)],
        ids=["tab", "pane", "semicolon"],
    )
    def test_a_letter_returns_its_target(self, taskli_env, key, index):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tabs = list(app.screen.query(Tab))
            sidebar = app.tasks_tab.sidebar
            tree = app.tasks_tab.task_tree
            # panes repeat, so that there is a fourth for the ";" key.
            panes = [sidebar, tree, sidebar, tree]
            targets = [*tabs, *panes]
            results = []
            app.push_screen(JumpScreen(tabs, panes), results.append)
            await settle(pilot)

            await pilot.press(key)
            await settle(pilot)

            assert results == [targets[index]]

        run_pilot(app, scenario)

    @pytest.mark.parametrize("key", ["escape", "ctrl+o"])
    def test_cancel_returns_none(self, taskli_env, key):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            results = []
            tabs = list(app.screen.query(Tab))
            app.push_screen(JumpScreen(tabs, []), results.append)
            await settle(pilot)

            await pilot.press(key)
            await settle(pilot)

            assert results == [None]

        run_pilot(app, scenario)

    def test_a_resize_returns_none(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            results = []
            tabs = list(app.screen.query(Tab))
            app.push_screen(JumpScreen(tabs, []), results.append)
            await settle(pilot)

            await pilot.resize_terminal(100, 30)
            await settle(pilot)

            assert results == [None]

        run_pilot(app, scenario)

    def test_labels_sit_on_their_targets(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tab = app.screen.query(Tab).first()
            tree = app.tasks_tab.task_tree
            pane = tree.parent
            app.push_screen(JumpScreen([tab], [tree]))
            await settle(pilot)

            placed = {
                str(label.content): label.region.offset
                for label in app.screen.query(Label)
            }

            assert placed == {
                "a": tab.region.offset,
                "j": pane.region.offset,
            }
            assert placed["a"] == (0, 0)

        run_pilot(app, scenario)


class TestJumpKey:
    @pytest.mark.parametrize(
        ("key", "tab_id"),
        [("a", "tasks"), ("s", "agenda"), ("d", "done"), ("f", "trash")],
        ids=["current", "agenda", "done", "trash"],
    )
    def test_reaches_a_tab(self, taskli_env, key, tab_id):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            app.tasks_tab.details.focus()
            await settle(pilot)

            await pilot.press("ctrl+o", key)
            await settle(pilot)

            assert app.screen.query_one(TabbedContent).active == tab_id
            assert app.focused is getattr(app, f"{tab_id}_tab").main_pane

        run_pilot(app, scenario)

    def test_leaves_the_tab_bar(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            app.screen.query_one(Tabs).focus()
            await settle(pilot)

            await pilot.press("ctrl+o", "s")
            await settle(pilot)

            assert app.focused is app.agenda_tab.main_pane

        run_pilot(app, scenario)

    @pytest.mark.parametrize(
        ("tab_id", "key", "selector"),
        [
            ("tasks", "j", "#sidebar"),
            ("tasks", "k", "#task-tree"),
            ("tasks", "l", "#details"),
            ("agenda", "j", "#agenda-tree"),
            ("agenda", "k", "#agenda-details"),
            ("done", "j", "#done-summary"),
            ("done", "k", "#done-tree"),
            ("done", "l", "#done-details"),
            ("trash", "j", "#trash-tree"),
            ("trash", "k", "#trash-details"),
        ],
        ids=[
            "sidebar",
            "task-tree",
            "details",
            "agenda-tree",
            "agenda-details",
            "done-stats",
            "done-tree",
            "done-details",
            "trash-tree",
            "trash-details",
        ],
    )
    def test_reaches_a_pane(self, taskli_env, tab_id, key, selector):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab(tab_id)
            await settle(pilot)

            await pilot.press("ctrl+o", key)
            await settle(pilot)

            assert app.focused is app.screen.query_one(selector)

        run_pilot(app, scenario)

    def test_skips_a_hidden_sidebar(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("b")
            app.tasks_tab.details.focus()
            await settle(pilot)

            await pilot.press("ctrl+o", "j")
            await settle(pilot)

            assert app.focused is app.tasks_tab.task_tree

        run_pilot(app, scenario)

    def test_cancel_changes_nothing(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            app.tasks_tab.details.focus()
            await settle(pilot)

            await pilot.press("ctrl+o")
            await settle(pilot)
            await pilot.press("escape")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert app.screen.query_one(TabbedContent).active == "tasks"
            assert app.focused is app.tasks_tab.details

        run_pilot(app, scenario)

    def test_stays_open_for_a_letter_without_target(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("ctrl+o")
            await settle(pilot)

            await pilot.press("g")
            await settle(pilot)

            assert isinstance(app.screen, JumpScreen)

        run_pilot(app, scenario)

    def test_does_nothing_in_a_form(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            await pilot.press("ctrl+o")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)

        run_pilot(app, scenario)

    def test_is_off_while_zoomed(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("z")
            await settle(pilot)

            await pilot.press("ctrl+o")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)
