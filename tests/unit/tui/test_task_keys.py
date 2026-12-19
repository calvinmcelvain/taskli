from datetime import datetime

import pytest
from textual.widgets import Input, Select, TextArea

from taskli.exceptions import TaskliError
from taskli.models.attributes import Priority
from taskli.models.config import Config
from taskli.models.lists import TaskliList
from taskli.storage.config import save_config
from taskli.storage.lists import load_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ItemForm, ListPicker
from taskli.tui.state import ViewSpec
from utils import (
    add_item,
    add_subtask,
    create_list,
    item_texts,
    record_toasts,
    resolve,
    run_pilot,
    save_items,
    settle,
    trashed_texts,
)


def make_app(initial: str | None = "work") -> TaskliApp:
    return TaskliApp(initial, resolve)


def seed_parent(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "parent")
    add_subtask(work, "1", "first")
    add_subtask(work, "1", "second")
    save_list(storage_dir, work)


def use_manual_sort(storage_dir) -> None:
    save_config(storage_dir, Config(default_sort="manual"))


def work_items(storage_dir):
    return load_list(storage_dir, "work").items


def statuses(storage_dir) -> list[str]:
    return [item.status.label for item in work_items(storage_dir)]


def current_id(app: TaskliApp) -> str:
    row = app.tasks_tab.task_tree.cursor_row()
    assert row is not None
    assert row.item is not None

    return row.item.id


async def fill_form(pilot, text: str) -> None:
    """Type into the focused field of an open form, then save."""

    await settle(pilot)
    await pilot.press(*text)
    await pilot.press("ctrl+s")
    await settle(pilot)


class TestStatusKeys:
    def test_d_marks_the_cursor_task_done(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause()

            assert [i.done for i in work_items(taskli_env)] == [True, False]
            assert current_id(app) == "1"

        run_pilot(app, scenario)

    def test_i_marks_the_cursor_task_in_progress(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("i")

            labels = [i.status.label for i in work_items(taskli_env)]
            assert labels == ["in_progress", "todo"]

        run_pilot(app, scenario)

    def test_u_marks_a_done_task_not_done(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "finished").mark_done()
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("u")

            assert not work_items(taskli_env)[0].done

        run_pilot(app, scenario)

    def test_r_removes_the_cursor_task_to_the_trash(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("r")
            await pilot.pause()

            assert item_texts(taskli_env, "work") == ["task 2"]
            assert trashed_texts() == ["task 1"]
            assert current_id(app) == "2"

        run_pilot(app, scenario)

    def test_r_on_the_last_task_moves_up_past_the_add_row(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j", "r")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == ["task 1"]
            assert current_id(app) == "1"

        run_pilot(app, scenario)

    def test_r_on_the_only_task_leaves_the_cursor_on_the_add_row(
        self, taskli_env
    ):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("r")
            await settle(pilot)

            row = app.tasks_tab.task_tree.cursor_row()
            assert row is not None
            assert row.add_under == ""

        run_pilot(app, scenario)

    def test_d_reaches_a_mark_under_a_collapsed_parent(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j", "space", "k", "shift+left")
            await settle(pilot)

            await pilot.press("d")
            await settle(pilot)

            [parent] = work_items(taskli_env)
            assert not parent.done
            assert [c.done for c in parent.children] == [True, False]

        run_pilot(app, scenario)

    def test_an_empty_pane_does_nothing(self, taskli_env):
        create_list(taskli_env, "work")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("d", "e", "m", ">")

            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)

    def test_the_sidebar_ignores_task_keys(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            await pilot.pause()
            await pilot.press("d", "r")

            assert not work_items(taskli_env)[0].done
            assert trashed_texts() == []

        run_pilot(app, scenario)


class TestAddKeys:
    def test_a_adds_a_task_and_selects_it(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("a")
            await fill_form(pilot, "fresh")

            assert item_texts(taskli_env, "work") == ["task 1", "fresh"]
            assert current_id(app) == "2"

        run_pilot(app, scenario)

    def test_a_on_a_subtask_adds_a_sibling(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("j", "a")
            await pilot.pause()

            assert app.screen.query_one("#under", Input).value == "1"

            await fill_form(pilot, "third")

            children = work_items(taskli_env)[0].children
            assert [c.text for c in children] == ["first", "second", "third"]

        run_pilot(app, scenario)

    def test_a_after_the_cursor_with_manual_sort(self, taskli_env):
        use_manual_sort(taskli_env)
        save_items(taskli_env, "work", "1", "2", "3")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("a")
            await fill_form(pilot, "between")

            assert item_texts(taskli_env, "work") == [
                "task 1",
                "between",
                "task 2",
                "task 3",
            ]

        run_pilot(app, scenario)

    def test_a_on_a_list_header_adds_to_that_list(self, taskli_env):
        save_items(taskli_env, "work", "1")
        save_items(taskli_env, "work.meetings", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("j", "j", "a")
            await fill_form(pilot, "agenda")

            assert item_texts(taskli_env, "work.meetings") == [
                "task 2",
                "agenda",
            ]

        run_pilot(app, scenario)

    def test_a_on_an_empty_pane_adds_to_the_open_list(self, taskli_env):
        create_list(taskli_env, "work")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("a")
            await fill_form(pilot, "first")

            assert item_texts(taskli_env, "work") == ["first"]

        run_pilot(app, scenario)

    @pytest.mark.parametrize("key", ["enter", "a"])
    def test_the_add_subtask_row_adds_under_its_task(self, taskli_env, key):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j", "j", "j", key)
            await settle(pilot)

            assert app.screen.query_one("#under", Input).value == "1"

            await fill_form(pilot, "third")

            children = work_items(taskli_env)[0].children
            assert [c.text for c in children] == ["first", "second", "third"]
            assert current_id(app) == "1.3"

        run_pilot(app, scenario)

    def test_the_add_task_row_ignores_the_cursor_position(self, taskli_env):
        use_manual_sort(taskli_env)
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j", "j", "enter")
            await settle(pilot)

            assert app.screen.query_one("#under", Input).value == ""

            await fill_form(pilot, "last")

            assert item_texts(taskli_env, "work") == [
                "task 1",
                "task 2",
                "last",
            ]

        run_pilot(app, scenario)

    def test_a_click_on_an_add_row_opens_the_form(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            # the second row.
            await pilot.click("#task-tree", offset=(8, 1))
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert app.screen.query_one("#under", Input).value == ""

        run_pilot(app, scenario)

    def test_the_task_keys_do_nothing_on_an_add_row(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j", "space", "d", "r", "e", "m", ">", "<")
            await pilot.press("shift+up")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert app.tasks_tab.task_tree.marks == set()
            assert statuses(taskli_env) == ["todo"]
            assert trashed_texts() == []

        run_pilot(app, scenario)

    def test_a_with_unreadable_parents_opens_no_form(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1")
        app = make_app()

        def fail():
            raise TaskliError("can't read")

        monkeypatch.setattr("taskli.tui.tasks.open_items", fail)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            assert toasts == [("can't read", "error")]
            assert len(app.screen_stack) == 1

        run_pilot(app, scenario)


class TestEditKey:
    def test_e_fills_the_form_from_the_task(self, taskli_env):
        work = TaskliList(name="work")
        add_item(
            work,
            "write",
            priority=Priority.HIGH,
            tags=["a", "b"],
            description="notes",
            recurrence="week",
            due_date=datetime(2030, 1, 2),
            start_date=datetime(2020, 12, 1),
        )
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            form = app.screen

            assert form.query_one("#text", Input).value == "write"
            assert form.query_one("#priority", Select).value == "high"
            assert form.query_one("#due", Input).value == "01-02-2030"
            assert form.query_one("#start", Input).value == "12-01-2020"
            assert form.query_one("#tag", Input).value == "a, b"
            assert form.query_one("#every", Input).value == "week"
            assert form.query_one("#description", TextArea).text == "notes"
            assert form.query_one("#under", Input).value == ""

        run_pilot(app, scenario)

    def test_e_changes_the_text_and_priority(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            form = app.screen
            form.query_one("#text", Input).value = "renamed"
            form.query_one("#priority", Select).value = "high"
            await pilot.press("ctrl+s")
            await pilot.pause()

            item = work_items(taskli_env)[0]
            assert item.text == "renamed"
            assert item.priority is Priority.HIGH
            assert current_id(app) == "1"

        run_pilot(app, scenario)

    def test_e_with_a_new_under_changes_the_parent(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("j", "e")
            await pilot.pause()
            app.screen.query_one("#under", Input).value = "1"
            await pilot.press("ctrl+s")
            await pilot.pause()

            items = work_items(taskli_env)
            assert [i.id for i in items] == ["1"]
            assert items[0].children[0].text == "task 2"
            assert current_id(app) == "1.1"

        run_pilot(app, scenario)

    def test_e_edits_only_the_cursor_row_with_marks(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("space", "j", "space", "e")
            await pilot.pause()

            assert app.screen.query_one("#text", Input).value == "task 2"

        run_pilot(app, scenario)

    def test_e_with_unreadable_parents_opens_no_form(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1")
        app = make_app()

        def fail():
            raise TaskliError("can't read")

        monkeypatch.setattr("taskli.tui.keys.open_items", fail)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("e")
            await settle(pilot)

            assert toasts == [("can't read", "error")]
            assert len(app.screen_stack) == 1

        run_pilot(app, scenario)


class TestMoveKey:
    def test_m_moves_the_cursor_task_to_the_picked_list(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        create_list(taskli_env, "home")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("m")
            await settle(pilot)

            assert isinstance(app.screen, ListPicker)

            await pilot.press(*"home")
            await pilot.press("enter")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == ["task 2"]
            assert item_texts(taskli_env, "home") == ["task 1"]

        run_pilot(app, scenario)

    def test_m_cancelled_moves_nothing(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("m", "escape")
            await pilot.pause()

            assert item_texts(taskli_env, "work") == ["task 1"]

        run_pilot(app, scenario)

    def test_m_groups_marked_tasks_by_their_list(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1")
        save_items(taskli_env, "home", "5")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.show(ViewSpec("all"))
            await settle(pilot)
            await pilot.press("j", "space", "j", "j", "j", "space", "m")
            await settle(pilot)
            await pilot.press(*"archive")
            await pilot.press("enter")
            await settle(pilot)

            assert sorted(item_texts(taskli_env, "archive")) == [
                "task 1",
                "task 5",
            ]
            assert item_texts(taskli_env, "work") == []
            assert item_texts(taskli_env, "home") == []
            assert any("2 lists" in message for message, _ in toasts)

        run_pilot(app, scenario)


class TestIndentKeys:
    def test_greater_than_nests_under_the_task_above(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("j", ">")
            await pilot.pause()

            items = work_items(taskli_env)
            assert [i.id for i in items] == ["1"]
            assert items[0].children[0].text == "task 2"
            assert current_id(app) == "1.1"

        run_pilot(app, scenario)

    def test_greater_than_on_the_first_task_shows_a_warning(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press(">")

            assert toasts == [("nothing above to indent under", "warning")]
            assert [i.id for i in work_items(taskli_env)] == ["1", "2"]

        run_pilot(app, scenario)

    def test_less_than_lifts_a_subtask_to_the_top(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("j", "<")
            await pilot.pause()

            items = work_items(taskli_env)
            assert [i.id for i in items] == ["1", "2"]
            assert items[1].text == "first"
            assert current_id(app) == "2"

        run_pilot(app, scenario)

    def test_less_than_on_a_top_task_shows_a_warning(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("<")

            assert toasts == [("already at the top level", "warning")]

        run_pilot(app, scenario)


class TestReorderKeys:
    def test_shift_down_moves_the_task_below_its_sibling(self, taskli_env):
        use_manual_sort(taskli_env)
        save_items(taskli_env, "work", "1", "2", "3")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("shift+down")
            await pilot.pause()

            assert item_texts(taskli_env, "work") == [
                "task 2",
                "task 1",
                "task 3",
            ]
            assert current_id(app) == "1"
            assert app.tasks_tab.task_tree.cursor_line == 1

        run_pilot(app, scenario)

    def test_shift_up_moves_the_task_above_its_sibling(self, taskli_env):
        use_manual_sort(taskli_env)
        save_items(taskli_env, "work", "1", "2", "3")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("j", "j", "shift+up")
            await pilot.pause()

            assert item_texts(taskli_env, "work") == [
                "task 1",
                "task 3",
                "task 2",
            ]
            assert current_id(app) == "3"

        run_pilot(app, scenario)

    def test_the_ends_have_nowhere_to_go(self, taskli_env, monkeypatch):
        use_manual_sort(taskli_env)
        save_items(taskli_env, "work", "1", "2")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("shift+up")
            await pilot.press("j", "shift+down")

            assert toasts == []
            assert item_texts(taskli_env, "work") == ["task 1", "task 2"]

        run_pilot(app, scenario)


class TestFilterKey:
    def seed_priorities(self, storage_dir) -> None:
        work = TaskliList(name="work")
        add_item(work, "alpha", priority=Priority.HIGH)
        add_item(work, "beta", priority=Priority.LOW)
        save_list(storage_dir, work)

    def test_f_filters_the_rows_and_escape_clears_it(self, taskli_env):
        self.seed_priorities(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            tree = app.tasks_tab.task_tree
            await pilot.press("f")
            await settle(pilot)
            app.screen.query_one("#filter-priority", Select).value = "high"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert len(tree.root.children) == 2
            assert "alpha" in tree.labels()[0]
            pane = app.tasks_tab.tree_pane
            assert pane.border_subtitle == "filter: priority"

            await pilot.press("escape")
            await settle(pilot)

            assert len(tree.root.children) == 3
            assert pane.border_subtitle == ""
            assert app.tasks_tab.user_filter is None

        run_pilot(app, scenario)

    def test_the_filter_stays_when_another_list_opens(self, taskli_env):
        self.seed_priorities(taskli_env)
        save_items(taskli_env, "home", "9")
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("f")
            await pilot.pause()
            app.screen.query_one("#filter-priority", Select).value = "high"
            await pilot.press("ctrl+s")
            await pilot.pause()

            app.tasks_tab.open_list("home")
            await pilot.pause()

            assert len(app.tasks_tab.task_tree.root.children) == 0

        run_pilot(app, scenario)

    def test_f_cancelled_keeps_the_rows(self, taskli_env):
        self.seed_priorities(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("f", "escape")
            await pilot.pause()

            assert len(app.tasks_tab.task_tree.root.children) == 3

        run_pilot(app, scenario)


class TestUndoKey:
    def test_ctrl_z_reverses_the_last_change(self, taskli_env, monkeypatch):
        save_items(taskli_env, "work", "1")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("d")
            await settle(pilot)

            assert work_items(taskli_env)[0].done

            await pilot.press("ctrl+z")
            await settle(pilot)

            assert not work_items(taskli_env)[0].done
            assert any(message.startswith("undid") for message, _ in toasts)

        run_pilot(app, scenario)


class TestDetailsKeys:
    def test_d_marks_the_highlighted_subtask(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()
            await pilot.press("down", "d")
            await pilot.pause()

            parent = work_items(taskli_env)[0]
            assert not parent.done
            assert [c.done for c in parent.children] == [False, True]

        run_pilot(app, scenario)

    def test_d_on_the_add_row_does_nothing(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()
            await pilot.press("down", "down", "d")
            await settle(pilot)

            [parent] = work_items(taskli_env)
            assert not parent.done
            assert [c.done for c in parent.children] == [False, False]
            assert trashed_texts() == []

        run_pilot(app, scenario)

    def test_i_marks_the_highlighted_subtask_in_progress(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()
            await pilot.press("i")
            await pilot.pause()

            children = work_items(taskli_env)[0].children
            assert children[0].status.label == "in_progress"

        run_pilot(app, scenario)

    def test_remove_and_edit_keys_do_nothing_there(self, taskli_env):
        seed_parent(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()
            await pilot.press("r", "e", "a")
            await pilot.pause()

            assert trashed_texts() == []
            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)
