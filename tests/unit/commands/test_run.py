import importlib
import inspect
import pkgutil
from contextlib import contextmanager

import pytest

from taskli import commands
from taskli.commands.add import add
from taskli.commands.config import set_config
from taskli.commands.edit import edit
from taskli.commands.history import undo
from taskli.commands.lists import (
    delete_confirmed,
    new_list,
    rename,
    set_list_color,
)
from taskli.commands.migrate import migrate
from taskli.commands.prune import prune
from taskli.commands.status import batch_actions
from taskli.commands.transfer import copy, move
from taskli.commands.trash import restore
from taskli.commands.views import list_view
from taskli.exceptions import StorageLockedError
from taskli.models.query import Filter
from taskli.storage.config import load_config, save_config
from taskli.storage.lists import load_list, save_list
from taskli.storage.lock import storage_lock
from utils import add_item, file_contents, resource_text


@contextmanager
def changed_on_lock(monkeypatch, change):
    @contextmanager
    def lock_then_change(storage_dir):
        with storage_lock(storage_dir):
            change(storage_dir)
            yield

    with monkeypatch.context() as patch:
        patch.setattr("taskli.commands._run.storage_lock", lock_then_change)
        patch.setattr("taskli.commands.views.storage_lock", lock_then_change)
        yield


def public_functions():
    functions = {}
    for info in pkgutil.iter_modules(commands.__path__):
        if info.name.startswith("_") or info.name == "result":
            continue
        module = importlib.import_module(f"taskli.commands.{info.name}")
        for name, func in inspect.getmembers(module, inspect.isfunction):
            if func.__module__ == module.__name__ and not name.startswith("_"):
                functions[name] = func

    return functions


class TestConcurrentChanges:
    def test_rename_keeps_config_changed_before_lock(
        self, taskli_env, monkeypatch
    ):
        set_config("default_list", "work")
        add("work", ["a"], {})

        def change(storage_dir):
            other = load_config(storage_dir)
            other.agenda_window = "today"
            save_config(storage_dir, other)

        with changed_on_lock(monkeypatch, change):
            rename("work", "office")

        saved = load_config(taskli_env)
        assert saved.default_list == "office"
        assert saved.agenda_window == "today"

    def test_auto_prune_keeps_item_added_before_lock(
        self, taskli_env, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("work", ["done", "open"], {})
        batch_actions("work", done=["1"])

        def add_late(storage_dir):
            task_list = load_list(storage_dir, "work")
            add_item(task_list, "late", item_id="9")
            save_list(storage_dir, task_list)

        with changed_on_lock(monkeypatch, add_late):
            list_view("work", Filter(), False)

        texts = [i.text for i in load_list(taskli_env, "work").items]
        assert texts == ["open", "late"]


class TestLocking:
    def test_every_changing_function_is_locked(self):
        unlocked = {
            # writes throwaway state.
            "record_view",
            # read-only, apart from auto_prune, which locks for itself.
            "agenda",
            "all_views",
            "check_reminders",
            "current_items",
            "delete_prompt",
            "display_settings",
            "find",
            "has_any_lists",
            "item_details",
            "last_view",
            "list_entries",
            "list_view",
            "open_items",
            "list_views",
            "storage_path",
            "storage_signature",
            "trash_entries",
            "view_flags",
        }

        assert {
            name
            for name, func in public_functions().items()
            if not hasattr(func, "__wrapped__")
        } == unlocked

    def test_only_migrate_and_undo_are_not_recorded(self):
        # both decorators lock, and the wrapper's code names the one used.
        assert {
            name
            for name, func in public_functions().items()
            if func.__code__.co_qualname.startswith("locked")
        } == {"migrate", "undo"}

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add("work", ["new"], {}),
            lambda config: set_list_color("work", "teal"),
            lambda config: edit("work", ["1"], {"text": "new"}),
            lambda config: batch_actions("work", remove=["1"]),
            lambda config: restore(["1"]),
            lambda config: move("work", "home", ["1"]),
            lambda config: copy("work", "home", ["1"]),
            lambda config: prune("work", False, True),
            lambda config: new_list("home", None),
            lambda config: rename("work", "office"),
            lambda config: delete_confirmed("work"),
            lambda config: set_config("auto_prune", "true"),
            lambda config: migrate(),
            lambda config: undo(),
        ],
        ids=[
            "add",
            "set-list-color",
            "edit",
            "batch-actions",
            "restore",
            "move",
            "copy",
            "prune",
            "new-list",
            "rename",
            "delete-confirmed",
            "set-config",
            "migrate",
            "undo",
        ],
    )
    def test_held_lock_changes_nothing(
        self, taskli_env, config, monkeypatch, command
    ):
        add("work", ["open", "done", "removed"], {})
        batch_actions("work", done=["2"])
        batch_actions("work", remove=["3"])
        (taskli_env / "old.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        before = file_contents(taskli_env)
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            with pytest.raises(StorageLockedError):
                command(config)

        assert file_contents(taskli_env) == before

        # the same call goes through once the lock is free, so the lock is
        # what stopped it.
        command(config)
        assert file_contents(taskli_env) != before

    def test_view_ignores_lock(self, taskli_env, config, monkeypatch):
        add("work", ["a"], {})
        batch_actions("work", done=["1"])
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            [view], _ = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["a"]

    def test_auto_prune_ignores_lock_without_done_items(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("work", ["a"], {})
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            [view], _ = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["a"]

    def test_auto_prune_needs_lock_for_done_items(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("work", ["open", "done"], {})
        batch_actions("work", done=["2"])
        before = file_contents(taskli_env)
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            with pytest.raises(StorageLockedError):
                list_view("work", Filter(), False)

        assert file_contents(taskli_env) == before

        list_view("work", Filter(), False)
        [item] = load_list(taskli_env, "work").items
        assert item.text == "open"

    def test_auto_prune_keeps_change_made_before_lock(
        self, taskli_env, config, monkeypatch
    ):
        @contextmanager
        def add_then_lock(storage_dir):
            task_list = load_list(storage_dir, "work")
            add_item(task_list, "late")
            save_list(storage_dir, task_list)
            with storage_lock(storage_dir):
                yield

        set_config("auto_prune", "true")
        add("work", ["open", "done"], {})
        batch_actions("work", done=["2"])
        monkeypatch.setattr(
            "taskli.commands.views.storage_lock", add_then_lock
        )

        [view], _ = list_view("work", Filter(), False)

        saved = load_list(taskli_env, "work")
        assert [item.text for item in view.items] == ["open", "late"]
        assert [item.text for item in saved.items] == ["open", "late"]
