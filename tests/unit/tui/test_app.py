import asyncio

import pytest
from textual.app import App
from textual.screen import ModalScreen

from taskli.commands import views
from taskli.commands.add import add
from taskli.commands.result import Change, CommandResult
from taskli.exceptions import ItemNotFoundError, StaleItemError
from taskli.models.lists import TaskliList
from taskli.storage.lists import save_list
from taskli.tui import app as app_module
from taskli.tui.app import TaskliApp
from taskli.tui.details import Details
from utils import (
    add_item,
    record_toasts,
    resolve,
    run_pilot,
    settle,
    wait_for,
)


def seed_work(storage_dir) -> None:
    work = TaskliList(name="work")
    add_item(work, "alpha")
    add_item(work, "beta")
    save_list(storage_dir, work)


class TestTabs:
    def test_tab_moves_between_the_panes(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            tab = app.tasks_tab

            assert tab.task_tree.has_focus

            await pilot.press("tab")
            assert tab.details.has_focus

            await pilot.press("tab")
            assert tab.sidebar.has_focus

            await pilot.press("tab")
            assert tab.task_tree.has_focus

        run_pilot(app, scenario)


class TestKeys:
    def test_q_quits(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        exits: list[int] = []
        monkeypatch.setattr(app, "exit", lambda *a, **k: exits.append(1))

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("q")

            assert exits == [1]

        run_pilot(app, scenario)

    def test_b_hides_and_shows_the_sidebar(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            sidebar = app.tasks_tab.sidebar

            await pilot.press("b")
            assert not sidebar.display

            await pilot.press("b")
            assert sidebar.display

        run_pilot(app, scenario)

    def test_b_moves_focus_off_a_hidden_sidebar(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.sidebar.focus()
            await settle(pilot)

            await pilot.press("b")
            await settle(pilot)

            assert app.tasks_tab.task_tree.has_focus

        run_pilot(app, scenario)

    def test_z_zooms_the_focused_pane_and_back(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()

            await pilot.press("z")
            assert app.screen.maximized is app.tasks_tab.tree_pane
            assert app.tasks_tab.task_tree.has_focus

            await pilot.press("z")
            assert app.screen.maximized is None

        run_pilot(app, scenario)

    def test_z_zooms_a_pane_without_a_header_as_itself(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            app.tasks_tab.details.focus()
            await settle(pilot)

            await pilot.press("z")
            assert app.screen.maximized is app.tasks_tab.details

        run_pilot(app, scenario)


class TestPoll:
    def test_an_unchanged_storage_does_not_reload(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        reloads: list[int] = []

        async def scenario(pilot):
            await pilot.pause()
            monkeypatch.setattr(
                app, "reload_visible", lambda: reloads.append(1)
            )

            app.poll()

            assert reloads == []

        run_pilot(app, scenario)

    def test_a_change_reloads_once(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            reloads: list[int] = []
            reload_visible = app.reload_visible

            def counted() -> None:
                reloads.append(1)
                reload_visible()

            monkeypatch.setattr(app, "reload_visible", counted)

            add("work", ["gamma"], {})
            app.poll()
            app.poll()

            assert reloads == [1]

        run_pilot(app, scenario)

    def test_the_apps_own_writes_do_not_reload_again(
        self, taskli_env, monkeypatch
    ):
        # the first read of a missing default list creates its file.
        app = TaskliApp(None, resolve)
        reloads: list[int] = []

        async def scenario(pilot):
            await settle(pilot)
            monkeypatch.setattr(
                app, "reload_visible", lambda: reloads.append(1)
            )

            app.poll()

            assert reloads == []

        run_pilot(app, scenario)

    def test_a_write_after_the_first_read_is_polled(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 3600.0
        list_view = views.list_view
        raced: list[int] = []

        def write_after_the_first_read(*args, **kwargs):
            found = list_view(*args, **kwargs)
            if not raced:
                raced.append(1)
                add("work", ["raced"], {})

            return found

        monkeypatch.setattr(views, "list_view", write_after_the_first_read)

        async def scenario(pilot):
            await settle(pilot)

            app.poll()
            await settle(pilot)

            labels = app.tasks_tab.task_tree.labels()
            assert any("raced" in label for label in labels)

        run_pilot(app, scenario)

    def test_the_interval_reloads_without_a_manual_poll(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 0.05

        async def scenario(pilot):
            await settle(pilot)

            add("work", ["gamma"], {})
            await wait_for(
                pilot,
                lambda: any(
                    "gamma" in label
                    for label in app.tasks_tab.task_tree.labels()
                ),
            )

        run_pilot(app, scenario)

    def test_polling_waits_while_a_form_is_open(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            await app.push_screen(ModalScreen[None]())

            add("work", ["gamma"], {})
            app.poll()
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            assert len(tree.root.children) == 3

            app.pop_screen()
            await settle(pilot)
            app.poll()
            await settle(pilot)

            assert len(tree.root.children) == 4

        run_pilot(app, scenario)

    def test_a_failed_reload_shows_an_error(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()

            def fail() -> None:
                raise ItemNotFoundError("gone")

            monkeypatch.setattr(app.tasks_tab, "reload", fail)
            app.reload_visible()

            assert toasts == [("gone", "error")]

        run_pilot(app, scenario)


class TestFailedReload:
    def test_a_reload_that_failed_is_tried_again_on_the_next_poll(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 3600.0
        toasts = record_toasts(monkeypatch, app)
        calls: list[int] = []

        async def scenario(pilot):
            await settle(pilot)
            reload = app.tasks_tab.reload

            def flaky() -> None:
                calls.append(1)
                if len(calls) == 1:
                    raise ItemNotFoundError("gone")
                reload()

            monkeypatch.setattr(app.tasks_tab, "reload", flaky)
            add("work", ["gamma"], {})

            app.poll()
            app.poll()
            await settle(pilot)
            app.poll()

            labels = app.tasks_tab.task_tree.labels()
            assert calls == [1, 1]
            assert toasts == [("gone", "error")]
            assert any("gamma" in label for label in labels)

        run_pilot(app, scenario)

    def test_a_failure_that_repeats_is_shown_once(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 3600.0
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await settle(pilot)

            def fail() -> None:
                raise ItemNotFoundError("gone")

            monkeypatch.setattr(app.tasks_tab, "reload", fail)
            add("work", ["gamma"], {})

            app.poll()
            app.poll()
            app.poll()

            assert toasts == [("gone", "error")]

            add("work", ["delta"], {})
            app.poll()

            assert len(toasts) == 2

        run_pilot(app, scenario)


class TestShutdown:
    def test_a_poll_during_teardown_does_not_reload(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 0.05

        async def slow_unmount(self) -> None:
            await asyncio.sleep(0.3)

        async def scenario(pilot):
            await settle(pilot)
            # keeps the tab half removed while the interval is still running.
            monkeypatch.setattr(
                Details, "on_unmount", slow_unmount, raising=False
            )
            add("work", ["gamma"], {})

        run_pilot(app, scenario)


class TestReloadVisible:
    def test_reads_only_the_visible_tab(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        reloaded: list[str] = []

        async def scenario(pilot):
            await pilot.pause()
            for name in ("tasks_tab", "agenda_tab", "trash_tab"):
                monkeypatch.setattr(
                    getattr(app, name),
                    "reload",
                    lambda name=name: reloaded.append(name),
                )

            app.reload_visible()

            assert reloaded == ["tasks_tab"]

        run_pilot(app, scenario)

    def test_a_hidden_tab_reads_the_change_when_shown(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            tree = app.agenda_tab.agenda_tree

            add("work", ["gamma"], {"due_date": "01-01-2000"})
            app.poll()
            await settle(pilot)

            assert len(tree.root.children) == 0

            await pilot.press("shift+tab")
            await settle(pilot)

            assert [str(node.label) for node in tree.root.children] == [
                "Overdue"
            ]

        run_pilot(app, scenario)

    def test_the_tasks_tab_reads_a_change_it_missed(self, taskli_env):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("shift+tab")
            await settle(pilot)
            tree = app.tasks_tab.task_tree

            add("work", ["gamma"], {})
            app.poll()
            await settle(pilot)

            assert len(tree.root.children) == 3

            app.action_show_tab("tasks")
            await settle(pilot)

            assert len(tree.root.children) == 4

        run_pilot(app, scenario)

    def test_a_tab_read_on_showing_is_not_read_again(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            await pilot.press("shift+tab")
            await settle(pilot)
            add("work", ["gamma"], {})
            app.poll()
            app.action_show_tab("tasks")
            await settle(pilot)
            reloaded: list[int] = []
            monkeypatch.setattr(
                app.tasks_tab, "reload", lambda: reloaded.append(1)
            )

            await pilot.press("shift+tab")
            await settle(pilot)
            app.action_show_tab("tasks")
            await settle(pilot)

            assert reloaded == []

        run_pilot(app, scenario)


class TestReloadRace:
    def test_a_write_during_a_reload_shows_on_the_next_poll(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await pilot.pause()
            signature = app_module.storage_signature
            taken: list[int] = []

            def write_after_the_first() -> dict[str, tuple[int, int]]:
                before: dict[str, tuple[int, int]] = signature()
                if not taken:
                    taken.append(1)
                    add("work", ["raced"], {})

                return before

            monkeypatch.setattr(
                app_module, "storage_signature", write_after_the_first
            )
            app.reload_visible()
            reloaded: list[int] = []
            reload = app.tasks_tab.reload

            def counted() -> None:
                reloaded.append(1)
                reload()

            monkeypatch.setattr(app.tasks_tab, "reload", counted)

            app.poll()
            app.poll()

            assert reloaded == [1]

        run_pilot(app, scenario)


class TestRunCommand:
    def test_a_stale_item_shows_an_error_and_reloads(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            add("work", ["gamma"], {})

            def stale() -> CommandResult:
                raise StaleItemError()

            result = app.run_command(stale)
            await pilot.pause()

            assert result is None
            assert toasts == [
                ("that item changed; the view was reloaded", "error")
            ]
            assert len(app.tasks_tab.task_tree.root.children) == 4

        run_pilot(app, scenario)

    def test_another_error_shows_without_reloading(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        app.POLL_SECONDS = 3600.0
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            add("work", ["gamma"], {})

            def missing() -> CommandResult:
                raise ItemNotFoundError("gone")

            app.run_command(missing)
            await pilot.pause()

            assert toasts == [("gone", "error")]
            assert len(app.tasks_tab.task_tree.root.children) == 3

        run_pilot(app, scenario)


class TestRunCommands:
    def test_reloads_once_after_every_command(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        reloads: list[int] = []
        calls: list[str] = []

        def first() -> CommandResult:
            calls.append("first")
            return CommandResult()

        def second() -> CommandResult:
            calls.append("second")
            return CommandResult()

        async def scenario(pilot):
            await settle(pilot)
            monkeypatch.setattr(
                app, "reload_visible", lambda: reloads.append(1)
            )

            app.run_commands([first, second])

            assert calls == ["first", "second"]
            assert reloads == [1]

        run_pilot(app, scenario)

    def test_stops_at_the_first_error_and_still_reloads(
        self, taskli_env, monkeypatch
    ):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)
        reloads: list[int] = []
        calls: list[str] = []

        def missing() -> CommandResult:
            raise ItemNotFoundError("gone")

        def never() -> CommandResult:
            calls.append("never")
            return CommandResult()

        async def scenario(pilot):
            await settle(pilot)
            monkeypatch.setattr(
                app, "reload_visible", lambda: reloads.append(1)
            )

            app.run_commands([missing, never])

            assert calls == []
            assert toasts == [("gone", "error")]
            assert reloads == [1]

        run_pilot(app, scenario)


class TestNotify:
    @pytest.mark.parametrize(
        "severity, word",
        [
            ("information", "Done"),
            ("warning", "Warning"),
            ("error", "Error"),
        ],
    )
    def test_titles_a_toast_by_severity(
        self, taskli_env, monkeypatch, severity, word
    ):
        titles: list[str] = []
        monkeypatch.setattr(
            App,
            "notify",
            lambda self, message, **kwargs: titles.append(kwargs["title"]),
        )

        TaskliApp("work", resolve).notify("hi", severity=severity)

        assert word in titles[0]

    def test_keeps_a_given_title(self, taskli_env, monkeypatch):
        titles: list[str] = []
        monkeypatch.setattr(
            App,
            "notify",
            lambda self, message, **kwargs: titles.append(kwargs["title"]),
        )

        TaskliApp("work", resolve).notify("hi", title="Kept", severity="error")

        assert titles == ["Kept"]


class TestShowResult:
    def test_shows_each_change_with_its_notes(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()
            change = Change("done", "1", "alpha", "work", ("next: 2",))

            app.show_result(CommandResult(changes=[change]))

            assert toasts == [
                ("done #1 alpha (work)\n  next: 2", "information")
            ]

        run_pilot(app, scenario)

    def test_shows_warnings_and_messages(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()

            app.show_result(
                CommandResult(messages=["saved."], warnings=["careful"])
            )

            assert toasts == [
                ("careful", "warning"),
                ("saved.", "information"),
            ]

        run_pilot(app, scenario)

    def test_a_failed_result_is_an_error(self, taskli_env, monkeypatch):
        seed_work(taskli_env)
        app = TaskliApp("work", resolve)
        toasts = record_toasts(monkeypatch, app)

        async def scenario(pilot):
            await pilot.pause()

            app.show_result(CommandResult(messages=["nope"], exit_code=1))

            assert toasts == [("nope", "error")]

        run_pilot(app, scenario)


class TestRun:
    def test_runs_the_app_and_returns_zero(self, monkeypatch):
        started: list[TaskliApp] = []
        monkeypatch.setattr(
            TaskliApp, "run", lambda self, *a, **k: started.append(self)
        )

        code = app_module.run("work", resolve)

        assert code == 0
        assert started[0].initial_list == "work"
