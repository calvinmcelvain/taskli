from datetime import datetime

import pytest
from textual.geometry import Region
from textual.widgets import Select, Static, TabbedContent, Tabs

from taskli.commands.status import batch_actions
from taskli.models.attributes import Priority
from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui.app import TaskliApp
from taskli.tui.details import Details
from taskli.tui.forms import ItemForm
from utils import add_item, add_subtask, resolve, run_pilot, settle

OVERDUE = datetime(2000, 1, 1)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


def seed_work(storage_dir, description: str = "") -> None:
    work = TaskliList(name="work")
    add_item(
        work,
        "parent",
        due_date=OVERDUE,
        priority=Priority.HIGH,
        description=description or None,
    )
    add_subtask(work, "1", "child")
    add_item(work, "leaf", item_id="2")
    save_list(storage_dir, work)


def active_tab(app: TaskliApp) -> str:
    return app.query_one(TabbedContent).active


def bar(app: TaskliApp) -> Tabs:
    return app.screen_stack[0].query_one(Tabs)


def record_exits(monkeypatch, app: TaskliApp) -> list[int]:
    exits: list[int] = []
    monkeypatch.setattr(app, "exit", lambda *a, **k: exits.append(1))

    return exits


class TestPaneArrows:
    def test_move_across_the_tasks_panes(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tab = app.tasks_tab

            await pilot.press("right")
            assert tab.details.has_focus

            await pilot.press("right")
            assert tab.details.has_focus

            await pilot.press("left")
            assert tab.task_tree.has_focus
            assert tab.task_tree.root.children[0].is_expanded

            await pilot.press("left")
            assert tab.sidebar.has_focus

            await pilot.press("left")
            assert tab.sidebar.has_focus

            await pilot.press("right")
            assert tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_skip_a_hidden_sidebar(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("b", "left")

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_do_nothing_while_zoomed(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("z", "right")

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    @pytest.mark.parametrize("tab_id", ["agenda", "trash"])
    def test_move_between_tree_and_details(self, taskli_env, tab_id):
        seed_work(taskli_env)
        batch_actions("work", remove=["2"])
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab(tab_id)
            await settle(pilot)
            tab = app.agenda_tab if tab_id == "agenda" else app.trash_tab

            await pilot.press("right")
            assert tab.details.has_focus

            await pilot.press("left")
            assert tab.main_pane.has_focus

        run_pilot(app, scenario)


class TestTabBar:
    @pytest.mark.parametrize("key", ["up", "k"])
    def test_up_on_the_top_task_focuses_it(self, taskli_env, key):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press(key)

            assert bar(app).has_focus

        run_pilot(app, scenario)

    def test_up_on_the_top_list_focuses_it(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.tasks_tab.sidebar.focus()
            app.tasks_tab.sidebar.cursor_line = 0
            await settle(pilot)

            await pilot.press("up")

            assert bar(app).has_focus

        run_pilot(app, scenario)

    @pytest.mark.parametrize("tab_id", ["agenda", "trash"])
    def test_up_in_an_empty_tree_focuses_it(self, taskli_env, tab_id):
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab(tab_id)
            await settle(pilot)

            await pilot.press("up")

            assert bar(app).has_focus

        run_pilot(app, scenario)

    def test_arrows_switch_tabs_and_keep_the_focus(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("up")

            for key, tab_id in (
                ("right", "agenda"),
                ("right", "done"),
                ("right", "trash"),
                ("left", "done"),
            ):
                await pilot.press(key)
                await settle(pilot)

                assert active_tab(app) == tab_id
                assert bar(app).has_focus

        run_pilot(app, scenario)

    @pytest.mark.parametrize("key", ["enter", "space", "down"])
    def test_moves_into_the_main_pane(self, taskli_env, key):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("up", "right")
            await settle(pilot)

            await pilot.press(key)
            await settle(pilot)

            assert app.agenda_tab.agenda_tree.has_focus
            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_the_footer_keys_follow_the_focus(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            keys = app.screen.active_bindings

            assert keys["left"].binding.description == "Left pane"
            assert "enter_tab" not in keys["enter"].binding.action

            await pilot.press("up")
            keys = app.screen.active_bindings

            assert keys["left"].binding.description == "Previous tab"
            assert keys["enter"].binding.description == "Open"
            assert "z" not in keys

        run_pilot(app, scenario)


class TestShiftTab:
    def test_cycles_the_tabs_and_focuses_the_main_pane(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            for tab_id in ("agenda", "done", "trash", "tasks"):
                await pilot.press("shift+tab")
                await settle(pilot)

                assert active_tab(app) == tab_id
                assert app.focused is not None
                assert app.focused is not bar(app)

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_leaves_the_focus_on_the_tab_bar(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("up", "shift+tab")
            await settle(pilot)

            assert active_tab(app) == "agenda"
            assert bar(app).has_focus

        run_pilot(app, scenario)

    def test_moves_back_a_field_in_a_popup(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)
            first = app.focused

            await pilot.press("tab")
            assert app.focused is not first

            await pilot.press("shift+tab")

            assert app.focused is first
            assert active_tab(app) == "tasks"

        run_pilot(app, scenario)

    def test_number_keys_do_nothing(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("2", "3")

            assert active_tab(app) == "tasks"

        run_pilot(app, scenario)


class TestUpInDetails:
    @pytest.mark.parametrize("tab_id", ["tasks", "agenda"])
    def test_returns_to_the_tree_from_the_top(self, taskli_env, tab_id):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab(tab_id)
            await settle(pilot)

            await pilot.press("right", "up")
            await settle(pilot)

            assert app.focused is not None
            assert app.focused.id in ("task-tree", "agenda-tree")

        run_pilot(app, scenario)

    def test_scrolls_to_read_before_moving_and_leaving(self, taskli_env):
        seed_work(taskli_env, description="line\n" * 40)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            await pilot.press("right")
            await settle(pilot)

            assert details.scroll_y == 0

            await pilot.press("down", "down")
            await settle(pilot)

            assert details.scroll_y == 2
            assert details.highlighted_subtask() == "1.1"

            await pilot.press("up")
            await settle(pilot)

            assert details.scroll_y == 1
            assert details.has_focus

            await pilot.press("up", "up")
            await settle(pilot)

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)


def subtask_lines(details: Details) -> list[str]:
    subtasks = details.query(Static)[2]
    region = Region(0, 0, *subtasks.outer_size)

    return [strip.text for strip in subtasks.render_lines(region)]


def row_on_screen(details: Details) -> tuple[int, int]:
    """Return the screen lines the highlighted subtask row starts and ends."""

    subtasks = details.query(Static)[2]
    lines = subtask_lines(details)
    starts = [
        index
        for index, line in enumerate(lines)
        if line.startswith(("▸ ", "  "))
    ]
    first = next(i for i in starts if lines[i].startswith("▸ "))
    end = next((i for i in starts if i > first), len(lines))

    return subtasks.region.y + first, subtasks.region.y + end


class TestDetailsCursor:
    def test_is_shown_only_while_the_pane_has_focus(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "first")
        add_subtask(work, "1", "second")
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details

            def marked() -> list[str]:
                lines = subtask_lines(details)

                return [line for line in lines if line.startswith("▸ ")]

            assert marked() == []

            await pilot.press("right")
            await settle(pilot)

            assert len(marked()) == 1
            assert "first" in marked()[0]

            await pilot.press("down")
            await settle(pilot)

            assert len(marked()) == 1
            assert "second" in marked()[0]

            await pilot.press("left")
            await settle(pilot)

            assert marked() == []

            await pilot.press("right")
            await settle(pilot)

            assert len(marked()) == 1
            assert "second" in marked()[0]

        run_pilot(app, scenario)


class TestDetailsDescription:
    def test_sits_above_the_subtasks(self, taskli_env):
        seed_work(taskli_env, description="notes")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            fields, description, subtasks = app.tasks_tab.details.query(Static)

            assert description.region.y == fields.region.y
            assert subtasks.region.y > description.region.y

        run_pilot(app, scenario)

    def test_takes_no_line_when_empty(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            fields, _, subtasks = app.tasks_tab.details.query(Static)

            assert subtasks.region.y == fields.region.y

        run_pilot(app, scenario)


class TestDetailsScroll:
    def test_scrolls_past_a_wrapped_description_first(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent", description=("word " * 300).strip())
        for text in ("first", "second", "third"):
            add_subtask(work, "1", text)
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            await pilot.press("right")
            await settle(pilot)

            def in_view() -> bool:
                top, bottom = row_on_screen(details)
                view = details.scrollable_content_region

                return bool(view.y <= top and bottom <= view.bottom)

            for _ in range(200):
                scrolled, visible = details.scroll_y, in_view()
                await pilot.press("down")
                await settle(pilot)
                if details.highlighted_subtask() != "1.1":
                    break

                assert details.scroll_y == scrolled + 1

            assert details.highlighted_subtask() == "1.2"
            assert scrolled > 0
            assert visible
            assert in_view()

            moves = (("down", "1.3"), ("up", "1.2"), ("up", "1.1"))
            for key, subtask in moves:
                await pilot.press(key)
                await settle(pilot)

                assert details.highlighted_subtask() == subtask
                assert in_view()

        run_pilot(app, scenario, size=(120, 24))

    def test_another_task_opens_at_the_top(self, taskli_env):
        work = TaskliList(name="work")
        for text in ("first", "second"):
            add_item(work, text, description="line\n" * 40)
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            await pilot.press("right")
            await pilot.press(*["down"] * 6)
            await settle(pilot)

            assert details.scroll_y > 0

            await pilot.press("left", "j")
            await settle(pilot)

            assert details.scroll_y == 0

        run_pilot(app, scenario)

    def test_the_highlighted_subtask_stays_in_view(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        for number in range(1, 16):
            long = " word" * 20 if number % 3 == 0 else ""
            add_subtask(work, "1", f"sub{long}")
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            details = app.tasks_tab.details
            await pilot.press("right")
            await settle(pilot)
            steps = [("down", n) for n in range(2, 16)]
            steps += [("down", None)]
            steps += [("up", n) for n in range(15, 0, -1)]

            for key, number in steps:
                await pilot.press(key)
                await settle(pilot)
                top, bottom = row_on_screen(details)
                view = details.scrollable_content_region

                expected = None if number is None else f"1.{number}"
                assert details.highlighted_subtask() == expected
                assert view.y <= top
                assert bottom <= view.bottom

        run_pilot(app, scenario, size=(120, 24))


class TestEscape:
    def test_clears_the_filter_and_marks_then_quits(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = make_app()
        exits = record_exits(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("f")
            await settle(pilot)
            app.screen.query_one("#filter-priority", Select).value = "high"
            await pilot.press("ctrl+s")
            await settle(pilot)
            await pilot.press("space")

            assert app.screen.active_bindings["escape"].binding.action == (
                "clear_view"
            )

            await pilot.press("escape")
            await settle(pilot)

            assert app.tasks_tab.user_filter is None
            assert app.tasks_tab.task_tree.marks == set()
            assert exits == []

            await pilot.press("escape")

            assert exits == [1]

        run_pilot(app, scenario)

    @pytest.mark.parametrize("keys", [("left",), ("right",), ("up",)])
    def test_clears_from_any_pane_and_the_bar(
        self, taskli_env, monkeypatch, keys
    ):
        seed_work(taskli_env)
        app = make_app()
        exits = record_exits(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("space", *keys, "escape")
            await settle(pilot)

            assert app.tasks_tab.task_tree.marks == set()
            assert exits == []

        run_pilot(app, scenario)

    @pytest.mark.parametrize("tab_id", ["agenda", "trash"])
    def test_clears_the_marks_of_the_other_tabs(
        self, taskli_env, monkeypatch, tab_id
    ):
        seed_work(taskli_env)
        batch_actions("work", remove=["2"])
        app = make_app()
        exits = record_exits(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab(tab_id)
            await settle(pilot)
            tree = (
                app.agenda_tab.agenda_tree
                if tab_id == "agenda"
                else app.trash_tab.trash_tree
            )
            await pilot.press("space")

            assert tree.marks

            await pilot.press("escape")
            await settle(pilot)

            assert not tree.marks
            assert exits == []

            await pilot.press("escape")

            assert exits == [1]

        run_pilot(app, scenario)

    def test_closes_a_popup_without_quitting(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = make_app()
        exits = record_exits(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            await pilot.press("escape")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert exits == []

        run_pilot(app, scenario)


class TestEnterAndClick:
    def test_enter_on_a_task_edits_without_collapsing(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            node = app.tasks_tab.task_tree.root.children[0]

            await pilot.press("enter")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert node.is_expanded

        run_pilot(app, scenario)

    def test_enter_on_an_agenda_task_edits_it(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab("agenda")
            await settle(pilot)

            await pilot.press("enter")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert active_tab(app) == "agenda"

        run_pilot(app, scenario)

    def test_enter_on_a_list_header_toggles_it(self, taskli_env):
        seed_work(taskli_env)
        sub = TaskliList(name="work.sub")
        add_item(sub, "inside", item_id="3")
        save_list(taskli_env, sub)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            header = tree.root.children[-1]
            tree.move_cursor(header)

            await pilot.press("enter")

            assert header.is_collapsed
            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_a_click_only_moves_the_cursor(self, taskli_env):
        seed_work(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            # the second row, well right of its arrow.
            await pilot.click("#task-tree", offset=(12, 1))
            await settle(pilot)

            assert tree.cursor_row().item.id == "1.1"
            assert app.screen is app.screen_stack[0]
            assert tree.root.children[0].is_expanded

        run_pilot(app, scenario)
