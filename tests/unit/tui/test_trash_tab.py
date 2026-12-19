from datetime import date

from textual.widgets import Static, TabbedContent

from taskli.commands.history import undo
from taskli.commands.status import batch_actions
from taskli.commands.trash import trash_entries
from taskli.tui.app import TaskliApp
from taskli.tui.details import Details
from utils import (
    cell_texts,
    create_list,
    freeze_today,
    item_texts,
    record_toasts,
    resolve,
    run_pilot,
    save_items,
    settle,
    trashed_texts,
)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


def seed_trash(storage_dir) -> None:
    """Trash three tasks; the newest, from home, is number 1."""

    save_items(storage_dir, "work", "1", "2")
    save_items(storage_dir, "home", "5")
    batch_actions("work", remove=["1"])
    batch_actions("work", remove=["2"])
    batch_actions("home", remove=["5"])


def row_texts(app: TaskliApp) -> list[str]:
    return app.trash_tab.trash_tree.labels()


def current_number(app: TaskliApp) -> int:
    row = app.trash_tab.trash_tree.cursor_row()
    assert row is not None

    return row.number


async def open_trash(app: TaskliApp, pilot) -> None:
    await settle(pilot)
    app.action_show_tab("trash")
    await settle(pilot)
    app.trash_tab.trash_tree.focus()
    await settle(pilot)


class TestRows:
    def test_lists_the_entries_newest_first_with_their_numbers(
        self, taskli_env
    ):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            rows = row_texts(app)

            nodes = app.trash_tab.trash_tree.root.children

            assert app.trash_tab.tree_pane.border_title == "Trash"
            assert len(rows) == 3
            assert [cell_texts(node.before) for node in nodes] == [
                ["#1", "home"],
                ["#2", "work"],
                ["#3", "work"],
            ]
            assert "5. task 5" in rows[0]
            assert "2. task 2" in rows[1]

        run_pilot(app, scenario)

    def test_a_row_has_priority_due_and_removal_time(
        self, taskli_env, monkeypatch
    ):
        freeze_today(monkeypatch, date(2030, 6, 15))
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            node = app.trash_tab.trash_tree.root.children[0]
            pane = app.trash_tab.tree_pane
            header = pane.query_one(".tree-header", Static).render_line(0).text

            assert cell_texts(node.after) == [
                "medium",
                "",
                "2030-06-15 00:00",
            ]
            assert header.split() == [
                "#",
                "List",
                "Task",
                "Priority",
                "Due",
                "Removed",
            ]

        run_pilot(app, scenario)

    def test_an_empty_trash_has_no_rows(self, taskli_env):
        create_list(taskli_env, "work")
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            fields = app.trash_tab.details.query(Static).first()

            assert row_texts(app) == []
            assert "no task selected" in str(fields.content)

        run_pilot(app, scenario)

    def test_the_details_follow_the_cursor(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            fields = app.trash_tab.details.query(Static).first()

            assert "task 5" in str(fields.content)

            await pilot.press("j")
            await pilot.pause()

            assert "task 2" in str(fields.content)

        run_pilot(app, scenario)


class TestRestore:
    def test_r_restores_the_cursor_entry(self, taskli_env, monkeypatch):
        seed_trash(taskli_env)
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("r")
            await pilot.pause()

            assert item_texts(taskli_env, "home") == ["task 5"]
            assert trashed_texts() == ["task 2", "task 1"]
            assert any(
                m.startswith("restored #") and "task 5 (home)" in m
                for m, _ in toasts
            )
            assert len(row_texts(app)) == 2

        run_pilot(app, scenario)

    def test_marked_entries_are_restored_in_one_undo_step(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("space", "j", "j", "space", "r")
            await pilot.pause()

            assert item_texts(taskli_env, "home") == ["task 5"]
            assert item_texts(taskli_env, "work") == ["task 1"]
            assert trashed_texts() == ["task 2"]

            undo()

            assert item_texts(taskli_env, "home") == []
            assert len(trash_entries()) == 3

        run_pilot(app, scenario)

    def test_space_marks_and_unmarks_an_entry(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("space")

            assert app.trash_tab.trash_tree.marks == {1}

            await pilot.press("space")

            assert app.trash_tab.trash_tree.marks == set()

        run_pilot(app, scenario)

    def test_the_cursor_stays_on_its_row_after_a_restore(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("j", "r")
            await pilot.pause()

            assert current_number(app) == 2
            assert item_texts(taskli_env, "work") == ["task 2"]

        run_pilot(app, scenario)

    def test_restoring_the_last_row_moves_the_cursor_up(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("j", "j", "r")
            await pilot.pause()

            assert current_number(app) == 2
            assert len(row_texts(app)) == 2

        run_pilot(app, scenario)

    def test_an_empty_trash_restores_nothing(self, taskli_env, monkeypatch):
        create_list(taskli_env, "work")
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("r")
            await pilot.pause()

            assert toasts == []

        run_pilot(app, scenario)

    def test_the_details_pane_ignores_r(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            app.trash_tab.details.focus()
            await pilot.pause()
            await pilot.press("r")
            await pilot.pause()

            assert len(trash_entries()) == 3

        run_pilot(app, scenario)


class TestReload:
    def test_a_removal_from_outside_shows_in_the_trash(self, taskli_env):
        seed_trash(taskli_env)
        save_items(taskli_env, "play", "9")
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)

            batch_actions("play", remove=["9"])
            app.poll()
            await settle(pilot)

            assert len(row_texts(app)) == 4
            assert "task 9" in row_texts(app)[0]

        run_pilot(app, scenario)

    def test_the_details_are_shown_once(self, taskli_env, monkeypatch):
        seed_trash(taskli_env)
        app = make_app()
        shown: list[str] = []
        show = Details.show

        def counted(self, list_name, item, *args, **kwargs):
            shown.append(item.id if item else "")
            show(self, list_name, item, *args, **kwargs)

        async def scenario(pilot):
            await open_trash(app, pilot)
            monkeypatch.setattr(Details, "show", counted)

            app.trash_tab.reload()
            await settle(pilot)
            row = app.trash_tab.trash_tree.cursor_row()
            assert row is not None

            assert shown == [row.entry.item.id]

        run_pilot(app, scenario)

    def test_a_mark_survives_a_reload_that_changes_nothing(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("space")

            app.reload_visible()
            await settle(pilot)

            assert app.trash_tab.trash_tree.marks == {1}
            assert row_texts(app)[0].startswith("✓ ")

        run_pilot(app, scenario)

    def test_a_mark_is_dropped_when_the_numbers_shift(self, taskli_env):
        seed_trash(taskli_env)
        save_items(taskli_env, "play", "9")
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("space")

            batch_actions("play", remove=["9"])
            app.poll()
            await settle(pilot)

            assert app.trash_tab.trash_tree.marks == set()

        run_pilot(app, scenario)

    def test_the_cursor_keeps_its_position(self, taskli_env):
        seed_trash(taskli_env)
        save_items(taskli_env, "play", "9")
        app = make_app()

        async def scenario(pilot):
            await open_trash(app, pilot)
            await pilot.press("j")

            batch_actions("play", remove=["9"])
            app.poll()
            await pilot.pause()

            assert app.trash_tab.trash_tree.cursor_line == 1

        run_pilot(app, scenario)

    def test_switching_to_the_tab_reads_the_trash(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)

            assert row_texts(app) == []

            await pilot.press("shift+tab", "shift+tab", "shift+tab")
            await settle(pilot)

            assert app.query_one(TabbedContent).active == "trash"
            assert len(row_texts(app)) == 3

        run_pilot(app, scenario)

    def test_the_trash_pane_gets_focus(self, taskli_env):
        seed_trash(taskli_env)
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("shift+tab", "shift+tab", "shift+tab")
            await settle(pilot)

            assert app.trash_tab.trash_tree.has_focus

        run_pilot(app, scenario)
