from datetime import datetime
from functools import partial

import pytest
from textual.widgets import Input, Static, TabbedContent

from taskli.cli.parser import build_parser, saved_view_spec
from taskli.commands.add import add
from taskli.commands.edit import edit
from taskli.commands.saved_views import save_view
from taskli.commands.status import batch_actions
from taskli.exceptions import TaskliError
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
    def test_composes_three_panes(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tab = app.tasks_tab

            assert tab.sidebar.region.width == 24
            assert tab.task_tree.region.x >= tab.sidebar.region.right
            assert tab.task_tree.region.width > 24
            assert tab.task_tree.has_focus

        run_pilot(app, scenario)

    @pytest.mark.parametrize("tab_id", ["tasks", "agenda", "trash"])
    def test_details_sit_below_the_tree(self, taskli_env, tab_id):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.action_show_tab(tab_id)
            await settle(pilot)
            tab = {
                "tasks": app.tasks_tab,
                "agenda": app.agenda_tab,
                "trash": app.trash_tab,
            }[tab_id]
            tree, details = tab.main_pane.region, tab.details.region

            assert details.y >= tree.bottom
            assert details.x == tree.x
            assert details.width == tree.width

        run_pilot(app, scenario)

    def test_both_panes_have_room_in_a_small_terminal(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            tab = app.tasks_tab

            assert tab.task_tree.content_region.height >= 9
            assert tab.details.content_region.height >= 5

        run_pilot(app, scenario, size=(80, 24))

    def test_zoomed_details_fill_the_screen(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            await pilot.press("right", "z")
            await settle(pilot)

            assert app.tasks_tab.details.region.height > 30

        run_pilot(app, scenario)

    def test_opens_the_given_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("home")

        async def scenario(pilot):
            await pilot.pause()

            assert app.tasks_tab.task_tree.border_title == "home"
            assert "milk" in texts(app.tasks_tab.task_tree)[0]

        run_pilot(app, scenario)

    def test_opens_the_default_list_without_one(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app(None)

        async def scenario(pilot):
            await pilot.pause()

            assert app.tasks_tab.task_tree.border_title == "inbox"
            assert texts(app.tasks_tab.task_tree) == []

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

            assert names == ["home", "work", "─ views ─", "@focus"]
            assert [str(c.label) for c in work.children] == ["meetings"]

        run_pilot(app, scenario)

    def test_h_and_l_collapse_and_expand_a_list(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            sidebar = app.tasks_tab.sidebar
            sidebar.focus()
            work = sidebar.root.children[1]

            await pilot.press("h")
            assert work.is_collapsed

            await pilot.press("l")
            assert work.is_expanded

            await pilot.press("j", "h")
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
            assert names[2] == "work.meetings"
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
                lambda: app.tasks_tab.task_tree.border_title
                == "work.meetings",
            )

            names = texts(app.tasks_tab.task_tree)
            assert len(names) == 1
            assert "standup" in names[0]
            assert app.tasks_tab.task_tree.border_title == "work.meetings"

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
                lambda: app.tasks_tab.task_tree.border_title == "home",
            )

            assert app.tasks_tab.task_tree.border_title == "home"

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
            assert tab.task_tree.border_title == "home"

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


class TestItemLabel:
    def test_done_items_are_dimmed(self):
        item = add_item(TaskliList(name="x"), "finished")
        item.mark_done()

        styles = [str(span.style) for span in item_label(item).spans]

        assert any("strike" in style for style in styles)

    def test_shows_flags_priority_due_tags_and_start(self):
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

        assert label == (
            "☐ 1. write ¶ ↻ !low 2000-01-01 #a #b (starts 2099-01-01)"
        )

    def test_a_done_item_keeps_its_due_date_dim(self):
        item = add_item(
            TaskliList(name="x"), "write", due_date=datetime(2000, 1, 1)
        )
        item.mark_done()

        label = item_label(item)

        assert "2000-01-01" in label.plain
        assert not any(str(span.style) == "red" for span in label.spans)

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

            assert len(texts(app.tasks_tab.task_tree)) == 1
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

            assert app.tasks_tab.task_tree.border_title == "home"
            assert "milk" in texts(app.tasks_tab.task_tree)[0]
            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_a_filtered_list_view_keeps_its_filter(self, views_env):
        app = make_app("home")
        opened = self.open_view(app, "high")

        async def scenario(pilot):
            await opened(pilot)
            names = texts(app.tasks_tab.task_tree)

            assert len(names) == 1
            assert "alpha" in names[0]

        run_pilot(app, scenario)

    def test_an_all_view_groups_by_list(self, views_env):
        app = make_app("work")
        opened = self.open_view(app, "everything")

        async def scenario(pilot):
            await opened(pilot)

            assert app.tasks_tab.task_tree.border_title == "all lists"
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

    def test_a_find_view_shows_a_toast(self, views_env, monkeypatch):
        app = make_app("work")
        toasts = record_toasts(monkeypatch, app)
        opened = self.open_view(app, "search")

        async def scenario(pilot):
            await opened(pilot)

            assert [severity for _, severity in toasts] == ["warning"]
            assert "isn't available" in toasts[0][0]
            assert app.query_one(TabbedContent).active == "tasks"

        run_pilot(app, scenario)

    def test_an_unknown_view_shows_an_error(self, views_env, monkeypatch):
        def fail(name: str) -> ViewSpec:
            raise TaskliError("no saved view 'x'.")

        app = TaskliApp("work", fail)
        toasts = record_toasts(monkeypatch, app)
        opened = self.open_view(app, "soon")

        async def scenario(pilot):
            await opened(pilot)

            assert toasts == [("no saved view 'x'.", "error")]

        run_pilot(app, scenario)


class TestUnsupportedSavedView:
    @pytest.mark.parametrize("flags", ["--trash", "--no-such-flag", "@other"])
    def test_the_real_resolver_shows_an_error_toast(
        self, taskli_env, monkeypatch, flags
    ):
        seed_lists(taskli_env)
        save_view("bad", flags)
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

            await pilot.press("space", "j", "j", "j", "space")

            assert tree.marked_or_cursor() == [
                ("work", "1", "alpha"),
                ("work.meetings", "3", "standup"),
            ]

        run_pilot(app, scenario)

    def test_a_mark_under_a_collapsed_parent_still_counts(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            await pilot.press("j", "space", "k", "h")
            await settle(pilot)

            assert tree.root.children[0].is_collapsed
            assert tree.marked_or_cursor() == [("work", "1.1", "child")]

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
            assert all(label.startswith("☐") for label in tree.labels())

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

            await pilot.press("j", "j", "space")

            assert tree.marks == set()
            assert tree.marked_or_cursor() == []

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

    def test_h_collapses_and_l_expands(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            node = app.tasks_tab.task_tree.root.children[0]

            await pilot.press("h")
            assert node.is_collapsed

            await pilot.press("l")
            assert node.is_expanded

        run_pilot(app, scenario)

    def test_h_on_a_subtask_goes_to_its_parent(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree

            await pilot.press("j", "h")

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
            await pilot.press("h")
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

    def test_the_cursor_follows_its_task_when_one_is_added_above(
        self, taskli_env
    ):
        work = TaskliList(name="work")
        add_item(work, "alpha", item_id="5")
        add_item(work, "beta", item_id="6")
        save_list(taskli_env, work)
        app = make_app("work")

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree
            await pilot.press("j")

            work_again = TaskliList(name="work")
            add_item(work_again, "first", item_id="1")
            add_item(work_again, "alpha", item_id="5")
            add_item(work_again, "beta", item_id="6")
            save_list(taskli_env, work_again)
            app.poll()
            await settle(pilot)

            assert tree.cursor_row().item.id == "6"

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

    def test_a_mark_is_dropped_when_its_task_is_removed(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("space")

            batch_actions("work", remove=["1"])
            app.poll()
            await settle(pilot)

            assert app.tasks_tab.task_tree.marks == set()

        run_pilot(app, scenario)

    def test_a_mark_is_dropped_when_its_text_changes(self, taskli_env):
        seed_lists(taskli_env)
        app = make_app("work")

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("space")

            edit("work", ["1"], {"text": "changed"})
            app.poll()
            await settle(pilot)

            assert app.tasks_tab.task_tree.marks == set()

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
            assert app.tasks_tab.task_tree.border_title == "work"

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
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()

            assert [severity for _, severity in toasts] == ["error"]

        run_pilot(app, scenario)
