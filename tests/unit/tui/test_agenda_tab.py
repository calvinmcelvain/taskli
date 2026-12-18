from datetime import date, datetime

import pytest
from textual.widgets import Input, Static, TabbedContent

from taskli.commands.add import add
from taskli.commands.edit import edit
from taskli.commands.history import undo
from taskli.commands.status import batch_actions
from taskli.models.lists import TaskliList
from taskli.storage.lists import load_list, save_list
from taskli.tui.app import TaskliApp
from taskli.tui.details import Details
from taskli.tui.forms import ItemForm, ListPicker
from taskli.tui.outline import OutlineNode
from taskli.tui.task_tree import Row
from utils import (
    add_item,
    add_subtask,
    create_list,
    freeze_today,
    item_texts,
    record_toasts,
    resolve,
    run_pilot,
    settle,
    trashed_texts,
)

TODAY = date(2030, 6, 15)


def make_app() -> TaskliApp:
    return TaskliApp("work", resolve)


@pytest.fixture
def agenda_env(taskli_env, monkeypatch):
    freeze_today(monkeypatch, TODAY)
    work = TaskliList(name="work")
    add_item(work, "late", due_date=datetime(2030, 6, 10))
    add_item(work, "now", due_date=datetime(2030, 6, 15))
    add_item(work, "soon", due_date=datetime(2030, 6, 17))
    add_item(work, "later", start_date=datetime(2030, 6, 18))
    save_list(taskli_env, work)
    home = TaskliList(name="home")
    add_item(home, "milk", item_id="5", due_date=datetime(2030, 6, 12))
    save_list(taskli_env, home)

    return taskli_env


def list_and_text(node: OutlineNode[Row]) -> tuple[str, str]:
    assert node.data is not None
    assert node.data.item is not None

    return node.data.list_name, node.data.item.text


def sections(app: TaskliApp) -> dict[str, list[tuple[str, str]]]:
    tree = app.agenda_tab.agenda_tree

    return {
        str(header.label): [list_and_text(row) for row in header.children]
        for header in tree.root.children
    }


def current_text(app: TaskliApp) -> str:
    row = app.agenda_tab.agenda_tree.cursor_row()
    assert row is not None
    assert row.item is not None

    return row.item.text


async def open_agenda(app: TaskliApp, pilot) -> None:
    await settle(pilot)
    await pilot.press("shift+tab")
    await settle(pilot)
    app.agenda_tab.agenda_tree.focus()
    await settle(pilot)


class TestSections:
    def test_groups_tasks_by_when_they_are_due(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            found = sections(app)

            assert list(found) == ["Overdue", "Today", "Upcoming", "Starting"]
            assert found == {
                "Overdue": [("work", "late"), ("home", "milk")],
                "Today": [("work", "now")],
                "Upcoming": [("work", "soon")],
                "Starting": [("work", "later")],
            }

        run_pilot(app, scenario)

    def test_a_row_shows_its_list_and_the_task(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            row = app.agenda_tab.agenda_tree.root.children[0].children[1]

            assert str(row.label).startswith("home  ")
            assert "5. milk" in str(row.label)

        run_pilot(app, scenario)

    def test_the_window_narrows_the_agenda(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.agenda_tab.window = "today"
            await pilot.press("shift+tab")
            await pilot.pause()

            assert list(sections(app)) == ["Overdue", "Today"]
            assert app.agenda_tab.agenda_tree.border_subtitle == "today"

        run_pilot(app, scenario)

    def test_the_overdue_window_has_no_other_section(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await pilot.pause()
            app.agenda_tab.window = "overdue"
            await pilot.press("shift+tab")
            await pilot.pause()

            assert list(sections(app)) == ["Overdue"]

        run_pilot(app, scenario)

    def test_an_empty_agenda_shows_no_rows(self, taskli_env):
        create_list(taskli_env, "work")
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            fields = app.agenda_tab.details.query(Static).first()

            assert len(app.agenda_tab.agenda_tree.root.children) == 0
            assert "no task selected" in str(fields.content)

        run_pilot(app, scenario)

    def test_the_cursor_starts_on_the_first_task(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)

            assert current_text(app) == "late"

        run_pilot(app, scenario)


class TestDetails:
    def test_the_details_follow_the_cursor(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            fields = app.agenda_tab.details.query(Static).first()

            assert "late" in str(fields.content)

            await pilot.press("j")
            await pilot.pause()

            assert "milk" in str(fields.content)
            assert "home" in str(fields.content)

        run_pilot(app, scenario)

    def test_a_header_shows_no_task(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.agenda_tree.cursor_line = 0
            await pilot.pause()
            fields = app.agenda_tab.details.query(Static).first()

            assert "no task selected" in str(fields.content)

        run_pilot(app, scenario)


class TestStatusKeys:
    def test_d_marks_the_cursor_task_done_and_it_leaves_the_agenda(
        self, agenda_env
    ):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("d")
            await pilot.pause()

            assert load_list(agenda_env, "work").items[0].done
            assert sections(app)["Overdue"] == [("home", "milk")]
            assert current_text(app) == "milk"

        run_pilot(app, scenario)

    def test_i_marks_the_cursor_task_in_progress(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("i")
            await pilot.pause()

            item = load_list(agenda_env, "work").items[0]
            assert item.status.label == "in_progress"

        run_pilot(app, scenario)

    def test_r_removes_the_cursor_task_to_the_trash(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("r")
            await pilot.pause()

            assert trashed_texts() == ["late"]
            assert "late" not in item_texts(agenda_env, "work")

        run_pilot(app, scenario)

    def test_marked_tasks_from_two_lists_are_one_undo_step(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("space", "j", "space", "d")
            await pilot.pause()

            assert load_list(agenda_env, "work").items[0].done
            assert load_list(agenda_env, "home").items[0].done

            undo()

            assert not load_list(agenda_env, "work").items[0].done
            assert not load_list(agenda_env, "home").items[0].done

        run_pilot(app, scenario)

    def test_u_puts_a_task_back_to_not_started(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("i")
            await pilot.pause()
            await pilot.press("u")
            await pilot.pause()

            item = load_list(agenda_env, "work").items[0]
            assert item.status.label == "todo"

        run_pilot(app, scenario)

    def test_a_header_ignores_the_task_keys(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.agenda_tree.cursor_line = 0
            await pilot.pause()
            await pilot.press("d", "r", "e", "m")
            await pilot.pause()

            assert app.screen is app.screen_stack[0]
            assert trashed_texts() == []
            assert not load_list(agenda_env, "work").items[0].done

        run_pilot(app, scenario)

    def test_the_details_pane_ignores_the_task_keys(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.details.focus()
            await pilot.pause()
            await pilot.press("d", "r")
            await pilot.pause()

            assert trashed_texts() == []
            assert not load_list(agenda_env, "work").items[0].done

        run_pilot(app, scenario)


class TestEditKey:
    def test_e_edits_the_cursor_task_and_keeps_the_cursor(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("e")
            await settle(pilot)

            assert isinstance(app.screen, ItemForm)
            assert app.screen.query_one("#text", Input).value == "late"

            app.screen.query_one("#text", Input).value = "renamed"
            await pilot.press("ctrl+s")
            await settle(pilot)

            assert item_texts(agenda_env, "work")[0] == "renamed"
            assert current_text(app) == "renamed"

        run_pilot(app, scenario)


class TestMoveKey:
    def test_m_moves_the_cursor_task_to_the_picked_list(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("m")
            await settle(pilot)

            assert isinstance(app.screen, ListPicker)

            await pilot.press(*"home")
            await pilot.press("enter")
            await settle(pilot)

            assert "late" not in item_texts(agenda_env, "work")
            assert "late" in item_texts(agenda_env, "home")

        run_pilot(app, scenario)


class TestOpenInTasks:
    def test_g_opens_the_task_in_its_list(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("j", "g")
            await pilot.pause()
            tasks = app.tasks_tab

            assert app.query_one(TabbedContent).active == "tasks"
            assert tasks.task_tree.border_title == "home"
            assert tasks.task_tree.cursor_row().item.text == "milk"
            assert tasks.task_tree.has_focus

        run_pilot(app, scenario)

    def test_enter_on_a_header_stays_in_the_agenda(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.agenda_tree.cursor_line = 0
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            assert app.query_one(TabbedContent).active == "agenda"

        run_pilot(app, scenario)

    def test_a_task_the_list_hides_shows_a_warning(
        self, agenda_env, monkeypatch
    ):
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.agenda_tree.select_item("work", "4")
            await pilot.pause()
            await pilot.press("g")
            await pilot.pause()

            assert toasts == [("that task isn't shown in its list", "warning")]

        run_pilot(app, scenario)

    def test_enter_on_a_subtask_in_the_details_jumps_to_it(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent", due_date=datetime(2000, 1, 1))
        add_subtask(work, "1", "kid")
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.details.focus()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            assert app.query_one(TabbedContent).active == "tasks"
            assert app.tasks_tab.task_tree.cursor_row().item.id == "1.1"

        run_pilot(app, scenario)

    def test_enter_on_a_subtask_lands_on_it_when_tasks_is_stale(
        self, taskli_env
    ):
        work = TaskliList(name="work")
        add_item(work, "parent", due_date=datetime(2000, 1, 1))
        add_subtask(work, "1", "kid", due_date=datetime(2000, 1, 1))
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            add("work", ["fresh"], {})
            app.poll()
            await settle(pilot)
            app.agenda_tab.agenda_tree.select_item("work", "1.1")
            await settle(pilot)

            await pilot.press("g")
            await settle(pilot)

            tree = app.tasks_tab.task_tree
            assert app.query_one(TabbedContent).active == "tasks"
            assert tree.cursor_row().item.id == "1.1"
            assert tree.has_focus
            assert any("fresh" in label for label in tree.labels())

        run_pilot(app, scenario)

    def test_enter_on_the_add_row_does_nothing(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent", due_date=datetime(2000, 1, 1))
        add_subtask(work, "1", "kid")
        save_list(taskli_env, work)
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.details.focus()
            await pilot.pause()
            await pilot.press("down", "enter")
            await pilot.pause()

            assert app.query_one(TabbedContent).active == "agenda"
            assert app.screen is app.screen_stack[0]

        run_pilot(app, scenario)


class TestReload:
    def test_a_change_from_outside_shows_in_the_agenda(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)

            add("work", ["fresh"], {"due_date": "06-14-2030"})
            app.poll()
            await pilot.pause()

            assert ("work", "fresh") in sections(app)["Overdue"]

        run_pilot(app, scenario)

    def test_the_cursor_stays_on_its_task_when_one_is_added_above(
        self, agenda_env
    ):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            app.agenda_tab.agenda_tree.select_item("home", "5")
            await pilot.pause()

            add("work", ["ancient"], {"due_date": "06-01-2030"})
            app.poll()
            await pilot.pause()

            assert current_text(app) == "milk"

        run_pilot(app, scenario)

    def test_the_details_are_shown_once(self, agenda_env, monkeypatch):
        app = make_app()
        shown: list[tuple[str, str | None]] = []
        show = Details.show

        def counted(self, list_name, item, *args, **kwargs):
            shown.append((list_name, item.id if item else None))
            show(self, list_name, item, *args, **kwargs)

        async def scenario(pilot):
            await open_agenda(app, pilot)
            monkeypatch.setattr(Details, "show", counted)

            app.agenda_tab.reload()
            await settle(pilot)
            row = app.agenda_tab.agenda_tree.cursor_row()
            assert row is not None
            assert row.item is not None

            assert shown == [(row.list_name, row.item.id)]

        run_pilot(app, scenario)

    def test_a_mark_survives_an_unrelated_change(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("space")

            add("work", ["fresh"], {"due_date": "06-14-2030"})
            app.poll()
            await settle(pilot)

            assert app.agenda_tab.agenda_tree.marks == {("work", "1")}

        run_pilot(app, scenario)

    def test_a_mark_is_dropped_when_its_task_is_removed(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("space")

            batch_actions("work", remove=["1"])
            app.poll()
            await settle(pilot)

            assert app.agenda_tab.agenda_tree.marks == set()

        run_pilot(app, scenario)

    def test_a_mark_is_dropped_when_its_text_changes(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await open_agenda(app, pilot)
            await pilot.press("space")

            edit("work", ["1"], {"text": "changed"})
            app.poll()
            await settle(pilot)

            assert app.agenda_tab.agenda_tree.marks == set()

        run_pilot(app, scenario)

    def test_a_bad_window_shows_an_error_on_switching(
        self, agenda_env, monkeypatch
    ):
        app = make_app()
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            app.agenda_tab.window = "bogus"
            await pilot.press("shift+tab")
            await pilot.pause()

            assert [severity for _, severity in toasts] == ["error"]

        run_pilot(app, scenario)


class TestFocus:
    def test_switching_tabs_focuses_the_main_pane(self, agenda_env):
        app = make_app()

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("shift+tab")
            await settle(pilot)

            assert app.agenda_tab.agenda_tree.has_focus

            app.action_show_tab("tasks")
            await settle(pilot)

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)
