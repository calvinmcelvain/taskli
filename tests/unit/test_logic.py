import inspect
import json
import os
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from taskli import logic
from taskli.env import NEXT_ID_FILE_NAME
from taskli.exceptions import (
    AmbiguousItemError,
    CorruptedTrashFileError,
    InvalidModifierValueError,
    ItemNotFoundError,
    NothingToUndoError,
    OutdatedListFileError,
    StorageLockedError,
    UndoConflictError,
    UndoInterruptedError,
)
from taskli.logic import (
    Change,
    CommandResult,
    add,
    agenda,
    all_views,
    batch_actions,
    check_reminders,
    copy,
    delete_confirmed,
    delete_prompt,
    edit,
    has_any_lists,
    item_details,
    last_view,
    list_entries,
    list_view,
    migrate,
    move,
    new_list,
    prune,
    record_view,
    rename,
    restore,
    set_config,
    set_list_color,
    storage_path,
    trash_entries,
    undo,
)
from taskli.models.attributes import Color, Priority, Status
from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from taskli.models.query import Filter
from taskli.models.trash import TrashEntry
from taskli.storage.config import config_file_path, load_config
from taskli.storage.ids import load_next_id
from taskli.storage.lists import list_file_path, load_list, save_list
from taskli.storage.lock import storage_lock
from taskli.storage.trash import load_trash, save_trash, trash_file_path
from utils import (
    add_item,
    add_subtask,
    priority_criterion,
    resource_text,
    tag_criterion,
)


@pytest.fixture
def config(taskli_env):
    return load_config(taskli_env)


def age_trash(storage_dir, days):
    trash = load_trash(storage_dir)
    for entry in trash.entries:
        entry.removed_at -= timedelta(days=days)
    save_trash(storage_dir, trash)


def trashed_texts():
    return [entry.item.text for entry in trash_entries()]


def file_contents(storage_dir):
    paths = [*storage_dir.glob("*.json"), *storage_dir.glob("*.next-id")]

    return {path.name: path.read_bytes() for path in paths}


def copy_file(storage_dir, name, new_name):
    contents = list_file_path(storage_dir, name).read_bytes()
    list_file_path(storage_dir, new_name).write_bytes(contents)


def link_list(storage_dir, name, target_name):
    target = list_file_path(storage_dir, target_name)
    list_file_path(storage_dir, name).symlink_to(target)


def relabel_newest_entry(storage_dir, list_name):
    trash = load_trash(storage_dir)
    trash.entries[0].list_name = list_name
    save_trash(storage_dir, trash)


def save_shared_id(storage_dir):
    work = TaskliList(name="work")
    add_item(work, "a", item_id="1")
    add_item(work, "b", item_id="1")
    add_item(work, "c", item_id="2")
    save_list(storage_dir, work)


def block_reads(monkeypatch, file_name):
    read_text = Path.read_text

    def fail_on_file(path, *args, **kwargs):
        if path.name == file_name:
            raise PermissionError("read refused")
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fail_on_file)


def ids_and_texts(storage_dir, name):
    return [(i.id, i.text) for i in load_list(storage_dir, name).items]


@contextmanager
def failing_writes(monkeypatch, file_name):
    replace = os.replace

    def fail_on_file(source, target):
        if target.name == file_name:
            raise OSError("disk full")
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr("taskli.storage.files.os.replace", fail_on_file)
        yield


def public_functions():
    return {
        name: func
        for name, func in inspect.getmembers(logic, inspect.isfunction)
        if func.__module__ == logic.__name__ and not name.startswith("_")
    }


class TestAdd:
    def test_creates_list_and_returns_result(self, taskli_env, config):
        result = add("work", ["task one"], {}, config)

        assert isinstance(result, CommandResult)
        assert result.exit_code == 0
        assert result.messages == ["added #1 to 'work'."]
        assert isinstance(result.item_view, TaskliList)
        assert len(result.item_view.items) == 1

    def test_one_message_per_item(self, taskli_env, config):
        result = add("work", ["a", "b"], {}, config)

        assert result.messages == [
            "added #1 to 'work'.",
            "added #2 to 'work'.",
        ]

    def test_rejects_bad_modifier_value(self, taskli_env, config):
        with pytest.raises(InvalidModifierValueError):
            add("work", ["x"], {"priority": "nonsense"}, config)

    def test_two_items_dont_share_tag_list(self, taskli_env, config):
        result = add("work", ["a", "b"], {"tags": ["t"]}, config)

        first, second = result.item_view.items
        assert first.tags is not second.tags
        assert first.tags == second.tags == ["t"]

    def test_auto_created_sublist_inherits_parent_color(
        self, taskli_env, config
    ):
        new_list("work", "blue", config)

        add("work.meetings", ["sync"], {}, config)

        assert load_list(taskli_env, "work.meetings").color is Color.BLUE

    def test_parent_id_nests_item(self, taskli_env, config):
        add("work", ["parent"], {}, config)

        result = add("work", ["child"], {}, config, parent_id="1")

        assert result.messages == ["added #1.1 to 'work'."]
        child = result.item_view.items[0].children[0]
        assert child.text == "child"
        assert child.id == "1.1"

    def test_records_one_change_per_item(self, taskli_env, config):
        config.sublist_delimiter = "/"

        result = add("work.sub", ["a", "b"], {}, config)

        assert all(isinstance(c, Change) for c in result.changes)
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [
            ("added", "1", "a", "work/sub"),
            ("added", "2", "b", "work/sub"),
        ]

    def test_change_path_is_post_sort(self, taskli_env, config):
        config.default_sort = "priority"
        add("work", ["parent"], {}, config)
        add("work", ["low"], {"priority": "low"}, config, parent_id="1")

        result = add(
            "work", ["high"], {"priority": "high"}, config, parent_id="1"
        )

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1.1", "high")
        ]

    def test_sorted_first_keeps_new_id(self, taskli_env, config):
        config.default_sort = "priority"
        add("work", ["low"], {"priority": "low"}, config)

        result = add("work", ["high"], {"priority": "high"}, config)

        assert result.messages == ["added #2 to 'work'."]
        assert ids_and_texts(taskli_env, "work") == [
            ("2", "high"),
            ("1", "low"),
        ]

    def test_ids_continue_across_lists(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)

        result = add("home", ["c"], {}, config)

        assert result.messages == ["added #3 to 'home'."]

    def test_subtask_uses_no_global_id(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = add("work", ["next"], {}, config)

        assert result.messages == ["added #2 to 'work'."]

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: batch_actions("work", config, remove=["2"]),
            lambda config: prune("work", False, True, config),
            lambda config: delete_confirmed("work", config),
        ],
        ids=["removed", "pruned", "deleted"],
    )
    def test_never_reuses_id(self, taskli_env, config, command):
        add("work", ["a", "b"], {}, config)
        batch_actions("work", config, done=["2"])
        command(config)

        result = add("home", ["c"], {}, config)

        assert result.messages == ["added #3 to 'home'."]

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: batch_actions("work", config, remove=["2"]),
            lambda config: prune("work", False, True, config),
            lambda config: edit("work", ["2"], {}, config, parent_id="1"),
            lambda config: delete_confirmed("work", config),
        ],
        ids=["removed", "pruned", "nested", "deleted"],
    )
    def test_never_reuses_id_after_lost_counter(
        self, taskli_env, config, command
    ):
        add("work", ["a", "b"], {}, config)
        batch_actions("work", config, done=["2"])
        (taskli_env / ".taskli.next-id").unlink()
        command(config)

        # an item still in the trash would keep its id in use.
        trash_file_path(taskli_env).unlink(missing_ok=True)

        result = add("home", ["c"], {}, config)

        assert result.messages == ["added #3 to 'home'."]

    def test_parent_id_finds_list(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = add(None, ["child"], {}, config, parent_id="2")

        assert result.messages == ["added #2.1 to 'home'."]
        assert result.item_view.name == "home"
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["child"]

    def test_missing_parent_in_any_list_raises(self, taskli_env, config):
        add("work", ["a"], {}, config)
        before = file_contents(taskli_env)

        with pytest.raises(ItemNotFoundError, match="no item with id 9\\.$"):
            add(None, ["child"], {}, config, parent_id="9")

        assert file_contents(taskli_env) == before


class TestEdit:
    def test_updates_item_text(self, taskli_env, config):
        add("work", ["old"], {}, config)

        result = edit("work", ["1"], {"text": "new"}, config)

        assert result.exit_code == 0
        assert result.messages == ["updated #1 in 'work'."]
        assert result.item_view.items[0].text == "new"

    def test_add_tag_appends_to_existing_tags(self, taskli_env, config):
        add("work", ["x"], {"tags": ["a"]}, config)

        result = edit("work", ["1"], {"add_tag": ["b"]}, config)

        assert result.item_view.items[0].tags == ["a", "b"]

    def test_records_updated_change(self, taskli_env, config):
        add("work", ["old"], {}, config)

        result = edit("work", ["1"], {"text": "new"}, config)

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("updated", "1", "new", "work")]
        assert load_list(taskli_env, "work").items[0].text == "new"

    def test_parent_id_change_has_nested_id(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)

        result = edit("work", ["2"], {"text": "b2"}, config, parent_id="1")

        assert result.messages == ["updated #1.1 in 'work'."]
        assert [(c.item_id, c.text) for c in result.changes] == [("1.1", "b2")]

    def test_several_ids_keep_user_order(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)

        result = edit("work", ["3", "1"], {"priority": "high"}, config)

        assert result.exit_code == 0
        assert result.warnings == []
        assert result.messages == [
            "updated #3 in 'work'.",
            "updated #1 in 'work'.",
        ]
        assert [(c.action, c.item_id, c.text) for c in result.changes] == [
            ("updated", "3", "c"),
            ("updated", "1", "a"),
        ]
        items = load_list(taskli_env, "work").items
        assert [item.priority for item in items] == [
            Priority.HIGH,
            Priority.MEDIUM,
            Priority.HIGH,
        ]

    def test_items_dont_share_tag_list(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)

        result = edit("work", ["1", "2"], {"tags": ["t"]}, config)

        first, second = result.item_view.items
        assert first.tags is not second.tags
        assert first.tags == second.tags == ["t"]

    def test_duplicate_id_acts_once(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = edit("work", ["1", "1"], {"priority": "high"}, config)

        assert result.exit_code == 0
        assert result.messages == ["updated #1 in 'work'."]
        assert len(result.changes) == 1
        assert result.warnings == []

    def test_missing_id_among_several_warns(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)

        result = edit("work", ["1", "99", "2"], {"priority": "high"}, config)

        assert result.exit_code == 1
        assert result.messages == [
            "updated #1 in 'work'.",
            "updated #2 in 'work'.",
        ]
        assert len(result.warnings) == 1
        assert "99" in result.warnings[0]
        items = load_list(taskli_env, "work").items
        assert all(item.priority is Priority.HIGH for item in items)

    def test_single_missing_id_raises(self, taskli_env, config):
        add("work", ["a"], {}, config)

        with pytest.raises(ItemNotFoundError, match="no item with id 99"):
            edit("work", ["99"], {"priority": "high"}, config)

    def test_bad_value_changes_nothing(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)

        with pytest.raises(InvalidModifierValueError):
            edit(
                "work",
                ["1", "2"],
                {"tags": ["t"], "priority": "nonsense"},
                config,
            )

        items = load_list(taskli_env, "work").items
        assert all(item.tags == [] for item in items)
        assert all(item.priority is Priority.MEDIUM for item in items)

    def test_bad_value_wins_over_missing_id(self, taskli_env, config):
        add("work", ["a"], {}, config)

        with pytest.raises(InvalidModifierValueError):
            edit("work", ["99"], {"priority": "nonsense"}, config)

    def test_edits_across_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = edit(None, ["1", "2"], {"priority": "high"}, config)

        assert result.exit_code == 0
        assert result.messages == [
            "updated #1 in 'work'.",
            "updated #2 in 'home'.",
        ]
        assert result.item_view is None
        assert [view.name for view in result.tree_view] == ["work", "home"]
        for name in ("work", "home"):
            [item] = load_list(taskli_env, name).items
            assert item.priority is Priority.HIGH

    def test_missing_id_across_lists_warns(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = edit(None, ["1", "99", "2"], {"text": "new"}, config)

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 99."]
        assert ids_and_texts(taskli_env, "work") == [("1", "new")]
        assert ids_and_texts(taskli_env, "home") == [("2", "new")]

    def test_nests_under_parent_in_other_list(self, taskli_env, config):
        config.sublist_delimiter = "/"
        add("work.sub", ["a"], {}, config)
        add("home", ["parent"], {}, config)
        add("home", ["first"], {}, config, parent_id="2")
        batch_actions("work.sub", config, done=["1"])

        result = edit(None, ["1"], {"text": "new"}, config, parent_id="2")

        assert result.exit_code == 0
        assert result.warnings == [
            "moved #1 from 'work/sub' to 'home' as #2.1."
        ]
        assert result.messages == ["updated #2.1 in 'home'."]
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("updated", "2.1", "new", "home")]
        assert [view.name for view in result.tree_view] == ["home", "work.sub"]
        assert load_list(taskli_env, "work.sub").items == []

        # the older item sorts first by creation time.
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["new", "first"]
        assert parent.children[0].status is Status.DONE

    def test_interrupted_nest_keeps_item(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {}, config)
        add("home", ["parent"], {}, config)

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(OSError, match="disk full"):
                edit(None, ["1"], {}, config, parent_id="2")

        assert ids_and_texts(taskli_env, "work") == [("1", "a")]
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["a"]

    def test_nested_id_is_retired(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)
        edit(None, ["2"], {}, config, parent_id="1")

        result = add("work", ["c"], {}, config)

        assert result.messages == ["added #3 to 'work'."]

    @pytest.mark.parametrize(
        ("list_name", "parent_id", "error"),
        [
            ("work", "2", ItemNotFoundError),
            (None, "99", ItemNotFoundError),
            (None, "2", AmbiguousItemError),
        ],
        ids=["outside-named-list", "missing", "ambiguous"],
    )
    def test_bad_parent_changes_nothing(
        self, taskli_env, config, list_name, parent_id, error
    ):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)
        copy_file(taskli_env, "home", "away")
        before = file_contents(taskli_env)

        with pytest.raises(error, match=f"id {parent_id}\\b"):
            edit(
                list_name,
                ["1"],
                {"text": "new"},
                config,
                parent_id=parent_id,
            )

        assert file_contents(taskli_env) == before

    def test_unnested_subtask_gets_new_id(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")
        add("home", ["other"], {}, config)

        result = edit(None, ["1.1"], {}, config, parent_id="")

        assert result.messages == ["updated #3 in 'work'."]
        assert result.item_view.items[0].children == []
        assert ids_and_texts(taskli_env, "work") == [
            ("1", "parent"),
            ("3", "child"),
        ]

    def test_unnested_root_keeps_id(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)

        result = edit("work", ["1"], {}, config, parent_id="")

        assert result.messages == ["updated #1 in 'work'."]
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]


class TestMarkDone:
    def test_marks_and_returns_view(self, taskli_env, config):
        add("work", ["task"], {}, config)

        result = batch_actions("work", config, done=["1"])

        assert result.exit_code == 0
        assert result.messages == ["marked #1 done in 'work'."]
        assert result.item_view.items[0].status is Status.DONE

    def test_missing_id_taints_exit_and_warns(self, taskli_env, config):
        add("work", ["task"], {}, config)

        result = batch_actions("work", config, done=["1", "99"])

        assert result.exit_code == 1
        assert result.messages == ["marked #1 done in 'work'."]
        assert len(result.warnings) == 1
        assert "99" in result.warnings[0]

    def test_marks_nested_path_partial_success(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = batch_actions("work", config, done=["1.1", "1.9"])

        assert result.exit_code == 1
        assert result.messages == ["marked #1.1 done in 'work'."]
        assert len(result.warnings) == 1
        assert result.item_view.items[0].children[0].status is Status.DONE

    def test_marks_ancestor_and_descendant_both(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = batch_actions("work", config, done=["1", "1.1"])

        assert result.exit_code == 0
        assert result.messages == [
            "marked #1 done in 'work'.",
            "marked #1.1 done in 'work'.",
        ]
        parent = result.item_view.items[0]
        assert parent.status is Status.DONE
        assert parent.children[0].status is Status.DONE


class TestMarkUndone:
    def test_resets_status_to_todo(self, taskli_env, config):
        add("work", ["task"], {}, config)
        batch_actions("work", config, done=["1"])

        result = batch_actions("work", config, undone=["1"])

        assert result.item_view.items[0].status is Status.TODO


class TestMarkInProgress:
    def test_sets_status(self, taskli_env, config):
        add("work", ["task"], {}, config)

        result = batch_actions("work", config, in_progress=["1"])

        assert result.item_view.items[0].status is Status.IN_PROGRESS


class TestRemoveItems:
    def test_removes_named_ids(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)

        result = batch_actions("work", config, remove=["1", "2"])

        assert result.exit_code == 0
        assert [item.text for item in result.item_view.items] == ["c"]

    def test_missing_id_taints_exit(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = batch_actions("work", config, remove=["99"])

        assert result.exit_code == 1
        assert len(result.warnings) == 1

    def test_removes_nested_path(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = batch_actions("work", config, remove=["1.1"])

        assert result.exit_code == 0
        assert result.messages == ["removed #1.1 from 'work'."]
        assert result.item_view.items[0].children == []

    def test_non_adjacent_ids_keep_user_order(self, taskli_env, config):
        add("work", ["a", "b", "c", "d"], {}, config)

        result = batch_actions("work", config, remove=["1", "3"])

        assert result.exit_code == 0
        assert [item.text for item in result.item_view.items] == ["b", "d"]
        assert result.messages == [
            "removed #1 from 'work'.",
            "removed #3 from 'work'.",
        ]

    def test_duplicate_id_acts_once(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)

        result = batch_actions("work", config, remove=["1", "1"])

        assert result.exit_code == 0
        assert [item.text for item in result.item_view.items] == ["b", "c"]
        assert len(result.messages) == 1
        assert result.warnings == []

    def test_ancestor_covers_descendant(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = batch_actions("work", config, remove=["1", "1.1"])

        assert result.exit_code == 0
        assert result.messages == ["removed #1 from 'work'."]
        assert result.item_view.items == []
        assert result.warnings == []

    def test_ancestor_covers_descendant_reverse(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = batch_actions("work", config, remove=["1.1", "1"])

        assert result.exit_code == 0
        assert result.messages == ["removed #1 from 'work'."]
        assert result.item_view.items == []

    def test_subtree_goes_to_trash(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="2")

        batch_actions("work", config, remove=["2"])

        [entry] = trash_entries()
        assert entry.item.id == "2"
        assert entry.item.text == "parent"
        assert [child.text for child in entry.item.children] == ["child"]
        assert entry.list_name == "work"

        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["a"]

    def test_trash_keeps_pre_removal_paths(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["a", "b", "c", "d"], {}, config, parent_id="1")

        batch_actions("work", config, remove=["1.1", "1.3"])
        batch_actions("work", config, remove=["1.1"])

        assert [(e.item.id, e.item.text) for e in trash_entries()] == [
            ("1.1", "b"),
            ("1.1", "a"),
            ("1.3", "c"),
        ]

    def test_other_items_keep_ids(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)

        batch_actions("work", config, remove=["1"])

        assert ids_and_texts(taskli_env, "work") == [("2", "b"), ("3", "c")]

    def test_missing_id_writes_no_trash(self, taskli_env, config):
        add("work", ["a"], {}, config)

        batch_actions("work", config, remove=["99"])

        assert not trash_file_path(taskli_env).exists()

    def test_corrupted_trash_leaves_list_untouched(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)
        list_path = list_file_path(taskli_env, "work")
        before = list_path.read_text()
        trash_file_path(taskli_env).write_text("not json")

        with pytest.raises(CorruptedTrashFileError):
            batch_actions("work", config, remove=["1"])

        assert list_path.read_text() == before


class TestTrashEntries:
    def test_empty_without_trash_file(self, taskli_env):
        assert trash_entries() == []

    def test_newest_removal_first(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)
        batch_actions("work", config, remove=["1"])
        batch_actions("home", config, remove=["2"])

        entries = trash_entries()

        assert all(isinstance(entry, TrashEntry) for entry in entries)
        assert [(e.item.text, e.list_name) for e in entries] == [
            ("b", "home"),
            ("a", "work"),
        ]

    def test_expired_entry_kept_until_next_write(self, taskli_env, config):
        add("work", ["old", "new"], {}, config)
        batch_actions("work", config, remove=["1"])
        age_trash(taskli_env, 31)

        assert trashed_texts() == ["old"]

        batch_actions("work", config, remove=["2"])

        assert trashed_texts() == ["new"]

    def test_never_reuses_expired_id_after_lost_counter(
        self, taskli_env, config
    ):
        add("work", ["new", "old"], {}, config)
        batch_actions("work", config, remove=["2"])
        age_trash(taskli_env, 31)
        (taskli_env / ".taskli.next-id").unlink()
        batch_actions("work", config, remove=["1"])
        assert trashed_texts() == ["new"]

        result = add("work", ["c"], {}, config)

        assert result.messages == ["added #3 to 'work'."]

    def test_zero_retention_keeps_entries(self, taskli_env, config):
        config.trash_retention_days = 0
        add("work", ["old", "new"], {}, config)
        batch_actions("work", config, remove=["1"])
        age_trash(taskli_env, 1000)

        batch_actions("work", config, remove=["2"])

        assert trashed_texts() == ["new", "old"]


class TestRestore:
    def test_brings_back_item_unchanged(self, taskli_env, config):
        modifiers = {
            "priority": "high",
            "tags": ["urgent"],
            "due_date": "01-15-2026",
            "description": "the details",
        }
        add("work", ["parent"], modifiers, config)
        add("work", ["child"], {}, config, parent_id="1")
        batch_actions("work", config, in_progress=["1"])
        batch_actions("work", config, done=["1.1"])
        [original] = load_list(taskli_env, "work").items
        batch_actions("work", config, remove=["1"])

        restore(["1"], config)

        [restored] = load_list(taskli_env, "work").items
        assert restored.status is Status.IN_PROGRESS
        assert restored.description == "the details"
        assert restored.due_date == original.due_date
        assert restored.created_at == original.created_at
        assert restored.modified_at == original.modified_at

        [child] = restored.children
        assert child.text == "child"
        assert child.status is Status.DONE
        assert child.completed_at == original.children[0].completed_at
        assert child.completed_at is not None

    def test_reports_and_empties_trash(self, taskli_env, config):
        config.sublist_delimiter = "/"
        add("work.sub", ["a"], {}, config)
        batch_actions("work.sub", config, remove=["1"])

        result = restore(["1"], config)

        assert isinstance(result, CommandResult)
        assert result.exit_code == 0
        assert result.warnings == []
        assert result.messages == ["restored #1 to 'work/sub'."]
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("restored", "1", "a", "work/sub")]
        assert [tl.name for tl in result.tree_view] == ["work.sub"]
        assert trash_entries() == []

    def test_finds_renumbered_parent(self, taskli_env, config):
        add("work", ["root"], {}, config)
        add("work", ["first", "parent"], {}, config, parent_id="1")
        add("work", ["child"], {}, config, parent_id="1.2")
        batch_actions("work", config, remove=["1.2.1"])
        batch_actions("work", config, remove=["1.1"])

        result = restore(["2"], config)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1.1.1", "child")
        ]
        [root] = load_list(taskli_env, "work").items
        [parent] = root.children
        assert parent.text == "parent"
        assert [child.text for child in parent.children] == ["child"]

    def test_item_gets_old_id_back(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)
        batch_actions("work", config, remove=["1"])
        add("work", ["c"], {}, config)

        result = restore(["1"], config)

        assert result.messages == ["restored #1 to 'work'."]
        assert ids_and_texts(taskli_env, "work") == [
            ("1", "a"),
            ("2", "b"),
            ("3", "c"),
        ]

    def test_used_id_is_replaced(self, taskli_env, config):
        add("work", ["a"], {}, config)
        batch_actions("work", config, remove=["1"])
        home = TaskliList(name="home")
        add_item(home, "other", item_id="1")
        save_list(taskli_env, home)

        result = restore(["1"], config)

        assert result.messages == ["restored #2 to 'work'."]
        assert ids_and_texts(taskli_env, "work") == [("2", "a")]
        assert ids_and_texts(taskli_env, "home") == [("1", "other")]

    def test_id_shared_in_one_call_is_replaced(self, taskli_env, config):
        add("work", ["a"], {}, config)
        copy_file(taskli_env, "work", "home")
        batch_actions("work", config, remove=["1"])
        batch_actions("home", config, remove=["1"])

        result = restore(["1", "2"], config)

        assert [(c.item_id, c.list_name) for c in result.changes] == [
            ("1", "home"),
            ("2", "work"),
        ]

    def test_migrated_trash(self, taskli_env, config):
        (taskli_env / "inbox.json").write_text(resource_text("list_v1.json"))
        trash_file_path(taskli_env).write_text(resource_text("trash_v1.json"))
        assert "migrated 'trash'." in migrate().messages

        result = restore(["1", "2"], config)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("4", "plan the offsite"),
            ("1.2", "announce the release"),
        ]
        items = load_list(taskli_env, "inbox").items
        assert [item.id for item in items] == ["1", "2", "3", "4"]
        assert [child.id for child in items[3].children] == ["4.1"]

    def test_parent_gone_goes_to_top_level(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")
        batch_actions("work", config, remove=["1.1"])
        batch_actions("work", config, remove=["1"])

        result = restore(["2"], config)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("2", "child")
        ]
        assert trashed_texts() == ["parent"]

    @pytest.mark.parametrize(
        "numbers",
        [["1", "2"], ["2", "1"], ["2", "1", "2"]],
        ids=["trash-order", "reversed", "repeated"],
    )
    def test_parent_and_child_end_up_nested(self, taskli_env, config, numbers):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")
        batch_actions("work", config, remove=["1.1"])
        batch_actions("work", config, remove=["1"])

        result = restore(numbers, config)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1", "parent"),
            ("1.1", "child"),
        ]
        [parent] = load_list(taskli_env, "work").items
        assert [child.text for child in parent.children] == ["child"]

    def test_unknown_number_writes_nothing(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)
        batch_actions("work", config, remove=["1"])
        age_trash(taskli_env, 31)
        paths = [
            list_file_path(taskli_env, "work"),
            trash_file_path(taskli_env),
        ]
        before = [path.read_text() for path in paths]

        result = restore(["9"], config)

        assert result.exit_code == 1
        assert result.warnings == ["no item numbered 9 in the trash."]
        assert result.messages == []
        assert result.changes == []
        assert result.tree_view is None
        assert [path.read_text() for path in paths] == before

    def test_unknown_number_among_valid_warns(self, taskli_env, config):
        add("work", ["a"], {}, config)
        batch_actions("work", config, remove=["1"])

        result = restore(["9", "1"], config)

        assert result.exit_code == 1
        assert result.warnings == ["no item numbered 9 in the trash."]
        assert result.messages == ["restored #1 to 'work'."]
        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["a"]

    def test_recreates_deleted_list(self, taskli_env, config):
        add("work.sub", ["a"], {}, config)
        batch_actions("work.sub", config, remove=["1"])
        delete_confirmed("work", config)

        restore(["1"], config)

        assert [name for name, _ in list_entries()] == ["work", "work.sub"]
        items = load_list(taskli_env, "work.sub").items
        assert [item.text for item in items] == ["a"]

    def test_several_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)
        add("home", ["c"], {}, config)
        batch_actions("work", config, remove=["1", "2"])
        batch_actions("home", config, remove=["3"])

        result = restore(["1", "2", "3"], config)

        assert [tl.name for tl in result.tree_view] == ["home", "work"]
        assert [(c.item_id, c.text, c.list_name) for c in result.changes] == [
            ("3", "c", "home"),
            ("1", "a", "work"),
            ("2", "b", "work"),
        ]
        assert len(load_list(taskli_env, "home").items) == 1
        assert len(load_list(taskli_env, "work").items) == 2

    def test_respects_default_sort(self, taskli_env, config):
        config.default_sort = "priority"
        add("work", ["low task"], {"priority": "low"}, config)
        add("work", ["high task"], {"priority": "high"}, config)
        batch_actions("work", config, remove=["2"])

        result = restore(["1"], config)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("2", "high task")
        ]
        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["high task", "low task"]

    def test_follows_renamed_list(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work.sub", ["b"], {}, config)
        batch_actions("work", config, remove=["1"])
        batch_actions("work.sub", config, remove=["2"])
        rename("work", "office", config)

        restore(["1", "2"], config)

        assert [name for name, _ in list_entries()] == ["office", "office.sub"]
        [item] = load_list(taskli_env, "office").items
        [sub_item] = load_list(taskli_env, "office.sub").items
        assert item.text == "a"
        assert sub_item.text == "b"

    def test_expired_entry_restores_and_purges_rest(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)
        batch_actions("work", config, remove=["1", "2"])
        age_trash(taskli_env, 31)

        result = restore(["1"], config)

        assert result.exit_code == 0
        assert [c.text for c in result.changes] == ["a"]
        assert trash_entries() == []

    def test_one_list_in_two_spellings(self, case_insensitive_env, config):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)
        batch_actions("work", config, remove=["1"])
        batch_actions("work", config, remove=["2"])
        relabel_newest_entry(case_insensitive_env, "Work")

        result = restore(["1", "2"], config)

        assert [tl.name for tl in result.tree_view] == ["work"]
        assert ids_and_texts(case_insensitive_env, "work") == [
            ("1", "a"),
            ("2", "b"),
        ]

    def test_symlinked_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)
        link_list(taskli_env, "home", "work")
        batch_actions("work", config, remove=["1"])
        batch_actions("work", config, remove=["2"])
        relabel_newest_entry(taskli_env, "home")

        result = restore(["1", "2"], config)

        assert len(result.tree_view) == 1
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]


class TestBatchActions:
    def test_marks_run_before_removals(self, taskli_env, config):
        add("work", ["a", "b", "c", "d"], {}, config)

        result = batch_actions(
            "work", config, done=["1"], in_progress=["2"], remove=["4"]
        )

        assert result.exit_code == 0
        assert result.messages == [
            "marked #1 done in 'work'.",
            "marked #2 in progress in 'work'.",
            "removed #4 from 'work'.",
        ]
        items = result.item_view.items
        assert [item.text for item in items] == ["a", "b", "c"]
        assert items[0].status is Status.DONE
        assert items[1].status is Status.IN_PROGRESS

    def test_missing_id_taints_exit_other_groups_applied(
        self, taskli_env, config
    ):
        add("work", ["a", "b"], {}, config)

        result = batch_actions("work", config, done=["1"], remove=["99"])

        assert result.exit_code == 1
        assert result.messages == ["marked #1 done in 'work'."]
        assert len(result.warnings) == 1
        assert result.item_view.items[0].status is Status.DONE

    def test_ancestor_removal_after_descendant_mark(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        result = batch_actions("work", config, done=["1.1"], remove=["1"])

        assert result.exit_code == 0
        assert result.messages == [
            "marked #1.1 done in 'work'.",
            "removed #1 from 'work'.",
        ]
        assert result.item_view.items == []

    def test_empty_call_is_noop(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = batch_actions("work", config)

        assert result.exit_code == 0
        assert result.messages == []
        assert [item.text for item in result.item_view.items] == ["a"]

    def test_removal_changes_keep_given_paths(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)

        result = batch_actions("work", config, remove=["1", "2"])

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [
            ("removed", "1", "a", "work"),
            ("removed", "2", "b", "work"),
        ]

    def test_mark_changes_carry_labels(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)
        batch_actions("work", config, done=["3"])

        result = batch_actions(
            "work", config, done=["1"], in_progress=["2"], undone=["3"]
        )

        assert [(c.action, c.item_id, c.text) for c in result.changes] == [
            ("done", "1", "a"),
            ("in progress", "2", "b"),
            ("not done", "3", "c"),
        ]

    def test_missing_id_records_no_change(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = batch_actions("work", config, done=["1", "99"])

        assert [(c.action, c.item_id) for c in result.changes] == [
            ("done", "1")
        ]

    def test_trash_keeps_mark_from_same_call(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        batch_actions("work", config, done=["1.1"], remove=["1"])

        [entry] = trash_entries()
        assert entry.item.status is Status.TODO
        assert entry.item.children[0].status is Status.DONE

    def test_marks_ignore_corrupted_trash(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)
        trash_path = trash_file_path(taskli_env)
        trash_path.write_text("not json")

        result = batch_actions(
            "work", config, done=["1"], in_progress=["2"], undone=["3"]
        )

        assert result.exit_code == 0
        assert len(result.changes) == 3
        assert trash_path.read_text() == "not json"

    def test_acts_across_lists(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)
        add("home", ["c", "d"], {}, config)

        result = batch_actions(
            None, config, done=["1"], in_progress=["4"], remove=["2", "3"]
        )

        assert result.exit_code == 0
        assert result.messages == [
            "marked #1 done in 'work'.",
            "marked #4 in progress in 'home'.",
            "removed #2 from 'work'.",
            "removed #3 from 'home'.",
        ]
        assert result.item_view is None
        assert [view.name for view in result.tree_view] == ["work", "home"]
        [work_item] = load_list(taskli_env, "work").items
        [home_item] = load_list(taskli_env, "home").items
        assert work_item.status is Status.DONE
        assert home_item.status is Status.IN_PROGRESS
        assert [(e.item.id, e.list_name) for e in trash_entries()] == [
            ("2", "work"),
            ("3", "home"),
        ]

    def test_partial_success_across_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = batch_actions(None, config, done=["1", "99"], remove=["2"])

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 99."]
        assert [(c.action, c.item_id) for c in result.changes] == [
            ("done", "1"),
            ("removed", "2"),
        ]
        assert load_list(taskli_env, "home").items == []

    def test_views_only_touched_list(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = batch_actions(None, config, done=["2"])

        assert result.item_view.name == "home"
        assert result.tree_view is None

    def test_no_view_when_nothing_found(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = batch_actions(None, config, done=["99"])

        assert result.exit_code == 1
        assert result.item_view is None
        assert result.tree_view is None


class TestLookup:
    def test_named_list_limits_search(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = batch_actions("work", config, done=["2"])

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 2 in list 'work'."]
        assert result.item_view.name == "work"
        [item] = load_list(taskli_env, "home").items
        assert item.status is Status.TODO

    def test_ambiguous_id_warns(self, taskli_env, config):
        add("work", ["a"], {}, config)
        copy_file(taskli_env, "work", "home")
        add("other", ["b"], {}, config)

        result = batch_actions(None, config, done=["1", "2"])

        assert result.exit_code == 1
        assert result.warnings == [
            "id 1 is in more than one list ('home', 'work'); "
            "give LIST to pick one."
        ]
        assert [(c.item_id, c.list_name) for c in result.changes] == [
            ("2", "other")
        ]

    def test_ambiguous_id_works_with_list(self, taskli_env, config):
        add("work", ["a"], {}, config)
        copy_file(taskli_env, "work", "home")

        result = batch_actions("home", config, done=["1"])

        assert result.messages == ["marked #1 done in 'home'."]
        [work_item] = load_list(taskli_env, "work").items
        [home_item] = load_list(taskli_env, "home").items
        assert work_item.status is Status.TODO
        assert home_item.status is Status.DONE

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add(None, ["new"], {}, config, parent_id="99"),
            lambda config: edit(None, ["1", "99"], {"text": "new"}, config),
            lambda config: edit(None, ["1"], {}, config, parent_id="99"),
            lambda config: batch_actions(
                None, config, done=["99"], remove=["1"]
            ),
            lambda config: move(None, "new", ["1", "99"], config),
            lambda config: copy(None, "new", ["1", "99"], config),
            lambda config: item_details(None, "99"),
        ],
        ids=[
            "add",
            "edit",
            "edit-parent",
            "batch-actions",
            "move",
            "copy",
            "item-details",
        ],
    )
    def test_outdated_list_changes_nothing(self, taskli_env, config, command):
        add("work", ["a"], {}, config)
        (taskli_env / "old.json").write_text(resource_text("list_v1.json"))
        before = file_contents(taskli_env)

        with pytest.raises(OutdatedListFileError, match="tk --migrate"):
            command(config)

        assert file_contents(taskli_env) == before

    @pytest.mark.parametrize(
        "contents",
        ["not json", resource_text("list_v1.json")],
        ids=["corrupted", "outdated"],
    )
    def test_unloadable_list_ignored_when_found(
        self, taskli_env, config, contents
    ):
        add("work", ["a"], {}, config)
        (taskli_env / "broken.json").write_text(contents)

        result = batch_actions(None, config, done=["1"])

        assert result.exit_code == 0
        assert result.warnings == []

    def test_corrupted_list_warns_when_missing(self, taskli_env, config):
        add("work", ["a"], {}, config)
        (taskli_env / "broken.json").write_text("not json")

        result = batch_actions(None, config, done=["1", "99"])

        assert result.exit_code == 1
        assert result.messages == ["marked #1 done in 'work'."]
        assert result.warnings == [
            "no item with id 99.",
            "list 'broken' could not be loaded, so it was not searched.",
        ]

    def test_corrupted_list_ignored_with_list(self, taskli_env, config):
        add("work", ["a"], {}, config)
        (taskli_env / "broken.json").write_text("not json")

        result = batch_actions("work", config, done=["99"])

        assert result.warnings == ["no item with id 99 in list 'work'."]

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add(None, ["new"], {}, config, parent_id="99"),
            lambda config: edit(None, ["99"], {"text": "new"}, config),
            lambda config: item_details(None, "99"),
        ],
        ids=["add", "edit", "item-details"],
    )
    def test_single_id_error_names_corrupted_list(
        self, taskli_env, config, command
    ):
        (taskli_env / "broken.json").write_text("not json")

        with pytest.raises(ItemNotFoundError, match="id 99.*'broken'"):
            command(config)

    def test_unreadable_list_warns_when_missing(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)
        block_reads(monkeypatch, "home.json")

        result = batch_actions(None, config, done=["1", "2"])

        assert result.messages == ["marked #1 done in 'work'."]
        assert result.warnings == [
            "no item with id 2.",
            "list 'home' could not be loaded, so it was not searched.",
        ]

    @pytest.mark.parametrize("list_name", ["work", None])
    def test_id_shared_in_one_list_warns(self, taskli_env, config, list_name):
        save_shared_id(taskli_env)

        result = batch_actions(list_name, config, done=["1", "2"])

        assert result.exit_code == 1
        assert result.warnings == [
            "id 1 is used more than once in list 'work'; "
            "give each item its own id in the list's file."
        ]
        assert [(c.item_id, c.text) for c in result.changes] == [("2", "c")]

    @pytest.mark.parametrize("list_name", ["work", None])
    @pytest.mark.parametrize(
        "command",
        [
            lambda name, config: add(name, ["x"], {}, config, parent_id="1"),
            lambda name, config: edit(name, ["1"], {"text": "x"}, config),
            lambda name, config: edit(name, ["2"], {}, config, "1"),
            lambda name, config: item_details(name, "1"),
        ],
        ids=["add", "edit", "edit-parent", "item-details"],
    )
    def test_single_id_shared_in_one_list_raises(
        self, taskli_env, config, list_name, command
    ):
        save_shared_id(taskli_env)
        before = file_contents(taskli_env)

        with pytest.raises(AmbiguousItemError, match="more than once"):
            command(list_name, config)

        assert file_contents(taskli_env) == before


class TestMove:
    def test_moves_and_returns_target_view(self, taskli_env, config):
        add("src", ["task"], {}, config)

        result = move("src", "dst", [], config)

        assert result.item_view.name == "dst"
        assert [i.text for i in result.item_view.items] == ["task"]
        assert load_list(taskli_env, "src").items == []

    def test_missing_id_taints_exit_and_moves_rest(self, taskli_env, config):
        add("src", ["task"], {}, config)

        result = move("src", "dst", ["1", "99"], config)

        assert result.exit_code == 1
        assert len(result.messages) == 1
        assert len(result.warnings) == 1
        assert load_list(taskli_env, "src").items == []

    def test_duplicate_id_moves_once(self, taskli_env, config):
        add("src", ["a", "b"], {}, config)

        result = move("src", "dst", ["1", "1"], config)

        assert len(result.messages) == 1
        assert len(load_list(taskli_env, "dst").items) == 1

    def test_nested_path_partial_success(self, taskli_env, config):
        add("src", ["parent"], {}, config)
        add("src", ["child"], {}, config, parent_id="1")

        result = move("src", "dst", ["1.1", "1.9"], config)

        assert result.exit_code == 1
        assert len(result.messages) == 1
        assert len(result.warnings) == 1
        assert [i.text for i in load_list(taskli_env, "dst").items] == [
            "child"
        ]
        assert load_list(taskli_env, "src").items[0].children == []

    def test_ancestor_and_child_moves_once(self, taskli_env, config):
        add("src", ["parent"], {}, config)
        add("src", ["child"], {}, config, parent_id="1")

        result = move("src", "dst", ["1", "1.1"], config)

        assert result.exit_code == 0
        assert len(result.messages) == 1
        assert load_list(taskli_env, "src").items == []

        target = load_list(taskli_env, "dst")
        assert [i.text for i in target.items] == ["parent"]
        assert [c.text for c in target.items[0].children] == ["child"]

    def test_change_has_target_path(self, taskli_env, config):
        config.sublist_delimiter = "/"
        add("dst.sub", ["existing"], {}, config)
        add("src", ["task"], {}, config)

        result = move("src", "dst.sub", ["2"], config)

        assert result.messages == ["moved #2 from 'src' to 'dst/sub'."]
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("moved", "2", "task", "dst/sub")]

    def test_keeps_id_and_status(self, taskli_env, config):
        add("src", ["task"], {}, config)
        batch_actions("src", config, done=["1"])
        [original] = load_list(taskli_env, "src").items

        move(None, "dst", ["1"], config)

        [moved] = load_list(taskli_env, "dst").items
        assert moved.id == "1"
        assert moved.status is Status.DONE
        assert moved.completed_at == original.completed_at

    def test_subtask_gets_new_id(self, taskli_env, config):
        add("src", ["parent"], {}, config)
        add("src", ["a", "b"], {}, config, parent_id="1")

        result = move(None, "dst", ["1.1", "1.2"], config)

        assert result.messages == [
            "moved #1.1 from 'src' to 'dst'.",
            "moved #1.2 from 'src' to 'dst'.",
        ]
        assert ids_and_texts(taskli_env, "dst") == [("2", "a"), ("3", "b")]

    def test_moves_from_several_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)
        add("dst", ["c"], {}, config)

        result = move(None, "dst", ["1", "2", "99"], config)

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 99."]
        assert result.messages == [
            "moved #1 from 'work' to 'dst'.",
            "moved #2 from 'home' to 'dst'.",
        ]
        assert result.item_view.name == "dst"
        assert ids_and_texts(taskli_env, "dst") == [
            ("1", "a"),
            ("2", "b"),
            ("3", "c"),
        ]
        assert load_list(taskli_env, "work").items == []
        assert load_list(taskli_env, "home").items == []

    @pytest.mark.parametrize("list_name", ["src", None])
    def test_within_one_list(self, taskli_env, config, list_name):
        add("src", ["a", "b"], {}, config)
        add("src", ["child"], {}, config, parent_id="1")

        result = move(list_name, "src", ["2", "1.1"], config)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("2", "b"),
            ("3", "child"),
        ]
        items = load_list(taskli_env, "src").items
        assert [(item.id, item.text) for item in items] == [
            ("1", "a"),
            ("2", "b"),
            ("3", "child"),
        ]
        assert items[0].children == []

    def test_within_one_list_in_other_case(self, case_insensitive_env, config):
        add("src", ["a"], {}, config)
        add("src", ["b"], {}, config)

        move(None, "SRC", ["1"], config)

        assert ids_and_texts(case_insensitive_env, "src") == [
            ("1", "a"),
            ("2", "b"),
        ]

    def test_within_renamed_list_in_other_case(
        self, case_insensitive_env, config
    ):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)

        # renamed by hand, so the file still holds the old name.
        list_file_path(case_insensitive_env, "work").rename(
            list_file_path(case_insensitive_env, "notes")
        )

        result = move("notes", "Notes", [], config)

        assert result.exit_code == 0
        assert result.item_view.name == "notes"
        assert ids_and_texts(case_insensitive_env, "notes") == [
            ("1", "a"),
            ("2", "b"),
        ]

    def test_between_symlinked_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work", ["b"], {}, config)
        link_list(taskli_env, "home", "work")

        result = move("work", "home", ["1"], config)

        assert result.exit_code == 0
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]
        assert list_file_path(taskli_env, "home").is_symlink()

    def test_id_shared_in_source_warns_once(self, taskli_env, config):
        save_shared_id(taskli_env)

        result = move("work", "home", [], config)

        assert result.exit_code == 1
        assert len(result.warnings) == 1
        assert ids_and_texts(taskli_env, "home") == [("2", "c")]
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("1", "b")]

    def test_id_already_in_target_gets_new_one(self, taskli_env, config):
        add("work", ["task"], {}, config)
        list_file_path(taskli_env, "home").write_bytes(
            list_file_path(taskli_env, "work").read_bytes()
        )

        result = move("work", "home", ["1"], config)

        items = load_list(taskli_env, "home").items
        assert result.exit_code == 0
        assert [item.id for item in items] == ["1", "2"]
        assert load_list(taskli_env, "work").items == []

    def test_interrupted_move_keeps_item(
        self, taskli_env, config, monkeypatch
    ):
        add("src", ["a"], {}, config)

        with failing_writes(monkeypatch, "src.json"):
            with pytest.raises(OSError, match="disk full"):
                move(None, "dst", ["1"], config)

        assert ids_and_texts(taskli_env, "src") == [("1", "a")]
        assert ids_and_texts(taskli_env, "dst") == [("1", "a")]


class TestCopy:
    def test_copies_leaving_source_intact(self, taskli_env, config):
        add("src", ["task"], {}, config)

        result = copy("src", "dst", [], config)

        assert [i.text for i in result.item_view.items] == ["task"]
        assert len(load_list(taskli_env, "src").items) == 1

    def test_duplicate_id_copies_once(self, taskli_env, config):
        add("src", ["a", "b"], {}, config)

        result = copy("src", "dst", ["1", "1"], config)

        assert len(result.messages) == 1
        assert len(load_list(taskli_env, "dst").items) == 1

    def test_copies_nested_path_partial_success(self, taskli_env, config):
        add("src", ["parent"], {}, config)
        add("src", ["child"], {}, config, parent_id="1")

        result = copy("src", "dst", ["1.1", "1.9"], config)

        assert result.exit_code == 1
        assert len(result.warnings) == 1
        assert [i.text for i in result.item_view.items] == ["child"]
        assert len(load_list(taskli_env, "src").items[0].children) == 1

    def test_ancestor_and_child_copies_once(self, taskli_env, config):
        add("src", ["parent"], {}, config)
        add("src", ["child"], {}, config, parent_id="1")

        result = copy("src", "dst", ["1", "1.1"], config)

        assert result.exit_code == 0

        target = load_list(taskli_env, "dst")
        assert [i.text for i in target.items] == ["parent"]
        assert [c.text for c in target.items[0].children] == ["child"]

    def test_change_has_target_path(self, taskli_env, config):
        add("dst", ["existing"], {}, config)
        add("src", ["task"], {}, config)

        result = copy("src", "dst", ["2"], config)

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("copied", "3", "task", "dst")]

    def test_copies_from_several_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        result = copy(None, "dst", ["1", "99", "2"], config)

        assert result.exit_code == 1
        assert result.messages == [
            "copied #1 from 'work' to 'dst'.",
            "copied #2 from 'home' to 'dst'.",
        ]
        assert ids_and_texts(taskli_env, "dst") == [("3", "a"), ("4", "b")]
        assert ids_and_texts(taskli_env, "work") == [("1", "a")]
        assert ids_and_texts(taskli_env, "home") == [("2", "b")]

    def test_within_one_list(self, taskli_env, config):
        add("src", ["a"], {}, config)
        add("src", ["child"], {}, config, parent_id="1")
        batch_actions("src", config, done=["1"])

        copy(None, "src", ["1"], config)

        original, copied = load_list(taskli_env, "src").items
        assert original.id == "1"
        assert original.status is Status.DONE
        assert copied.id == "2"
        assert copied.status is Status.TODO
        assert [child.id for child in copied.children] == ["2.1"]

    def test_between_symlinked_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        link_list(taskli_env, "home", "work")

        copy("work", "home", ["1"], config)

        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "a")]


class TestPrune:
    def test_returns_tree_view_and_message(self, taskli_env, config):
        add("work", ["task"], {}, config)
        batch_actions("work", config, done=["1"])

        result = prune("work", False, True, config)

        assert result.tree_view is not None
        assert result.messages == ["pruned 1 item(s) from 'work'."]
        assert load_list(taskli_env, "work").items == []

    def test_silent_omits_tree_view(self, taskli_env, config):
        add("work", ["task"], {}, config)
        batch_actions("work", config, done=["1"])
        config.silent_prune = True

        result = prune("work", False, True, config)

        assert result.tree_view is None
        assert result.messages == ["pruned 1 item(s) from 'work'."]
        assert load_list(taskli_env, "work").items == []

    def test_silent_all_omits_tree_view(self, taskli_env, config):
        add("work", ["task"], {}, config)
        batch_actions("work", config, done=["1"])
        add("work.sub", ["child"], {}, config)
        batch_actions("work.sub", config, done=["2"])
        config.silent_prune = True

        result = prune("work", True, True, config)

        assert result.tree_view is None
        assert len(result.messages) == 2
        assert load_list(taskli_env, "work.sub").items == []

    def test_changes_keep_pre_prune_paths(self, taskli_env, config):
        add("work", ["a", "b", "c"], {}, config)
        batch_actions("work", config, done=["1", "3"])

        result = prune("work", False, True, config)

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [
            ("pruned", "1", "a", "work"),
            ("pruned", "3", "c", "work"),
        ]

    def test_all_reports_default_list_once(self, taskli_env, config):
        config.prune_to_trash = True
        add("inbox", ["a"], {}, config)
        add("work", ["b"], {}, config)
        batch_actions("inbox", config, done=["1"])
        batch_actions("work", config, done=["2"])

        result = prune("inbox", True, False, config)

        assert result.messages == [
            "pruned 1 item(s) from 'inbox'.",
            "pruned 1 item(s) from 'work'.",
        ]
        assert [c.text for c in result.changes] == ["a", "b"]
        assert [tl.name for tl in result.tree_view] == ["inbox", "work"]
        assert trashed_texts() == ["b", "a"]

    def test_all_prunes_symlinked_list_once(self, taskli_env, config):
        config.prune_to_trash = True
        add("work", ["a"], {}, config)
        batch_actions("work", config, done=["1"])
        link_list(taskli_env, "home", "work")

        result = prune("inbox", True, False, config)

        assert len(result.messages) == 2
        assert [c.text for c in result.changes] == ["a"]
        assert trashed_texts() == ["a"]
        assert load_list(taskli_env, "work").items == []
        assert list_file_path(taskli_env, "home").is_symlink()

    def test_all_prunes_default_list_in_other_case_once(
        self, case_insensitive_env, config
    ):
        config.prune_to_trash = True
        add("notes", ["a"], {}, config)
        batch_actions("notes", config, done=["1"])

        result = prune("Notes", True, False, config)

        assert result.messages == ["pruned 1 item(s) from 'notes'."]
        assert [c.text for c in result.changes] == ["a"]
        assert trashed_texts() == ["a"]
        assert load_list(case_insensitive_env, "notes").items == []

    def test_skips_trash_by_default(self, taskli_env, config):
        add("work", ["task"], {}, config)
        batch_actions("work", config, done=["1"])

        prune("work", False, True, config)

        assert not trash_file_path(taskli_env).exists()

    def test_done_subtree_is_one_trash_entry(self, taskli_env, config):
        config.prune_to_trash = True
        add("work", ["open"], {}, config)
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="2")
        batch_actions("work", config, done=["2", "2.1"])

        result = prune("work", False, True, config)

        assert result.messages == ["pruned 2 item(s) from 'work'."]
        [entry] = trash_entries()
        assert entry.item.id == "2"
        assert entry.item.text == "parent"
        assert [child.text for child in entry.item.children] == ["child"]
        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["open"]

    def test_nested_item_restores_under_parent(self, taskli_env, config):
        config.prune_to_trash = True
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")
        batch_actions("work", config, done=["1.1"])
        prune("work", False, True, config)

        restore(["1"], config)

        [parent] = load_list(taskli_env, "work").items
        assert [child.text for child in parent.children] == ["child"]

    def test_trashes_subtask_of_shared_id(self, taskli_env, config):
        config.prune_to_trash = True
        work = TaskliList(name="work")
        add_item(work, "parent", item_id="1", created_at=datetime(2026, 1, 2))
        add_subtask(work, "1", "child")
        work.get_item("1.1").mark_done()
        add_item(work, "other", item_id="1", created_at=datetime(2026, 1, 1))
        work.items.reverse()
        save_list(taskli_env, work)

        prune("work", False, True, config)
        restore(["1"], config)

        other, parent = load_list(taskli_env, "work").items
        assert other.children == []
        assert parent.text == "parent"
        assert [child.text for child in parent.children] == ["child"]

    def test_corrupted_trash_leaves_list_untouched(self, taskli_env, config):
        config.prune_to_trash = True
        add("work", ["task"], {}, config)
        batch_actions("work", config, done=["1"])
        trash_file_path(taskli_env).write_text("not json")

        with pytest.raises(CorruptedTrashFileError):
            prune("work", False, True, config)

        assert len(load_list(taskli_env, "work").items) == 1


class TestSetListColor:
    def test_recolor_returns_view(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = set_list_color("work", "teal", config)

        assert result.item_view.color == Color.TEAL
        assert load_list(taskli_env, "work").color == Color.TEAL


class TestRename:
    def test_renames_and_reports(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = rename("work", "office", config)

        assert result.messages == ["renamed 'work' to 'office'."]
        assert "office" in [name for name, _ in list_entries()]

    def test_noop_when_same_name(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = rename("work", "work", config)

        assert "already named" in result.messages[0]

    def test_updates_trash_entries(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work.sub", ["b"], {}, config)
        add("home", ["c"], {}, config)
        batch_actions("work", config, remove=["1"])
        batch_actions("work.sub", config, remove=["2"])
        batch_actions("home", config, remove=["3"])

        rename("work", "office", config)

        assert [entry.list_name for entry in trash_entries()] == [
            "home",
            "office.sub",
            "office",
        ]

    def test_deleted_sublist_restores_under_new_name(self, taskli_env, config):
        add("work.sub", ["a"], {}, config)
        batch_actions("work.sub", config, remove=["1"])
        delete_confirmed("work.sub", config)

        rename("work", "office", config)
        restore(["1"], config)

        assert [name for name, _ in list_entries()] == ["office", "office.sub"]
        [item] = load_list(taskli_env, "office.sub").items
        assert item.text == "a"

    def test_too_deep_trashed_name_is_kept(self, taskli_env, config):
        add("work.sub", ["a"], {}, config)
        add("work.sub.deep", ["b"], {}, config)
        batch_actions("work.sub", config, remove=["1"])
        batch_actions("work.sub.deep", config, remove=["2"])
        delete_confirmed("work.sub", config)

        rename("work", "office.main", config)

        assert [entry.list_name for entry in trash_entries()] == [
            "work.sub.deep",
            "office.main.sub",
        ]

        result = restore(["1"], config)

        assert result.exit_code == 0
        [item] = load_list(taskli_env, "work.sub.deep").items
        assert item.text == "b"

    def test_shared_prefix_leaves_trash_entry(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("workshop", ["b"], {}, config)
        batch_actions("work", config, remove=["1"])
        batch_actions("workshop", config, remove=["2"])
        delete_confirmed("workshop", config)

        rename("work", "office", config)

        assert [entry.list_name for entry in trash_entries()] == [
            "workshop",
            "office",
        ]

    def test_failed_trash_write_keeps_new_default(
        self, taskli_env, config, monkeypatch
    ):
        def fail_save(*args):
            raise OSError("disk full")

        config.default_list = "work"
        add("work", ["a"], {}, config)
        batch_actions("work", config, remove=["1"])
        monkeypatch.setattr("taskli.logic.save_trash", fail_save)

        with pytest.raises(OSError, match="disk full"):
            rename("work", "office", config)

        assert load_config(taskli_env).default_list == "office"
        assert [name for name, _ in list_entries()] == ["office"]

    def test_without_trashed_items_writes_no_trash(self, taskli_env, config):
        add("work", ["a"], {}, config)

        rename("work", "office", config)

        assert not trash_file_path(taskli_env).exists()

    def test_corrupted_trash_renames_nothing(self, taskli_env, config):
        add("work", ["a"], {}, config)
        list_path = list_file_path(taskli_env, "work")
        before = list_path.read_text()
        trash_file_path(taskli_env).write_text("not json")

        with pytest.raises(CorruptedTrashFileError):
            rename("work", "office", config)

        assert [name for name, _ in list_entries()] == ["work"]
        assert list_path.read_text() == before

    def test_same_name_ignores_corrupted_trash(self, taskli_env, config):
        add("work", ["a"], {}, config)
        trash_path = trash_file_path(taskli_env)
        trash_path.write_text("not json")

        result = rename("work", "work", config)

        assert "already named" in result.messages[0]
        assert trash_path.read_text() == "not json"


class TestDeletePrompt:
    def test_names_descendants(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work.sub", ["b"], {}, config)

        prompt = delete_prompt("work", config)

        assert "work.sub" in prompt
        assert "sublist(s)" in prompt

    def test_simple_when_no_descendants(self, taskli_env, config):
        add("work", ["a"], {}, config)

        prompt = delete_prompt("work", config)

        assert prompt == "delete list 'work' and all its items?"


class TestDeleteConfirmed:
    def test_removes_list_and_reports(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = delete_confirmed("work", config)

        assert result.messages == ["deleted list 'work'."]
        assert "work" not in [name for name, _ in list_entries()]


class TestSetConfig:
    def test_persists_value(self, taskli_env, config):
        result = set_config("auto_prune", "true")

        assert result.messages == ["set 'auto_prune' to 'true'."]
        assert load_config(taskli_env).auto_prune is True

    def test_persists_inherit_sublist_color(self, taskli_env, config):
        set_config("inherit_sublist_color", "false")

        assert load_config(taskli_env).inherit_sublist_color is False

    def test_default_sort_resorts_every_list(self, taskli_env, config):
        add("work", ["low task"], {"priority": "low"}, config)
        add("work", ["high task"], {"priority": "high"}, config)

        set_config("default_sort", "priority")

        assert [item.text for item in load_list(taskli_env, "work").items] == [
            "high task",
            "low task",
        ]


class TestListEntries:
    def test_pairs_name_with_color(self, taskli_env, config):
        add("work", ["a"], {}, config)
        set_list_color("work", "teal", config)

        entries = list_entries()

        assert entries == [("work", Color.TEAL)]


class TestHasAnyLists:
    def test_false_on_fresh_env(self, taskli_env):
        assert has_any_lists() is False

    def test_true_once_a_list_exists(self, taskli_env, config):
        add("work", ["a"], {}, config)

        assert has_any_lists() is True


class TestCheckReminders:
    def test_counts_overdue_item(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["alpha"], {"due_date": past}, config)

        assert check_reminders() == (1, 0)

    def test_counts_due_today_item(self, taskli_env, config):
        add("work", ["alpha"], {"due_date": "today"}, config)

        assert check_reminders() == (0, 1)

    def test_excludes_done_items(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["alpha"], {"due_date": past}, config)
        batch_actions("work", config, done=["1"])

        assert check_reminders() == (0, 0)

    def test_counts_nested_subtask(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["parent"], {}, config)
        add(
            "work",
            ["child"],
            {"due_date": past},
            config,
            parent_id="1",
        )

        assert check_reminders() == (1, 0)

    def test_skips_unloadable_list(self, taskli_env):
        (taskli_env / "broken.json").write_text("not json")

        assert check_reminders() == (0, 0)

    def test_skips_unreadable_list(self, taskli_env, config, monkeypatch):
        add("work", ["alpha"], {"due_date": "today"}, config)
        add("home", ["beta"], {"due_date": "today"}, config)
        block_reads(monkeypatch, "home.json")

        assert check_reminders() == (0, 1)

    def test_ignores_planned_subtree(self, taskli_env, config):
        add(
            "work",
            ["parent"],
            {"start_date": "tomorrow", "due_date": "today"},
            config,
        )
        add("work", ["child"], {"due_date": "today"}, config, parent_id="1")

        assert check_reminders() == (0, 0)

    def test_ignores_only_planned_subtask(self, taskli_env, config):
        add("work", ["parent"], {"due_date": "today"}, config)
        add(
            "work",
            ["child"],
            {"start_date": "tomorrow", "due_date": "today"},
            config,
            parent_id="1",
        )

        assert check_reminders() == (0, 1)

    def test_counts_item_starting_today(self, taskli_env, config):
        add(
            "work",
            ["alpha"],
            {"start_date": "today", "due_date": "today"},
            config,
        )

        assert check_reminders() == (0, 1)


class TestAgenda:
    def test_today_window_includes_only_today(self, taskli_env, config):
        add("work", ["due today"], {"due_date": "today"}, config)
        add("work", ["due tomorrow"], {"due_date": "tomorrow"}, config)

        rows, _ = agenda("today", config)

        assert [item.text for _, item in rows] == ["due today"]

    def test_week_window_includes_up_to_seven_days(self, taskli_env, config):
        add("work", ["in range"], {"due_date": "7 days"}, config)
        add("work", ["out of range"], {"due_date": "8 days"}, config)

        rows, _ = agenda("week", config)

        assert [item.text for _, item in rows] == ["in range"]

    def test_digit_window_includes_up_to_n_days(self, taskli_env, config):
        add("work", ["in range"], {"due_date": "3 days"}, config)
        add("work", ["out of range"], {"due_date": "4 days"}, config)

        rows, _ = agenda("3", config)

        assert [item.text for _, item in rows] == ["in range"]

    def test_overdue_window_includes_only_past(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past}, config)
        add("work", ["due today"], {"due_date": "today"}, config)

        rows, _ = agenda("overdue", config)

        assert [item.text for _, item in rows] == ["late"]

    def test_window_includes_overdue_by_default(self, taskli_env, config):
        past = (date.today() - timedelta(days=2)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past}, config)
        add("work", ["due today"], {"due_date": "today"}, config)

        rows, _ = agenda("today", config)

        assert [item.text for _, item in rows] == ["late", "due today"]

    def test_window_excludes_overdue_when_disabled(self, taskli_env, config):
        config.agenda_include_overdue = False
        past = (date.today() - timedelta(days=2)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past}, config)
        add("work", ["due today"], {"due_date": "today"}, config)

        rows, _ = agenda("today", config)

        assert [item.text for _, item in rows] == ["due today"]

    def test_override_beats_config_default(self, taskli_env, config):
        config.agenda_window = "today"
        add("work", ["in range"], {"due_date": "3 days"}, config)

        rows, _ = agenda("3", config)

        assert [item.text for _, item in rows] == ["in range"]

    def test_falls_back_to_config_default(self, taskli_env, config):
        config.agenda_window = "today"
        add("work", ["due today"], {"due_date": "today"}, config)
        add("work", ["due tomorrow"], {"due_date": "tomorrow"}, config)

        rows, _ = agenda(None, config)

        assert [item.text for _, item in rows] == ["due today"]

    def test_empty_when_nothing_matches(self, taskli_env, config):
        add("work", ["far off"], {"due_date": "30 days"}, config)

        assert agenda("today", config) == ([], [])

    def test_orders_chronologically_across_lists(self, taskli_env, config):
        add("alpha", ["later"], {"due_date": "3 days"}, config)
        add("zebra", ["sooner"], {"due_date": "today"}, config)

        rows, _ = agenda("week", config)

        assert [item.text for _, item in rows] == ["sooner", "later"]

    def test_includes_subtask(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add(
            "work",
            ["child"],
            {"due_date": "today"},
            config,
            parent_id="1",
        )

        rows, _ = agenda("today", config)

        assert [item.text for _, item in rows] == ["child"]

    def test_skips_unloadable_list(self, taskli_env, config):
        add("work", ["due today"], {"due_date": "today"}, config)
        (taskli_env / "broken.json").write_text("not json")

        rows, _ = agenda("today", config)

        assert [item.text for _, item in rows] == ["due today"]

    def test_skips_unreadable_list(self, taskli_env, config, monkeypatch):
        add("work", ["alpha"], {"due_date": "today"}, config)
        add("home", ["beta"], {"due_date": "today"}, config)
        block_reads(monkeypatch, "home.json")

        rows, _ = agenda("today", config)

        assert [item.text for _, item in rows] == ["alpha"]

    def test_bad_window_raises(self, taskli_env, config):
        with pytest.raises(InvalidModifierValueError):
            agenda("someday", config)

    def test_planned_item_is_not_due(self, taskli_env, config):
        add(
            "work",
            ["parent"],
            {"start_date": "2 days", "due_date": "3 days"},
            config,
        )
        add("work", ["child"], {"due_date": "today"}, config, parent_id="1")

        due, planned = agenda("week", config)

        assert due == []
        assert [(name, item.text) for name, item in planned] == [
            ("work", "parent")
        ]

    def test_planned_orders_by_start_across_lists(self, taskli_env, config):
        add("alpha", ["last day"], {"start_date": "7 days"}, config)
        add("alpha", ["too late"], {"start_date": "8 days"}, config)
        add("zebra", ["sooner"], {"start_date": "tomorrow"}, config)
        add("zebra", ["now"], {"start_date": "today"}, config)

        due, planned = agenda("week", config)

        assert due == []
        assert [item.text for _, item in planned] == [
            "now",
            "sooner",
            "last day",
        ]

    def test_planned_excludes_started_and_done(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["started"], {"start_date": past}, config)
        add("work", ["done"], {"start_date": "tomorrow"}, config)
        batch_actions("work", config, done=["2"])

        assert agenda("week", config) == ([], [])

    def test_planned_skips_due_rows(self, taskli_env, config):
        both = {"start_date": "today", "due_date": "today"}
        add("home", ["both"], both, config)
        add("work", ["starts only"], {"start_date": "today"}, config)

        due, planned = agenda("today", config)

        assert [item.text for _, item in due] == ["both"]
        assert [item.text for _, item in planned] == ["starts only"]

    def test_planned_includes_subtask(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add(
            "work",
            ["child"],
            {"start_date": "tomorrow"},
            config,
            parent_id="1",
        )

        _, planned = agenda("week", config)

        assert [item.id for _, item in planned] == ["1.1"]

    def test_planned_skips_child_of_later_parent(self, taskli_env, config):
        add("work", ["parent"], {"start_date": "10 days"}, config)
        add(
            "work",
            ["child"],
            {"start_date": "tomorrow"},
            config,
            parent_id="1",
        )

        assert agenda("week", config) == ([], [])

    def test_overdue_window_has_no_planned(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past}, config)
        add("work", ["starts today"], {"start_date": "today"}, config)

        due, planned = agenda("overdue", config)

        assert [item.text for _, item in due] == ["late"]
        assert planned == []


class TestItemDetails:
    def test_returns_list_and_item(self, taskli_env, config):
        add("work", ["ship it"], {}, config)

        task_list, item = item_details("work", "1")

        assert isinstance(task_list, TaskliList)
        assert isinstance(item, TaskliItem)
        assert item.id == "1"
        assert item.text == "ship it"

    def test_resolves_subtask_id(self, taskli_env, config):
        add("work", ["parent"], {}, config)
        add("work", ["child"], {}, config, parent_id="1")

        _, item = item_details("work", "1.1")

        assert isinstance(item, TaskliItem)
        assert item.id == "1.1"
        assert item.text == "child"

    def test_unknown_id_raises(self, taskli_env, config):
        add("work", ["only one"], {}, config)

        with pytest.raises(ItemNotFoundError):
            item_details("work", "9")

    def test_finds_item_in_any_list(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        task_list, item = item_details(None, "2")

        assert task_list.name == "home"
        assert item.text == "b"

    def test_ambiguous_id_raises(self, taskli_env, config):
        add("work", ["a"], {}, config)
        copy_file(taskli_env, "work", "home")

        with pytest.raises(AmbiguousItemError, match="'home', 'work'"):
            item_details(None, "1")


class TestListView:
    def test_returns_single_list_without_descendants(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work.sub", ["b"], {}, config)

        views, _ = list_view("work", Filter(), False)

        assert [v.name for v in views] == ["work"]

    def test_includes_descendants_when_asked(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("work.sub", ["b"], {}, config)

        views, _ = list_view("work", Filter(), True)

        assert [v.name for v in views] == ["work", "work.sub"]

    def test_filters_by_tag(self, taskli_env, config):
        add("work", ["tagged"], {"tags": ["urgent"]}, config)
        add("work", ["plain"], {}, config)

        views, _ = list_view("work", Filter((tag_criterion("urgent"),)), False)

        assert [i.text for i in views[0].items] == ["tagged"]

    def test_descendants_filter_drops_empty_keeps_ancestors_by_tag(
        self, taskli_env, config
    ):
        add("work", ["plain"], {}, config)
        add("work.a", ["hit"], {"tags": ["urgent"]}, config)
        add("work.b", ["miss"], {}, config)

        views, _ = list_view("work", Filter((tag_criterion("urgent"),)), True)

        assert [v.name for v in views] == ["work", "work.a"]

    def test_descendants_filter_drops_empty_keeps_ancestors_by_priority(
        self, taskli_env, config
    ):
        add("work", ["plain"], {}, config)
        add("work.a", ["hit"], {"priority": "high"}, config)
        add("work.b", ["miss"], {}, config)

        views, _ = list_view(
            "work", Filter((priority_criterion(Priority.HIGH),)), True
        )

        assert [v.name for v in views] == ["work", "work.a"]

    def test_descendants_filter_no_matches_returns_empty_by_tag(
        self, taskli_env, config
    ):
        add("work", ["plain"], {}, config)
        add("work.sub", ["also plain"], {}, config)

        views, _ = list_view("work", Filter((tag_criterion("ghost"),)), True)

        assert views == []

    def test_descendants_filter_no_matches_returns_empty_by_priority(
        self, taskli_env, config
    ):
        add("work", ["plain"], {}, config)
        add("work.sub", ["also plain"], {}, config)

        views, _ = list_view(
            "work", Filter((priority_criterion(Priority.HIGH),)), True
        )

        assert views == []

    def test_without_descendants_keeps_single_list_by_tag(
        self, taskli_env, config
    ):
        add("work", ["plain"], {}, config)

        views, _ = list_view("work", Filter((tag_criterion("ghost"),)), False)

        assert [v.name for v in views] == ["work"]

    def test_without_descendants_keeps_single_list_by_priority(
        self, taskli_env, config
    ):
        add("work", ["plain"], {}, config)

        views, _ = list_view(
            "work", Filter((priority_criterion(Priority.HIGH),)), False
        )

        assert [v.name for v in views] == ["work"]

    def test_hides_planned_subtree_counted_once(self, taskli_env, config):
        add("work", ["now"], {}, config)
        add("work", ["later"], {"start_date": "tomorrow"}, config)
        add(
            "work",
            ["later child"],
            {"start_date": "2 days"},
            config,
            parent_id="2",
        )

        [view], hidden = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["now"]
        assert hidden == 1

    def test_hidden_counts_only_filter_matches(self, taskli_env, config):
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("work", ["tagged"], tagged, config)
        add("work", ["plain"], {"start_date": "tomorrow"}, config)

        [view], hidden = list_view(
            "work", Filter((tag_criterion("urgent"),)), False
        )

        assert view.items == []
        assert hidden == 1

    def test_hidden_includes_dropped_lists(self, taskli_env, config):
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("work", ["plain"], {}, config)
        add("work.sub", ["tagged"], tagged, config)

        views, hidden = list_view(
            "work", Filter((tag_criterion("urgent"),)), True
        )

        assert views == []
        assert hidden == 1

    def test_planned_shows_only_planned(self, taskli_env, config):
        add("work", ["now"], {}, config)
        add("work", ["later"], {"start_date": "tomorrow"}, config)

        [view], hidden = list_view("work", Filter(), False, planned=True)

        assert [(item.id, item.text) for item in view.items] == [
            ("2", "later")
        ]
        assert hidden == 0

    def test_planned_drops_empty_descendants(self, taskli_env, config):
        add("work", ["now"], {}, config)
        add("work.a", ["later"], {"start_date": "tomorrow"}, config)
        add("work.b", ["now too"], {}, config)

        views, hidden = list_view("work", Filter(), True, planned=True)

        assert [v.name for v in views] == ["work", "work.a"]
        assert hidden == 0

    def test_planned_keeps_single_list(self, taskli_env, config):
        add("work", ["now"], {}, config)

        [view], _ = list_view("work", Filter(), False, planned=True)

        assert view.name == "work"
        assert view.items == []


class TestAutoPrune:
    def test_trashes_items_when_enabled(self, taskli_env, config):
        set_config("auto_prune", "true")
        set_config("prune_to_trash", "true")
        add("work", ["a"], {}, config)
        add("work.sub", ["b"], {}, config)
        batch_actions("work", config, done=["1"])
        batch_actions("work.sub", config, done=["2"])

        views, _ = list_view("work", Filter(), True)

        assert [view.items for view in views] == [[], []]
        assert [(e.item.text, e.list_name) for e in trash_entries()] == [
            ("b", "work.sub"),
            ("a", "work"),
        ]
        assert load_list(taskli_env, "work").items == []
        assert load_list(taskli_env, "work.sub").items == []

    def test_skips_trash_by_default(self, taskli_env, config):
        set_config("auto_prune", "true")
        add("work", ["a"], {}, config)
        batch_actions("work", config, done=["1"])

        list_view("work", Filter(), False)

        assert load_list(taskli_env, "work").items == []
        assert not trash_file_path(taskli_env).exists()

    def test_snapshots_only_pruned_list(self, taskli_env, config, monkeypatch):
        read_bytes = Path.read_bytes
        read_names = []

        def record_read(path):
            read_names.append(path.name)
            return read_bytes(path)

        set_config("auto_prune", "true")
        add("home", ["a"], {}, config)
        add("work", ["b"], {}, config)
        batch_actions("work", config, done=["2"])
        monkeypatch.setattr(Path, "read_bytes", record_read)

        list_view("work", Filter(), False)

        assert set(read_names) == {".taskli.next-id", "work.json"}


class TestAllViews:
    def test_one_group_per_root(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)

        groups, _ = all_views(Filter())

        assert len(groups) == 2

    def test_empty_when_no_lists(self, taskli_env):
        assert all_views(Filter()) == ([], 0)

    def test_tag_drops_root_with_no_matches(self, taskli_env, config):
        add("alpha", ["hit"], {"tags": ["urgent"]}, config)
        add("alpha.sub", ["nope"], {}, config)
        add("beta", ["miss"], {}, config)
        add("beta.sub", ["miss too"], {}, config)

        groups, _ = all_views(Filter((tag_criterion("urgent"),)))

        names = [tl.name for group in groups for tl in group]
        assert "alpha" in names
        assert "alpha.sub" not in names
        assert "beta" not in names
        assert "beta.sub" not in names

    def test_tag_keeps_ancestor_chain_for_deep_match(self, taskli_env, config):
        add("proj", ["top plain"], {}, config)
        add("proj.mid", ["mid plain"], {}, config)
        add("proj.mid.leaf", ["deep hit"], {"tags": ["urgent"]}, config)

        groups, _ = all_views(Filter((tag_criterion("urgent"),)))

        names = [tl.name for group in groups for tl in group]
        assert names == ["proj", "proj.mid", "proj.mid.leaf"]

    def test_priority_drops_root_with_no_matches(self, taskli_env, config):
        add("alpha", ["hit"], {"priority": "high"}, config)
        add("beta", ["miss"], {}, config)

        groups, _ = all_views(Filter((priority_criterion(Priority.HIGH),)))

        names = [tl.name for group in groups for tl in group]
        assert names == ["alpha"]

    def test_no_filter_keeps_empty_descendant(self, taskli_env, config):
        add("work", ["a"], {}, config)
        new_list("work.sub", None, config)

        groups, _ = all_views(Filter())

        names = [tl.name for group in groups for tl in group]
        assert "work.sub" in names

    def test_totals_hidden_across_lists(self, taskli_env, config):
        add("home.sub", ["later"], {"start_date": "tomorrow"}, config)
        add("work", ["later too"], {"start_date": "tomorrow"}, config)

        groups, hidden = all_views(Filter())

        names = [tl.name for group in groups for tl in group]
        assert names == ["home", "home.sub", "work"]
        assert hidden == 2

    def test_hidden_includes_dropped_roots(self, taskli_env, config):
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("home", ["tagged"], tagged, config)
        add("work", ["plain"], {"start_date": "tomorrow"}, config)

        groups, hidden = all_views(Filter((tag_criterion("urgent"),)))

        assert groups == []
        assert hidden == 1

    def test_planned_drops_root_without_planned(self, taskli_env, config):
        add("home", ["now"], {}, config)
        add("work", ["later"], {"start_date": "tomorrow"}, config)

        groups, hidden = all_views(Filter(), planned=True)

        assert [tl.name for group in groups for tl in group] == ["work"]
        assert hidden == 0


class TestMigrate:
    def test_migrates_legacy_list_and_config(self, taskli_env):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'config'.", "migrated 'inbox'."]
        assert result.warnings == []
        assert result.exit_code == 0

        task_list = load_list(taskli_env, "inbox")
        config = load_config(taskli_env)
        assert task_list.items[0].status == Status.DONE
        assert task_list.items[0].modified_at == task_list.items[0].created_at
        assert task_list.items[2].priority == Priority.HIGH
        assert config.default_priority == Priority.HIGH

    def test_migrates_config_with_large_agenda_window(self, taskli_env):
        config_file_path(taskli_env).write_text(
            json.dumps({"agenda_window": "9999999"})
        )

        result = migrate()

        assert result.messages == ["migrated 'config'."]
        assert result.warnings == []
        assert result.exit_code == 0
        assert load_config(taskli_env).agenda_window == "36500"

    def test_all_current_reports_no_change(self, taskli_env, config):
        result = migrate()

        assert result.exit_code == 0
        assert result.messages == ["'config' already current."]

    def test_current_file_leaves_counter_alone(self, taskli_env):
        (taskli_env / "inbox.json").write_text(resource_text("list_v2.json"))

        result = migrate()

        assert result.messages == ["'inbox' already current."]
        assert result.warnings == []
        assert result.exit_code == 0
        assert not (taskli_env / NEXT_ID_FILE_NAME).exists()

    def test_numbers_lists_then_trash_without_collisions(self, taskli_env):
        (taskli_env / "home.json").write_text(resource_text("list_v1.json"))
        (taskli_env / "work.json").write_text(resource_text("list_v1.json"))
        trash_file_path(taskli_env).write_text(resource_text("trash_v1.json"))

        result = migrate()

        assert result.messages == [
            "migrated 'home'.",
            "migrated 'work'.",
            "migrated 'trash'.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0

        home_ids = [item.id for item in load_list(taskli_env, "home").items]
        work_ids = [item.id for item in load_list(taskli_env, "work").items]
        entries = load_trash(taskli_env).entries
        assert home_ids == ["1", "2", "3"]
        assert work_ids == ["4", "5", "6"]
        assert [entry.item.id for entry in entries] == ["7", "8"]
        assert (taskli_env / NEXT_ID_FILE_NAME).read_text() == "9"

    def test_resumes_after_interrupted_run(self, taskli_env):
        home_path = taskli_env / "home.json"
        home_path.write_text(resource_text("list_v2.json"))
        (taskli_env / "work.json").write_text(resource_text("list_v1.json"))

        result = migrate()

        assert result.messages == [
            "'home' already current.",
            "migrated 'work'.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0
        assert home_path.read_text() == resource_text("list_v2.json")

        work_ids = [item.id for item in load_list(taskli_env, "work").items]
        assert work_ids == ["4", "5", "6"]
        assert load_next_id(taskli_env) == 7

    def test_reports_unreadable_for_corrupt_trash(self, taskli_env):
        trash_file_path(taskli_env).write_text("not valid json")

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'trash'; skipped."]
        assert result.exit_code == 1
        assert trash_file_path(taskli_env).read_text() == "not valid json"

    def test_reports_unreadable_for_corrupt_json(self, taskli_env):
        (taskli_env / "inbox.json").write_text("not valid json")

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'inbox'; skipped."]
        assert result.exit_code == 1

    def test_non_dict_json_reported_without_aborting_walk(self, taskli_env):
        (taskli_env / "aaa.json").write_text("null")
        (taskli_env / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'zzz'."]
        assert result.warnings == ["could not read 'aaa'; skipped."]
        assert result.exit_code == 1

    def test_reports_unreadable_when_migrated_form_fails_validation(
        self, taskli_env
    ):
        broken = {"name": "inbox", "items": [{"id": 1, "done": True}]}
        path = taskli_env / "inbox.json"
        path.write_text(json.dumps(broken))

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'inbox'; skipped."]
        assert result.exit_code == 1
        assert json.loads(path.read_text()) == broken

    def test_malformed_item_structure_does_not_crash_walk(self, taskli_env):
        (taskli_env / "aaa.json").write_text(
            '{"name": "aaa", "items": [null]}'
        )
        (taskli_env / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'zzz'."]
        assert result.warnings == ["could not read 'aaa'; skipped."]
        assert result.exit_code == 1

    def test_unresolvable_list_name_does_not_crash_walk(self, taskli_env):
        (taskli_env / "a.b.c.d.json").write_text('{"name": "a.b.c.d"}')
        (taskli_env / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'zzz'."]
        assert result.warnings == ["could not read 'a.b.c.d'; skipped."]
        assert result.exit_code == 1

    def test_second_run_is_noop(self, taskli_env):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )
        trash_file_path(taskli_env).write_text(resource_text("trash_v1.json"))
        migrate()
        before = {p.name: p.read_bytes() for p in taskli_env.iterdir()}

        result = migrate()

        assert result.messages == [
            "'config' already current.",
            "'inbox' already current.",
            "'trash' already current.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0

        after = {p.name: p.read_bytes() for p in taskli_env.iterdir()}
        assert after == before


class TestUndo:
    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add("work", ["new"], {}, config),
            lambda config: add("home.garden", ["new"], {}, config),
            lambda config: set_list_color("work", "teal", config),
            lambda config: edit("work", ["1"], {"text": "new"}, config),
            lambda config: batch_actions(
                "work", config, undone=["2"], remove=["1"]
            ),
            lambda config: restore(["1"], config),
            lambda config: move("work", "home", ["1"], config),
            lambda config: copy("work", "home", ["1"], config),
            lambda config: prune("work", True, True, config),
            lambda config: new_list("home", None, config),
            lambda config: rename("work", "office", config),
            lambda config: delete_confirmed("work", config),
            lambda config: set_config("default_sort", "priority"),
        ],
        ids=[
            "add",
            "add-new-sublist",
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
        ],
    )
    def test_restores_every_file(self, taskli_env, command):
        set_config("default_list", "work")
        config = load_config(taskli_env)
        add("work", ["open", "done", "removed"], {}, config)
        add("work", ["urgent"], {"priority": "high"}, config)
        add("work.meetings", ["sync"], {}, config)
        batch_actions("work", config, done=["2"])
        batch_actions("work.meetings", config, done=["5"])
        batch_actions("work", config, remove=["3"])
        before = file_contents(taskli_env)
        command(config)
        assert file_contents(taskli_env) != before

        result = undo()

        assert result.exit_code == 0
        assert result.messages[0].startswith("undid: ")
        assert file_contents(taskli_env) == before

    def test_steps_back_through_commands(self, taskli_env, config):
        add("work", ["a", "b"], {}, config)
        batch_actions("work", config, remove=["1"])

        assert undo().messages == ["undid: removed #1 from 'work'."]
        assert undo().messages == [
            "undid: added #1 to 'work'.",
            "undid: added #2 to 'work'.",
        ]
        with pytest.raises(NothingToUndoError):
            undo()

        assert list(file_contents(taskli_env)) == [".taskli.json"]

    def test_steps_restore_id_counter(self, taskli_env, config):
        states = []
        for name in ("work", "home", "work"):
            states.append(file_contents(taskli_env))
            add(name, ["task"], {}, config)

        for state in reversed(states):
            undo()
            assert file_contents(taskli_env) == state

        result = add("work", ["task"], {}, config)

        assert result.messages == ["added #1 to 'work'."]

    def test_reverts_nest_across_lists(self, taskli_env, config):
        add("work", ["a"], {}, config)
        add("home", ["b"], {}, config)
        before = file_contents(taskli_env)
        edit(None, ["1"], {}, config, parent_id="2")

        undo()

        assert file_contents(taskli_env) == before

    def test_returns_changed_lists(self, taskli_env, config):
        add("home", ["a"], {}, config)
        add("other", ["b"], {}, config)
        add("work", ["c"], {}, config)
        move("work", "home", ["3"], config)

        result = undo()

        assert [view.name for view in result.tree_view] == ["home", "work"]

    def test_no_view_when_list_is_gone(self, taskli_env, config):
        add("work", ["a"], {}, config)

        result = undo()

        assert result.tree_view is None

    def test_depth_limits_steps(self, taskli_env, config):
        set_config("undo_depth", "2")
        for text in ("a", "b", "c"):
            add("work", [text], {}, config)

        undo()
        undo()

        with pytest.raises(NothingToUndoError):
            undo()
        [item] = load_list(taskli_env, "work").items
        assert item.text == "a"

    def test_zero_depth_clears_history(self, taskli_env, config):
        add("work", ["a"], {}, config)

        set_config("undo_depth", "0")

        with pytest.raises(NothingToUndoError):
            undo()

    def test_skips_command_without_changes(self, taskli_env, config):
        add("work", ["a"], {}, config)
        batch_actions("work", config, remove=["9"])

        result = undo()

        assert result.messages == ["undid: added #1 to 'work'."]

    def test_reverts_failed_command(self, taskli_env, config):
        before = file_contents(taskli_env)
        with pytest.raises(ItemNotFoundError):
            add("work", ["a"], {}, config, parent_id="9")
        assert file_contents(taskli_env) != before

        result = undo()

        assert result.messages == ["undid the last change."]
        assert file_contents(taskli_env) == before

    def test_refuses_to_overwrite_outside_edit(self, taskli_env, config):
        add("home", ["a"], {}, config)
        add("work", ["b"], {}, config)
        move("work", "home", ["2"], config)
        path = list_file_path(taskli_env, "work")
        path.write_text(path.read_text() + "\n")
        before = file_contents(taskli_env)

        with pytest.raises(UndoConflictError, match="'work.json'"):
            undo()

        assert file_contents(taskli_env) == before

    def test_interrupted_undo_can_run_again(
        self, taskli_env, config, monkeypatch
    ):
        add("home", ["a"], {}, config)
        add("work", ["b"], {}, config)
        before = file_contents(taskli_env)
        move("work", "home", ["2"], config)
        moved = file_contents(taskli_env)

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(
                UndoInterruptedError, match="disk full.*Run 'tk --undo' again"
            ):
                undo()
        assert file_contents(taskli_env) not in (before, moved)

        undo()

        assert file_contents(taskli_env) == before

    def test_interrupted_undo_keeps_item_moved_to_new_list(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {}, config)
        before = file_contents(taskli_env)
        move("work", "inbox", ["1"], config)

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(UndoInterruptedError):
                undo()

        [view], _ = list_view("inbox", Filter(), False)
        assert [item.text for item in view.items] == ["a"]

        undo()

        assert file_contents(taskli_env) == before

    def test_interrupted_undo_can_run_again_after_auto_prune(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("away", ["a", "b"], {}, config)
        batch_actions("away", config, done=["1", "2"])
        add("home", ["c"], {}, config)
        before = file_contents(taskli_env)
        move("away", "home", ["1"], config)

        with failing_writes(monkeypatch, "home.json"):
            with pytest.raises(UndoInterruptedError):
                undo()

        # the undo had restored both done items, so the view prunes more
        # than the move took out.
        [view], _ = list_view("away", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(taskli_env) == before

    def test_includes_auto_prune(self, taskli_env, config):
        set_config("auto_prune", "true")
        add("work", ["a"], {}, config)
        before = file_contents(taskli_env)
        batch_actions("work", config, done=["1"])
        [view], _ = list_view("work", Filter(), False)
        assert view.items == []

        result = undo()

        assert result.messages == ["undid: marked #1 done in 'work'."]
        assert file_contents(taskli_env) == before

    def test_includes_auto_prune_to_trash(self, taskli_env, config):
        set_config("auto_prune", "true")
        set_config("prune_to_trash", "true")
        add("work", ["a"], {}, config)
        before = file_contents(taskli_env)
        batch_actions("work", config, done=["1"])
        list_view("work", Filter(), False)
        assert trashed_texts() == ["a"]

        undo()

        assert file_contents(taskli_env) == before

    def test_includes_counter_advanced_by_auto_prune(self, taskli_env, config):
        set_config("auto_prune", "true")
        add("work", ["open", "done"], {}, config)
        batch_actions("work", config, done=["2"])
        before = file_contents(taskli_env)
        add("home", ["a"], {}, config)

        # an id typed in by hand is above the counter until the next save.
        path = list_file_path(taskli_env, "work")
        raw = json.loads(path.read_text())
        raw["items"][0]["id"] = "9"
        path.write_text(json.dumps(raw))
        before["work.json"] = path.read_bytes()
        list_view("work", Filter(), False)
        assert (taskli_env / ".taskli.next-id").read_text() == "10"

        undo()

        assert file_contents(taskli_env) == before

    def test_restores_default_list_recreated_by_view(self, taskli_env, config):
        add("inbox", ["a"], {}, config)
        before = file_contents(taskli_env)
        delete_confirmed("inbox", config)
        [view], _ = list_view("inbox", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(taskli_env) == before

    @pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX modes")
    def test_restores_mode_of_recreated_list(self, taskli_env, config):
        add("inbox", ["a"], {}, config)
        path = list_file_path(taskli_env, "inbox")
        path.chmod(0o600)
        delete_confirmed("inbox", config)
        list_view("inbox", Filter(), False)
        assert path.exists()

        undo()

        assert path.stat().st_mode & 0o777 == 0o600

    def test_refuses_to_overwrite_list_in_other_case(
        self, case_insensitive_env, config
    ):
        add("Work", ["a"], {}, config)
        delete_confirmed("Work", config)
        (case_insensitive_env / "work.json").write_text(
            '{"items": [{"id": "1"}]}'
        )
        before = file_contents(case_insensitive_env)

        with pytest.raises(UndoConflictError, match="'Work.json'"):
            undo()

        assert file_contents(case_insensitive_env) == before

    def test_includes_auto_prune_viewed_in_other_case(
        self, case_insensitive_env, config
    ):
        set_config("auto_prune", "true")
        add("work", ["a"], {}, config)
        before = file_contents(case_insensitive_env)
        batch_actions("work", config, done=["1"])
        [view], _ = list_view("WORK", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(case_insensitive_env) == before

    def test_includes_auto_prune_after_renaming_file(
        self, case_insensitive_env, config
    ):
        set_config("auto_prune", "true")
        add("work", ["a"], {}, config)
        list_file_path(case_insensitive_env, "work").rename(
            list_file_path(case_insensitive_env, "notes")
        )
        before = file_contents(case_insensitive_env)
        batch_actions("Notes", config, done=["1"])
        [view], _ = list_view("notes", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(case_insensitive_env) == before

    def test_ignores_counter_moved_by_unrecorded_command(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {}, config)
        with failing_writes(monkeypatch, "00000002.json"):
            unrecorded = add("home", ["b"], {}, config)
        assert len(unrecorded.warnings) == 1

        result = undo()

        assert result.messages == ["undid: added #1 to 'work'."]
        assert [name for name, _ in list_entries()] == ["home"]
        assert add("home", ["c"], {}, config).messages == [
            "added #3 to 'home'."
        ]

    def test_migrating_clears_history(self, taskli_env, config):
        add("work", ["a"], {}, config)
        (taskli_env / "old.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        migrate()

        with pytest.raises(NothingToUndoError):
            undo()

    def test_migrating_nothing_keeps_history(self, taskli_env, config):
        add("work", ["a"], {}, config)

        migrate()

        assert undo().messages == ["undid: added #1 to 'work'."]

    def test_unsaved_history_only_warns(self, taskli_env, config):
        # a file in the way of the folder makes every entry fail to save.
        (taskli_env / ".undo").write_text("")

        result = add("work", ["a"], {}, config)

        [warning] = result.warnings
        assert "undo history" in warning
        assert "'tk --undo'" in warning
        assert result.exit_code == 0
        assert len(load_list(taskli_env, "work").items) == 1

    def test_names_only_lists_pruned_of_items(self, taskli_env, config):
        add("home", ["a"], {}, config)
        add("work", ["b"], {}, config)
        batch_actions("work", config, done=["2"])
        pruned = prune("work", True, False, config)
        assert len(pruned.messages) == 2

        result = undo()

        assert result.messages == ["undid: pruned 1 item(s) from 'work'."]

    def test_works_after_failed_auto_prune(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        set_config("prune_to_trash", "true")
        config = load_config(taskli_env)
        add("work", ["open", "done"], {}, config)
        batch_actions("work", config, done=["2"])
        before = file_contents(taskli_env)
        batch_actions("work", config, remove=["1"])
        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(OSError, match="disk full"):
                list_view("work", Filter(), False)
        assert trashed_texts() == ["done", "open"]

        undo()

        assert file_contents(taskli_env) == before

    def test_deleting_unreadable_list_warns(
        self, taskli_env, config, monkeypatch
    ):
        def fail_read(*args):
            raise PermissionError("read refused")

        add("work", ["a"], {}, config)
        monkeypatch.setattr(Path, "read_bytes", fail_read)

        result = delete_confirmed("work", config)

        [warning] = result.warnings
        assert "undo history" in warning
        assert not list_file_path(taskli_env, "work").exists()


class TestLocking:
    def test_every_changing_function_is_locked(self):
        unlocked = {
            # writes throwaway state.
            "record_view",
            # read-only, apart from auto_prune, which locks for itself.
            "agenda",
            "all_views",
            "check_reminders",
            "delete_prompt",
            "has_any_lists",
            "item_details",
            "last_view",
            "list_entries",
            "list_view",
            "storage_path",
            "trash_entries",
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
            if func.__code__.co_qualname.startswith("_locked")
        } == {"migrate", "undo"}

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add("work", ["new"], {}, config),
            lambda config: set_list_color("work", "teal", config),
            lambda config: edit("work", ["1"], {"text": "new"}, config),
            lambda config: batch_actions("work", config, remove=["1"]),
            lambda config: restore(["1"], config),
            lambda config: move("work", "home", ["1"], config),
            lambda config: copy("work", "home", ["1"], config),
            lambda config: prune("work", False, True, config),
            lambda config: new_list("home", None, config),
            lambda config: rename("work", "office", config),
            lambda config: delete_confirmed("work", config),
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
        add("work", ["open", "done", "removed"], {}, config)
        batch_actions("work", config, done=["2"])
        batch_actions("work", config, remove=["3"])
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
        add("work", ["a"], {}, config)
        batch_actions("work", config, done=["1"])
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            [view], _ = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["a"]

    def test_auto_prune_ignores_lock_without_done_items(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("work", ["a"], {}, config)
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            [view], _ = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["a"]

    def test_auto_prune_needs_lock_for_done_items(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("work", ["open", "done"], {}, config)
        batch_actions("work", config, done=["2"])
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
        add("work", ["open", "done"], {}, config)
        batch_actions("work", config, done=["2"])
        monkeypatch.setattr("taskli.logic.storage_lock", add_then_lock)

        [view], _ = list_view("work", Filter(), False)

        saved = load_list(taskli_env, "work")
        assert [item.text for item in view.items] == ["open", "late"]
        assert [item.text for item in saved.items] == ["open", "late"]


class TestStoragePath:
    def test_returns_env_dir(self, taskli_env):
        assert storage_path() == taskli_env


class TestLastView:
    def test_round_trips_recorded_view(self, taskli_env):
        record_view({"list": "work", "all": True, "tags": ["urgent"]})

        view = last_view()

        assert view == {"list": "work", "all": True, "tags": ["urgent"]}

    def test_none_when_nothing_recorded(self, taskli_env):
        assert last_view() is None
