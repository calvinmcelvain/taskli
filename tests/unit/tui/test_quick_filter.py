from textual.content import Content
from textual.widgets import Tabs

from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ItemForm
from taskli.tui.task_tree import TaskTree
from utils import add_item, add_subtask, resolve, run_pilot, settle


def seed_lists(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "alpha")
    add_item(work, "parent")
    add_subtask(work, "2", "zebra")
    add_subtask(work, "2", "other")
    add_item(work, "groceries", description="by the zebra crossing")
    save_list(storage_dir, work)

    meetings = TaskliList(name="work.meetings")
    add_item(meetings, "standup", item_id="4")
    save_list(storage_dir, meetings)

    home = TaskliList(name="home")
    add_item(home, "milk", item_id="5")
    save_list(storage_dir, home)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


def visible(tree: TaskTree) -> list[str]:
    """Return the text of each row on screen, without markers and ids."""

    nodes = [tree.get_node_at_line(i) for i in range(tree.last_line + 1)]

    return [
        node.data.item.text if node.data.item else str(node.label)
        for node in nodes
        if node is not None and node.data is not None
    ]


def cursor_text(tree: TaskTree) -> str:
    row = tree.cursor_row()
    assert row is not None and row.item is not None

    return row.item.text


def note(app: TaskliApp) -> str:
    subtitle = app.tasks_tab.tree_pane.border_subtitle or ""

    return Content.from_markup(subtitle).plain


async def filter_by(pilot, text: str) -> None:
    await settle(pilot)
    await pilot.press("slash")
    await settle(pilot)
    await pilot.press(*text)
    await settle(pilot)


class TestNarrowing:
    def test_keeps_matches_and_parents(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            tree = app.tasks_tab.task_tree
            assert app.tasks_tab.query_field.has_focus
            assert visible(tree) == ["parent", "zebra", "groceries"]
            assert cursor_text(tree) == "zebra"
            assert note(app) == "/zebra"

        run_pilot(app, scenario)

    def test_shows_a_sublist_header_only_with_a_match(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "standup")

            rows = visible(app.tasks_tab.task_tree)
            assert len(rows) == 2
            assert "meetings" in rows[0]
            assert rows[1] == "standup"

        run_pilot(app, scenario)

    def test_note_shows_brackets_as_typed(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("slash")
            await settle(pilot)

            app.tasks_tab.query_field.value = "[b]"
            await settle(pilot)

            assert note(app) == "/[b]"

        run_pilot(app, scenario)

    def test_drops_marks_on_hidden_rows(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            await pilot.press("space")
            await settle(pilot)
            assert tree.marks

            await filter_by(pilot, "zebra")

            assert not tree.marks

        run_pilot(app, scenario)

    def test_opens_a_collapsed_parent_and_closes_it_again(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "2")
            await pilot.press("shift+left")
            await settle(pilot)
            assert "zebra" not in visible(tree)

            await filter_by(pilot, "zebra")

            assert "zebra" in visible(tree)

            await pilot.press("enter", "down", "escape")
            await settle(pilot)

            assert cursor_text(tree) == "groceries"
            assert "zebra" not in visible(tree)

        run_pilot(app, scenario)

    def test_collapsing_while_filtered_is_forgotten(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")
            await pilot.press("enter")
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            tree.select_item("work", "2")
            await pilot.press("shift+left")
            await settle(pilot)
            assert "zebra" not in visible(tree)

            await pilot.press("escape")
            await settle(pilot)

            assert "zebra" in visible(tree)

        run_pilot(app, scenario)


class TestKeys:
    def test_enter_moves_into_the_narrowed_tasks(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            await pilot.press("enter")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            assert tree.has_focus
            assert app.tasks_tab.query_field.display
            assert visible(tree) == ["parent", "zebra", "groceries"]

        run_pilot(app, scenario)

    def test_down_moves_in_and_slash_selects_the_old_text(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")
            await pilot.press("down")
            await settle(pilot)
            assert app.tasks_tab.task_tree.has_focus

            await pilot.press("slash")
            await settle(pilot)

            field = app.tasks_tab.query_field
            assert field.has_focus
            assert field.selected_text == "zebra"

        run_pilot(app, scenario)

    def test_up_goes_to_the_tab_bar(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "z")

            await pilot.press("up")
            await settle(pilot)

            assert isinstance(app.focused, Tabs)

        run_pilot(app, scenario)

    def test_escape_in_the_field_restores_the_tree(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            await pilot.press("escape")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            assert app.is_running
            assert tree.has_focus
            assert not app.tasks_tab.query_field.display
            assert app.tasks_tab.query_field.value == ""
            assert "alpha" in visible(tree)
            assert cursor_text(tree) == "zebra"
            assert note(app) == ""

        run_pilot(app, scenario)

    def test_escape_in_the_tree_clears_the_filter(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            await pilot.press("enter", "escape")
            await settle(pilot)

            assert app.is_running
            assert not app.tasks_tab.query_field.display
            assert "alpha" in visible(app.tasks_tab.task_tree)

        run_pilot(app, scenario)

    def test_enter_on_a_blank_field_closes_it(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "")

            await pilot.press("enter")
            await settle(pilot)

            assert app.tasks_tab.task_tree.has_focus
            assert not app.tasks_tab.query_field.display

        run_pilot(app, scenario)

    def test_app_and_pane_keys_are_typed_or_move_the_caret(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "qhzbda")

            await pilot.press("left", "x")
            await settle(pilot)

            assert app.is_running
            assert app.screen is app.screen_stack[0]
            assert app.tasks_tab.query_field.has_focus
            assert app.tasks_tab.query_field.value == "qhzbdxa"

        run_pilot(app, scenario)

    def test_tab_skips_the_field_from_the_sidebar(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            await pilot.press("tab")
            await settle(pilot)
            assert app.tasks_tab.task_tree.has_focus

            app.tasks_tab.sidebar.focus()
            await settle(pilot)
            await pilot.press("tab")
            await settle(pilot)

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_a_still_adds(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            await pilot.press("enter", "a")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)

        run_pilot(app, scenario)

    def test_works_in_a_zoomed_pane(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("z")
            await settle(pilot)

            await filter_by(pilot, "zebra")

            assert app.screen.maximized is app.tasks_tab.tree_pane
            assert app.tasks_tab.query_field.has_focus
            assert app.tasks_tab.query_field.region.height == 1

        run_pilot(app, scenario)


class TestLifetime:
    def test_survives_a_reload_and_the_planned_toggle(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")
            await pilot.press("enter")
            await settle(pilot)

            app.reload_visible()
            await pilot.press("P", "P")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            assert visible(tree) == ["parent", "zebra", "groceries"]
            assert note(app) == "/zebra"

        run_pilot(app, scenario)

    def test_opening_another_list_clears_it(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await filter_by(pilot, "zebra")

            app.tasks_tab.open_list("home")
            await settle(pilot)

            assert not app.tasks_tab.query_field.display
            assert app.tasks_tab.query_field.value == ""
            assert visible(app.tasks_tab.task_tree) == ["milk", "+ Add task"]

        run_pilot(app, scenario)
