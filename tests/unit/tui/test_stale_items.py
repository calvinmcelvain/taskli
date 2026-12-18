from datetime import datetime

import pytest
from textual.widgets import Input, Static

from taskli.commands.edit import edit
from taskli.commands.status import batch_actions
from taskli.models.config import Config
from taskli.models.lists import TaskliList
from taskli.storage.config import save_config
from taskli.storage.lists import load_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.forms import ItemForm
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

STALE = "that item changed; the view was reloaded"


def make_app() -> TaskliApp:
    app = TaskliApp("work", resolve)
    # so that only the explicit reloads run, whatever the machine's speed.
    app.POLL_SECONDS = 3600.0

    return app


def seed_parent(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "parent")
    add_subtask(work, "1", "first")
    add_subtask(work, "1", "second")
    save_list(storage_dir, work)


def rename_outside(item_id: str) -> None:
    edit("work", [item_id], {"text": "changed"})


def task_labels(app: TaskliApp) -> list[str]:
    return app.tasks_tab.task_tree.labels()


def shows_changed(app: TaskliApp) -> bool:
    return any("changed" in label for label in task_labels(app))


def statuses(storage_dir) -> list[str]:
    return [i.status.label for i in load_list(storage_dir, "work").items]


def form_error(app: TaskliApp) -> str:
    return str(app.screen.query_one("#error", Static).content)


class TestStatusKeys:
    @pytest.mark.parametrize("key", ["d", "i", "u", "r"])
    def test_a_changed_cursor_task_is_left_alone(
        self, taskli_env, monkeypatch, key
    ):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            rename_outside("1")
            await pilot.press(key)
            await settle(pilot)

            assert item_texts(taskli_env, "work") == ["changed", "task 2"]
            assert statuses(taskli_env) == ["todo", "todo"]
            assert trashed_texts() == []
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)

    @pytest.mark.parametrize("key", ["d", "i", "u", "r"])
    def test_a_changed_marked_task_leaves_every_mark_alone(
        self, taskli_env, monkeypatch, key
    ):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("space", "j", "space")
            rename_outside("2")
            await pilot.press(key)
            await settle(pilot)

            assert item_texts(taskli_env, "work") == ["task 1", "changed"]
            assert statuses(taskli_env) == ["todo", "todo"]
            assert trashed_texts() == []
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)

    def test_a_removed_task_is_left_alone(self, taskli_env, monkeypatch):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            batch_actions("work", remove=["1"])
            await pilot.press("d")
            await settle(pilot)

            assert statuses(taskli_env) == ["todo"]
            assert toasts == [(STALE, "error")]
            [label] = task_labels(app)
            assert "2. task 2" in label

        run_pilot(app, scenario)

    def test_a_subtask_that_took_the_place_is_left_alone(
        self, taskli_env, monkeypatch
    ):
        seed_parent(taskli_env)
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j")
            # "second" becomes 1.1, the id the cursor row still shows.
            batch_actions("work", remove=["1.1"])
            await pilot.press("d")
            await settle(pilot)

            [parent] = load_list(taskli_env, "work").items
            assert [c.done for c in parent.children] == [False]
            assert toasts == [(STALE, "error")]

        run_pilot(app, scenario)

    def test_the_details_pane_checks_the_highlighted_subtask(
        self, taskli_env, monkeypatch
    ):
        seed_parent(taskli_env)
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            app.tasks_tab.details.focus()
            await settle(pilot)
            rename_outside("1.1")
            await pilot.press("d")
            await settle(pilot)

            [parent] = load_list(taskli_env, "work").items
            assert [c.done for c in parent.children] == [False, False]
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)


class TestAgendaStatusKeys:
    def test_a_changed_task_is_left_alone(self, taskli_env, monkeypatch):
        work = TaskliList(name="work")
        add_item(work, "late", due_date=datetime(2000, 1, 1))
        save_list(taskli_env, work)
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("shift+tab")
            await settle(pilot)
            app.agenda_tab.agenda_tree.focus()
            await settle(pilot)
            rename_outside("1")
            await pilot.press("d")
            await settle(pilot)

            assert statuses(taskli_env) == ["todo"]
            assert toasts == [(STALE, "error")]
            [header] = app.agenda_tab.agenda_tree.root.children
            assert "changed" in str(header.children[0].label)

        run_pilot(app, scenario)


class TestEditKey:
    def test_a_changed_task_keeps_the_form_open(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("e")
            await settle(pilot)
            rename_outside("1")
            app.screen.query_one("#text", Input).value = "mine"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert form_error(app) == STALE
            assert item_texts(taskli_env, "work") == ["changed", "task 2"]
            assert shows_changed(app)

        run_pilot(app, scenario)


class TestMoveKey:
    def test_a_changed_task_moves_nowhere(self, taskli_env, monkeypatch):
        save_items(taskli_env, "work", "1", "2")
        create_list(taskli_env, "home")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("m")
            await settle(pilot)
            rename_outside("1")
            await pilot.press(*"home")
            await pilot.press("enter")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == ["changed", "task 2"]
            assert item_texts(taskli_env, "home") == []
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)

    def test_a_changed_marked_task_moves_none(self, taskli_env, monkeypatch):
        save_items(taskli_env, "work", "1", "2")
        create_list(taskli_env, "home")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("space", "j", "space", "m")
            await settle(pilot)
            rename_outside("2")
            await pilot.press(*"home")
            await pilot.press("enter")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == ["task 1", "changed"]
            assert item_texts(taskli_env, "home") == []
            assert toasts == [(STALE, "error")]

        run_pilot(app, scenario)


class TestIndentKeys:
    def test_greater_than_on_a_changed_task_changes_nothing(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j")
            rename_outside("2")
            await pilot.press(">")
            await settle(pilot)

            assert [i.id for i in load_list(taskli_env, "work").items] == [
                "1",
                "2",
            ]
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)

    def test_less_than_on_a_changed_subtask_changes_nothing(
        self, taskli_env, monkeypatch
    ):
        seed_parent(taskli_env)
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j")
            rename_outside("1.1")
            await pilot.press("<")
            await settle(pilot)

            assert [i.id for i in load_list(taskli_env, "work").items] == ["1"]
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)


class TestReorderKeys:
    def test_shift_down_on_a_changed_task_changes_nothing(
        self, taskli_env, monkeypatch
    ):
        save_config(taskli_env, Config(default_sort="manual"))
        save_items(taskli_env, "work", "1", "2", "3")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            rename_outside("1")
            await pilot.press("shift+down")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == [
                "changed",
                "task 2",
                "task 3",
            ]
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)

    def test_shift_up_on_a_changed_task_changes_nothing(
        self, taskli_env, monkeypatch
    ):
        save_config(taskli_env, Config(default_sort="manual"))
        save_items(taskli_env, "work", "1", "2", "3")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("j", "j")
            rename_outside("3")
            await pilot.press("shift+up")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == [
                "task 1",
                "task 2",
                "changed",
            ]
            assert toasts == [(STALE, "error")]
            assert shows_changed(app)

        run_pilot(app, scenario)


class TestAddKeys:
    @pytest.mark.parametrize("key", ["A", "+"])
    def test_a_changed_parent_keeps_the_form_open(self, taskli_env, key):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press(key)
            await settle(pilot)
            rename_outside("1")
            app.screen.query_one("#text", Input).value = "kid"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert form_error(app) == STALE
            [parent] = load_list(taskli_env, "work").items
            assert parent.children == []
            assert shows_changed(app)

        run_pilot(app, scenario)

    def test_a_changed_parent_from_the_add_row(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            app.tasks_tab.details.focus()
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            rename_outside("1")
            app.screen.query_one("#text", Input).value = "kid"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert form_error(app) == STALE
            [parent] = load_list(taskli_env, "work").items
            assert parent.children == []

        run_pilot(app, scenario)

    def test_a_changed_anchor_keeps_the_form_open(self, taskli_env):
        save_config(taskli_env, Config(default_sort="manual"))
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)
            rename_outside("1")
            app.screen.query_one("#text", Input).value = "between"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert form_error(app) == STALE
            assert item_texts(taskli_env, "work") == ["changed", "task 2"]

        run_pilot(app, scenario)

    def test_a_top_level_add_ignores_a_changed_cursor_row(self, taskli_env):
        save_items(taskli_env, "work", "1")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)
            rename_outside("1")
            app.screen.query_one("#text", Input).value = "fresh"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            assert item_texts(taskli_env, "work") == ["changed", "fresh"]

        run_pilot(app, scenario)

    def test_a_typed_parent_is_not_checked_against_the_row(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("A")
            await settle(pilot)
            rename_outside("1")
            app.screen.query_one("#under", Input).value = "2"
            app.screen.query_one("#text", Input).value = "kid"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert app.screen is app.screen_stack[0]
            parents = load_list(taskli_env, "work").items
            assert [c.text for c in parents[1].children] == ["kid"]

        run_pilot(app, scenario)


async def open_trash(app: TaskliApp, pilot) -> None:
    await settle(pilot)
    app.action_show_tab("trash")
    await settle(pilot)
    app.trash_tab.trash_tree.focus()
    await settle(pilot)


class TestRestoreKey:
    def test_a_renumbered_entry_is_not_restored(self, taskli_env, monkeypatch):
        save_items(taskli_env, "work", "1", "2")
        batch_actions("work", remove=["1"])
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await open_trash(app, pilot)
            batch_actions("work", remove=["2"])
            await pilot.press("r")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == []
            assert trashed_texts() == ["task 2", "task 1"]
            assert toasts == [(STALE, "error")]
            assert len(app.trash_tab.trash_tree.root.children) == 2

        run_pilot(app, scenario)

    def test_renumbered_marked_entries_are_not_restored(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1", "2", "3", "4")
        batch_actions("work", remove=["1"])
        batch_actions("work", remove=["2"])
        batch_actions("work", remove=["3"])
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("space", "j", "space")
            batch_actions("work", remove=["4"])
            await pilot.press("r")
            await settle(pilot)

            assert item_texts(taskli_env, "work") == []
            assert len(trashed_texts()) == 4
            assert toasts == [(STALE, "error")]
            assert len(app.trash_tab.trash_tree.root.children) == 4

        run_pilot(app, scenario)
