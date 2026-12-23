from datetime import datetime
from functools import partial

import pytest
from textual.widgets import Input, Static, TabbedContent

from taskli.cli.parser import build_parser, saved_view_spec
from taskli.commands.add import add
from taskli.commands.saved_views import save_view
from taskli.commands.status import batch_actions
from taskli.models.attributes import Priority
from taskli.models.config import Config
from taskli.models.lists import TaskliList
from taskli.models.query import Filter
from taskli.storage.lists import load_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.details import Details
from taskli.tui.forms import ItemForm
from taskli.tui.sidebar import Target
from taskli.tui.state import ViewSpec
from taskli.tui.style import item_label
from taskli.tui.task_tree import TaskTree
from utils import (
    add_item,
    add_subtask,
    cell_texts,
    priority_criterion,
    record_toasts,
    run_pilot,
    settle,
    wait_for,
)

VIEWS = {
    "home-view": ViewSpec("list", list_name="home", include_descendants=True),
    "everything": ViewSpec("all"),
    "high": ViewSpec(
        "list",
        list_name="work",
        item_filter=Filter((priority_criterion(Priority.HIGH),)),
        include_descendants=True,
    ),
    "soon": ViewSpec("agenda", window="week"),
    "search": ViewSpec("find", text="milk"),
}


def resolve(name: str) -> ViewSpec:
    return VIEWS[name]


def seed_lists(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "alpha", priority=Priority.HIGH)
    add_item(work, "beta").mark_done()
    save_list(storage_dir, work)

    meetings = TaskliList(name="work.meetings")
    add_item(meetings, "standup", item_id="3")
    save_list(storage_dir, meetings)

    home = TaskliList(name="home")
    add_item(home, "milk", item_id="4")
    save_list(storage_dir, home)


def make_app(initial: str | None = "work") -> TaskliApp:
    return TaskliApp(initial, resolve)


def texts(tree: TaskTree) -> list[str]:
    return tree.labels(nested=False)


class TestLayout:
    def test_opens_the_given_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()

            assert app.tasks_tab.tree_pane.border_title == "home"
            assert "milk" in texts(app.tasks_tab.task_tree)[0]

        run_pilot(app, scenario)

    def test_opens_the_default_list_without_one(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app(None)

        async def scenario(pilot):
            await pilot.pause()

            assert app.tasks_tab.tree_pane.border_title == "inbox"
            assert texts(app.tasks_tab.task_tree) == ["+ Add task"]

        run_pilot(app, scenario)


class TestSidebar:
    def test_nests_lists_and_lists_views_below(self, taskli_env):
        seed_lists(taskli_env)
        save_view("focus", "-p high")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            root = app.tasks_tab.sidebar.root
            names = [str(node.label) for node in root.children]
            work = root.children[1]

            listed = [name for name in names if "views" not in name]
            assert listed == ["home", "work", "@focus", "+ New list"]
            assert [str(c.label) for c in work.children] == ["meetings"]

        run_pilot(app, scenario)

    def test_shift_arrows_collapse_and_expand_a_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            sidebar = app.tasks_tab.sidebar
            sidebar.focus()
            work = sidebar.root.children[1]

            await pilot.press("shift+left")
            assert work.is_collapsed

            await pilot.press("shift+right")
            assert work.is_expanded

            await pilot.press("j", "shift+left")
            await pilot.pause()
            assert sidebar.selected_target() == Target("list", "work")

        run_pilot(app, scenario)

    def test_selects_the_open_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work.meetings")

        async def scenario(pilot):
            await pilot.pause()

            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "work.meetings"
            )

        run_pilot(app, scenario)


class TestListSelection:
    def test_a_parent_shows_its_items_then_its_sublists(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree
            names = texts(tree)
            sublist = tree.root.children[-1]

            assert "alpha" in names[0]
            assert "beta" in names[1]
            assert names[3] == "work.meetings"
            assert "standup" in str(sublist.children[0].label)

        run_pilot(app, scenario)

    def test_a_sublist_narrows_to_that_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.select_target(
                Target("list", "work.meetings")
            )
            await wait_for(
                pilot,
                lambda: app.tasks_tab.tree_pane.border_title
                == "work.meetings",
            )

            names = texts(app.tasks_tab.task_tree)
            assert len(names) == 2
            assert "standup" in names[0]
            assert app.tasks_tab.tree_pane.border_title == "work.meetings"

        run_pilot(app, scenario)

    def test_moving_the_sidebar_cursor_opens_the_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            await pilot.press("k")
            await wait_for(
                pilot,
                lambda: app.tasks_tab.tree_pane.border_title == "home",
            )

            assert app.tasks_tab.tree_pane.border_title == "home"

        run_pilot(app, scenario)

    def test_quick_moves_open_the_list_once(self, taskli_env, monkeypatch):
        seed_lists(taskli_env)
        app = make_app("work")
        opened: list[str] = []

        async def scenario(pilot):
            await settle(pilot)
            tab = app.tasks_tab
            tab.HIGHLIGHT_DELAY = 0.5
            open_list = tab.open_list

            def spy(name: str) -> None:
                opened.append(name)
                open_list(name)

            monkeypatch.setattr(tab, "open_list", spy)
            tab.sidebar.focus()

            await pilot.press("k", "j", "k")
            await wait_for(pilot, lambda: bool(opened))
            await pilot.pause(0.8)

            assert opened == ["home"]
            assert tab.spec.list_name == "home"

        run_pilot(app, scenario)

    def test_enter_opens_the_list_without_waiting(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            tab = app.tasks_tab
            tab.HIGHLIGHT_DELAY = 3600.0
            tab.sidebar.focus()

            await pilot.press("k", "enter")
            await settle(pilot)

            assert tab.spec.list_name == "home"
            assert tab.tree_pane.border_title == "home"

        run_pilot(app, scenario)

    def test_enter_on_a_list_moves_to_the_tasks(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            await pilot.press("enter")
            await pilot.pause()

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)


class TestColumns:
    def test_each_row_has_its_priority_and_due(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "alpha", due_date=datetime(2000, 1, 1))
        add_item(work, "beta", priority=Priority.HIGH).mark_done()
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            rows = app.tasks_tab.task_tree.root.children

            assert [cell_texts(row.after) for row in rows] == [
                ["medium", "2000-01-01"],
                ["high", ""],
                [],
            ]

        run_pilot(app, scenario)

    # with enough rows the tree gets a scrollbar.
    @pytest.mark.parametrize("count", [1, 60])
    def test_the_header_lines_up_with_the_rows(self, taskli_env, count):
        work = TaskliList(name="work")
        for _ in range(count):
            add_item(
                work,
                "alpha",
                priority=Priority.HIGH,
                due_date=datetime(2000, 1, 1),
            )
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            pane = app.tasks_tab.tree_pane
            header = pane.query_one(".tree-header", Static).render_line(0).text
            row = app.tasks_tab.task_tree.render_line(0).text

            assert header.index("Task") == 0
            assert header.index("Priority") == row.index("high")
            assert header.index("Due") == row.index("2000-01-01")

        run_pilot(app, scenario)


class TestItemLabel:
    def test_shows_flags_tags_and_start(self):
        item = add_item(
            TaskliList(name="x"),
            "write",
            priority=Priority.LOW,
            tags=["a", "b"],
            description="notes",
            recurrence="week",
            due_date=datetime(2000, 1, 1),
            start_date=datetime(2099, 1, 1),
        )

        label = item_label(item).plain

        assert label == "☐ 1. write ¶ ↻ #a #b (starts 2099-01-01)"

    def test_leaves_out_tags_that_do_not_fit(self):
        item = add_item(
            TaskliList(name="x"), "write", tags=["a-long-tag-name-here"] * 2
        )

        assert "#" not in item_label(item).plain

    def test_a_subtask_row_has_only_the_marker_id_and_text(self):
        item = add_item(TaskliList(name="x"), "write", priority=Priority.HIGH)

        assert item_label(item, detail=False).plain == "☐ 1. write"


class TestDoneItems:
    def test_h_hides_and_shows_done_items(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            await pilot.press("H")
            assert not any("beta" in text for text in texts(tree))

            await pilot.press("H")
            assert any("beta" in text for text in texts(tree))

        run_pilot(app, scenario)


class TestPlanned:
    @pytest.fixture
    def planned_env(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "now")
        add_item(work, "later", start_date=datetime(2099, 1, 1))
        save_list(taskli_env, work)

        return taskli_env

    def test_a_future_start_is_hidden_and_counted(self, planned_env):
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            footer = app.tasks_tab.query_one("#task-footer", Static)

            assert len(texts(app.tasks_tab.task_tree)) == 2
            assert "1 hidden" in str(footer.content)

        run_pilot(app, scenario)

    def test_p_shows_the_planned_tasks(self, planned_env):
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("P")
            await settle(pilot)
            footer = app.tasks_tab.query_one("#task-footer", Static)

            assert "later" in texts(app.tasks_tab.task_tree)[0]
            assert "hidden" not in str(footer.content)

            await pilot.press("P")
            await settle(pilot)

            assert "now" in texts(app.tasks_tab.task_tree)[0]

        run_pilot(app, scenario)


class TestSavedViews:
    @pytest.fixture
    def views_env(self, taskli_env):
        seed_lists(taskli_env)
        for name in VIEWS:
            save_view(name, "x")

        return taskli_env

    def open_view(self, app: TaskliApp, name: str):
        async def scenario(pilot):
            await settle(pilot)
            sidebar = app.tasks_tab.sidebar
            sidebar.focus()
            sidebar.select_target(Target("view", name))
            await pilot.press("enter")
            await settle(pilot)

        return scenario

    def test_a_list_view_fills_the_task_pane(self, views_env):
        app = make_app("work")
        opened = self.open_view(app, "home-view")

        async def scenario(pilot):
            await opened(pilot)

            assert app.tasks_tab.tree_pane.border_title == "home"
            assert "milk" in texts(app.tasks_tab.task_tree)[0]
            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_a_filtered_list_view_keeps_its_filter(self, views_env):
        app = make_app("home")
        opened = self.open_view(app, "high")

        async def scenario(pilot):
            await opened(pilot)
            names = texts(app.tasks_tab.task_tree)

            assert len(names) == 2
            assert "alpha" in names[0]

        run_pilot(app, scenario)

    def test_an_all_view_groups_by_list(self, views_env):
        app = make_app("work")
        opened = self.open_view(app, "everything")

        async def scenario(pilot):
            await opened(pilot)

            assert app.tasks_tab.tree_pane.border_title == "all lists"
            assert texts(app.tasks_tab.task_tree) == [
                "home",
                "work",
                "work.meetings",
            ]

        run_pilot(app, scenario)

    def test_an_agenda_view_switches_tabs(self, views_env):
        app = make_app("work")
        opened = self.open_view(app, "soon")

        async def scenario(pilot):
            await opened(pilot)

            assert app.query_one(TabbedContent).active == "agenda"
            assert app.agenda_tab.window == "week"

        run_pilot(app, scenario)

    def test_a_find_view_opens_the_search_page(self, views_env):
        app = make_app("work")
        opened = self.open_view(app, "search")

        async def scenario(pilot):
            await opened(pilot)

            field = app.search_tab.query_field
            row = app.search_tab.results.cursor_row()
            assert app.query_one(TabbedContent).active == "search"
            assert field.has_focus
            assert field.selected_text == "milk"
            assert row is not None and row.item is not None
            assert row.item.text == "milk"

        run_pilot(app, scenario)


class TestUnsupportedSavedView:
    def test_the_real_resolver_shows_an_error_toast(
        self, taskli_env, monkeypatch
    ):
        seed_lists(taskli_env)
        save_view("bad", "--trash")
        resolver = partial(saved_view_spec, build_parser(), config=Config())
        app = TaskliApp("work", resolver)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            sidebar = app.tasks_tab.sidebar
            sidebar.focus()
            sidebar.select_target(Target("view", "bad"))
            await pilot.press("enter")
            await settle(pilot)

            assert [severity for _, severity in toasts] == ["error"]
            assert "saved view 'bad'" in toasts[0][0]
            assert app.is_running

        run_pilot(app, scenario)


class TestMarks:
    def test_space_marks_and_unmarks_the_cursor_row(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            await pilot.press("space")
            assert tree.marks == {("work", "1")}
            assert str(tree.root.children[0].label).startswith("✓ ")

            await pilot.press("space")
            assert tree.marks == set()
            assert not str(tree.root.children[0].label).startswith("✓ ")

        run_pilot(app, scenario)

    def test_marked_or_cursor_prefers_the_marks(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            assert tree.marked_or_cursor() == [("work", "1", "alpha")]

            await pilot.press("space", "j", "j", "j", "j", "space")

            assert tree.marked_or_cursor() == [
                ("work", "1", "alpha"),
                ("work.meetings", "3", "standup"),
            ]

        run_pilot(app, scenario)

    def test_h_drops_the_marks_of_hidden_done_tasks(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            await pilot.press("j", "space")

            assert tree.marks == {("work", "2")}

            await pilot.press("H")
            await settle(pilot)

            assert tree.marks == set()
            assert not any(label.startswith("✓") for label in tree.labels())

        run_pilot(app, scenario)

    def test_a_mark_is_dropped_when_its_task_is_finished_and_hidden(
        self, taskli_env
    ):
        work = TaskliList(name="work")
        add_item(work, "alpha")
        add_item(work, "beta")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            await pilot.press("j", "space", "H")
            await settle(pilot)

            assert tree.marks == {("work", "2")}

            batch_actions("work", done=["2"])
            app.poll()
            await settle(pilot)

            assert tree.marks == set()
            labels = tree.labels()
            assert all(label.startswith(("☐", "+")) for label in labels)

            await pilot.press("d")
            await settle(pilot)

            items = load_list(taskli_env, "work").items
            assert [item.done for item in items] == [True, True]

        run_pilot(app, scenario)

    def test_a_header_cannot_be_marked(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            await pilot.press("j", "j", "j", "space")

            assert tree.marks == set()
            assert tree.marked_or_cursor() == []

        run_pilot(app, scenario)


class TestAddRows:
    def test_follow_each_list_and_each_shown_parent(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        add_item(work, "leaf", item_id="2")
        save_list(taskli_env, work)
        save_list(taskli_env, TaskliList(name="work.meetings"))
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            labels = app.tasks_tab.task_tree.labels()

            assert [label.split()[-1] for label in labels] == [
                "parent",
                "child",
                "subtask",
                "leaf",
                "task",
                "work.meetings",
                "task",
            ]

        run_pilot(app, scenario)

    def test_hidden_subtasks_leave_no_add_row(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child").mark_done()
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            await pilot.press("H")
            await settle(pilot)

            assert "+ Add subtask" not in tree.labels()
            assert not tree.root.children[0].allow_expand

        run_pilot(app, scenario)

    def test_the_details_show_no_task(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await settle(pilot)
            fields = app.tasks_tab.details.query(Static).first()

            await pilot.press("j")
            await settle(pilot)

            assert "no task selected" in str(fields.content)

        run_pilot(app, scenario)

    def test_keeps_the_cursor_when_rows_arrive_above(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j")

            add("home", ["bread"], {})
            app.poll()
            await settle(pilot)
            row = app.tasks_tab.task_tree.cursor_row()

            assert row is not None
            assert row.add_under == ""

        run_pilot(app, scenario)


class TestCursor:
    def test_the_details_follow_the_cursor(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            fields = app.tasks_tab.details.query(Static).first()

            assert "alpha" in str(fields.content)

            await pilot.press("j")
            await pilot.pause()

            assert "beta" in str(fields.content)

        run_pilot(app, scenario)

    def test_shift_arrows_collapse_and_expand(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            node = app.tasks_tab.task_tree.root.children[0]

            await pilot.press("shift+left")
            assert node.is_collapsed

            await pilot.press("shift+right")
            assert node.is_expanded

        run_pilot(app, scenario)

    def test_shift_left_on_a_subtask_goes_to_its_parent(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            await pilot.press("j", "shift+left")

            assert tree.cursor_row().item.id == "1"

        run_pilot(app, scenario)

    def test_collapsed_tasks_stay_collapsed_after_a_reload(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("shift+left")
            await settle(pilot)
            app.tasks_tab.reload()
            await settle(pilot)

            assert app.tasks_tab.task_tree.root.children[0].is_collapsed

        run_pilot(app, scenario)


class TestSubtasks:
    @pytest.fixture
    def parent_env(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "first")
        add_subtask(work, "1", "second")
        save_list(taskli_env, work)

        return taskli_env

    def test_the_details_pane_moves_through_subtasks(self, parent_env):
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            details = app.tasks_tab.details
            details.focus()

            assert details.highlighted_subtask() == "1.1"

            await pilot.press("down")
            assert details.highlighted_subtask() == "1.2"

            await pilot.press("j")
            assert details.highlighted_subtask() is None

            await pilot.press("k", "up")
            assert details.highlighted_subtask() == "1.1"

        run_pilot(app, scenario)

    def test_enter_on_a_subtask_moves_the_tree_cursor_to_it(self, parent_env):
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()

            await pilot.press("down", "enter")
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            assert tree.cursor_row().item.id == "1.2"
            assert tree.has_focus

        run_pilot(app, scenario)

    def test_enter_on_the_add_row_opens_the_form_under_the_task(
        self, parent_env
    ):
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()

            await pilot.press("down", "down", "enter")
            await pilot.pause()

            assert isinstance(app.screen, ItemForm)
            assert app.screen.query_one("#under", Input).value == "1"

        run_pilot(app, scenario)


class TestReload:
    def test_a_new_item_shows_without_moving_the_cursor(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree
            await pilot.press("j")

            add("work", ["gamma"], {})
            app.poll()
            await settle(pilot)

            assert any("gamma" in text for text in texts(tree))
            assert tree.cursor_row().item.id == "2"

        run_pilot(app, scenario)

    def test_a_mark_survives_an_unrelated_change(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree
            await pilot.press("space")

            add("work", ["gamma"], {})
            app.poll()
            await settle(pilot)

            assert tree.marks == {("work", "1")}
            assert tree.labels(nested=False)[0].startswith("✓ ")

        run_pilot(app, scenario)

    def test_the_details_are_shown_once(self, taskli_env, monkeypatch):
        seed_lists(taskli_env)
        app = make_app("work")
        shown: list[tuple[str, str | None]] = []
        show = Details.show

        def counted(self, list_name, item, *args, **kwargs):
            shown.append((list_name, item.id if item else None))
            show(self, list_name, item, *args, **kwargs)

        async def scenario(pilot):
            await settle(pilot)
            monkeypatch.setattr(Details, "show", counted)

            app.tasks_tab.reload()
            await settle(pilot)
            row = app.tasks_tab.task_tree.cursor_row()
            assert row is not None
            assert row.item is not None

            assert shown == [(row.list_name, row.item.id)]

        run_pilot(app, scenario)

    def test_a_reload_schedules_no_list_to_open(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            tab = app.tasks_tab
            tab.HIGHLIGHT_DELAY = 30.0

            tab.reload()
            await settle(pilot)

            assert tab._pending_open is None

        run_pilot(app, scenario)

    def test_a_new_list_shows_in_the_sidebar(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()

            add("garden", ["weeds"], {})
            app.poll()
            await pilot.pause()
            names = [str(n.label) for n in app.tasks_tab.sidebar.root.children]

            assert "garden" in names
            assert app.tasks_tab.tree_pane.border_title == "work"

        run_pilot(app, scenario)

    def test_the_sidebar_keeps_its_cursor(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work.meetings")

        async def scenario(pilot):
            await pilot.pause()

            add("garden", ["weeds"], {})
            app.poll()
            await pilot.pause()

            assert app.tasks_tab.sidebar.selected_target() == Target(
                "list", "work.meetings"
            )

        run_pilot(app, scenario)

    def test_a_deleted_list_shows_an_error(self, taskli_env, monkeypatch):
        seed_lists(taskli_env)
        app = make_app("home")
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()

            (taskli_env / "home.json").unlink()
            app.poll()
            await pilot.pause()

            assert [severity for _, severity in toasts] == ["error"]

        run_pilot(app, scenario)

    def test_a_missing_list_shows_an_error_on_open(
        self, taskli_env, monkeypatch
    ):
        seed_lists(taskli_env)
        app = make_app("nowhere")
        app.POLL_SECONDS = 3600.0
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()

            assert [severity for _, severity in toasts] == ["error"]

        run_pilot(app, scenario)
