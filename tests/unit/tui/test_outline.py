from textual.app import App, ComposeResult
from textual.widgets import Static

from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.outline import Outline, TreePane
from taskli.tui.task_tree import TaskTree
from utils import add_item, add_subtask, resolve, run_pilot, settle

LONG_TITLE = " ".join(["word"] * 60)


def screen_rows(tree: TaskTree) -> list[str]:
    height = tree.virtual_size.height

    return [tree.render_line(y).text.rstrip() for y in range(height)]


def seed_tree(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "parent")
    add_subtask(work, "1", "child")
    add_item(work, "leaf", item_id="2")
    save_list(storage_dir, work)


def seed_nested(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "a")
    add_subtask(work, "1", "a one")
    add_subtask(work, "1.1", "a one one")
    add_subtask(work, "1", "a two")
    add_subtask(work, "1.2", "a two one")
    add_item(work, "b", item_id="2")
    add_subtask(work, "2", "b one")
    save_list(storage_dir, work)


def cursor_id(tree: TaskTree) -> str:
    row = tree.cursor_row()
    assert row is not None and row.item is not None

    return row.item.id


class TestRows:
    def test_a_long_title_wraps_in_full(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, LONG_TITLE)
        save_list(taskli_env, work)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            first, *rest = screen_rows(app.tasks_tab.task_tree)

            assert len(rest) >= 2
            assert " ".join([first, *rest]).count("word") == 60

        run_pilot(app, scenario)


class PaneHost(App[None]):
    def compose(self) -> ComposeResult:
        yield TreePane(Outline(), Static("above", id="above"))


class TestTreePane:
    def test_puts_the_widgets_above_the_header(self):
        app = PaneHost()

        async def scenario(pilot):
            above, header, tree = app.query_one(TreePane).children

            assert above.id == "above"
            assert header.has_class("tree-header")
            assert isinstance(tree, Outline)

        run_pilot(app, scenario)


class TestCollapse:
    def test_collapse_hides_the_children(self, taskli_env):
        seed_tree(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            await pilot.press("shift+left")
            await settle(pilot)
            rows = screen_rows(tree)

            assert len(rows) == 3
            assert rows[0].startswith("▸ ")
            assert not any("child" in row for row in rows)

        run_pilot(app, scenario)

    def test_a_click_on_the_arrow_toggles_without_moving(self, taskli_env):
        seed_tree(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            await pilot.press("j", "j", "j")

            # one cell in, past the padding.
            await pilot.click("#task-tree", offset=(1, 0))
            await settle(pilot)

            assert tree.root.children[0].is_collapsed
            assert tree.cursor_row().item.id == "2"

        run_pilot(app, scenario)

    def test_a_hidden_cursor_goes_to_the_shown_ancestor(self, taskli_env):
        seed_nested(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "1.1.1")
            await settle(pilot)

            await pilot.click("#task-tree", offset=(1, 0))
            await settle(pilot)

            assert cursor_id(tree) == "1"
            assert app.tasks_tab.details.highlighted_subtask() == "1.1"

        run_pilot(app, scenario)


class TestToggleSiblings:
    def test_closes_then_opens_them_all(self, taskli_env):
        seed_nested(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "1.1")

            await pilot.press("shift+space")
            await settle(pilot)

            siblings = tree.root.children[0].children
            assert all(node.is_collapsed for node in siblings)
            assert tree.last_line == 7
            assert cursor_id(tree) == "1.1"

            await pilot.press("shift+space")
            await settle(pilot)

            assert all(node.is_expanded for node in siblings[:2])
            assert tree.last_line == 11

        run_pilot(app, scenario)

    def test_closes_a_mix_and_stays_closed(self, taskli_env):
        seed_nested(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "1.1")

            await pilot.press("shift+left", "shift+space")
            await settle(pilot)
            # hiding done tasks builds the tree again.
            await pilot.press("H")
            await settle(pilot)

            siblings = tree.root.children[0].children
            assert all(node.is_collapsed for node in siblings)
            assert tree.last_line == 7

        run_pilot(app, scenario)


class TestMark:
    def test_keeps_the_cursor_and_scroll(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        for number in range(1, 21):
            add_subtask(work, "1", f"sub {number}")
        save_list(taskli_env, work)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            # the first mark rebuilds; the second redraws only its row.
            await pilot.press("space", *["j"] * 10)
            await settle(pilot)
            scroll = tree.scroll_y
            assert scroll > 0

            await pilot.press("space")
            await settle(pilot)
            row = tree.render_line(10 - int(tree.scroll_y)).text

            assert tree.cursor_line == 10
            assert tree.scroll_y == scroll
            assert "✓ " in row
            assert "sub 10" in row

        run_pilot(app, scenario, size=(100, 16))


class TestCursor:
    def test_collapse_on_a_closed_or_leaf_row_goes_up(self, taskli_env):
        seed_nested(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "1.1.1")

            await pilot.press("shift+left")
            assert cursor_id(tree) == "1.1"

            # closes 1.1, then goes up from the closed row.
            await pilot.press("shift+left", "shift+left")
            assert cursor_id(tree) == "1"

            # closes 1, which has no parent row to go to.
            await pilot.press("shift+left", "shift+left")
            assert cursor_id(tree) == "1"
            assert tree.root.children[0].is_collapsed

        run_pilot(app, scenario)

    def test_expand_opens_a_closed_row_in_place(self, taskli_env):
        seed_nested(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            await pilot.press("shift+left", "shift+right")

            assert tree.root.children[0].is_expanded
            assert cursor_id(tree) == "1"

        run_pilot(app, scenario)

    def test_moves_between_siblings_and_out(self, taskli_env):
        seed_nested(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "1.1")

            # the tasks tab takes shift+up and shift+down to reorder.
            tree.action_cursor_sibling(1)
            assert cursor_id(tree) == "1.2"

            tree.action_cursor_sibling(-1)
            assert cursor_id(tree) == "1.1"

            tree.action_cursor_sibling(-1)
            assert cursor_id(tree) == "1"

            tree.select_item("work", "1.2")
            # the add row is the last sibling.
            tree.action_cursor_sibling(1)
            tree.action_cursor_sibling(1)
            assert cursor_id(tree) == "2"

        run_pilot(app, scenario)

    def test_does_not_wrap_at_the_ends(self, taskli_env):
        seed_tree(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            await pilot.press("up", "k")
            assert tree.cursor_line == 0

            # the first `down` leaves the tab bar, where `up` went.
            await pilot.press("down", "down", "down", "down", "down", "j")
            assert tree.cursor_line == tree.last_line == 4

        run_pilot(app, scenario)
