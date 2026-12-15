from datetime import timedelta

import pytest

from taskli.commands.add import add
from taskli.commands.lists import delete_confirmed, list_entries, rename
from taskli.commands.migrate import migrate
from taskli.commands.result import CommandResult
from taskli.commands.status import batch_actions
from taskli.commands.trash import restore, trash_entries
from taskli.env import TRASH_FILE_NAME
from taskli.models.attributes import Status
from taskli.models.lists import TaskliList
from taskli.models.trash import TrashEntry
from taskli.storage.config import save_config
from taskli.storage.lists import list_file_path, load_list, save_list
from taskli.storage.trash import load_trash, save_trash, trash_file_path
from utils import (
    add_item,
    copy_file,
    failing_writes,
    ids_and_texts,
    link_list,
    resource_text,
    trashed_texts,
)


def age_trash(storage_dir, days):
    trash = load_trash(storage_dir)
    for entry in trash.entries:
        entry.removed_at -= timedelta(days=days)
    save_trash(storage_dir, trash)


def relabel_newest_entry(storage_dir, list_name):
    trash = load_trash(storage_dir)
    trash.entries[0].list_name = list_name
    save_trash(storage_dir, trash)


class TestTrashEntries:
    def test_empty_without_trash_file(self, taskli_env):
        assert trash_entries() == []

    def test_newest_removal_first(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})
        batch_actions("work", remove=["1"])
        batch_actions("home", remove=["2"])

        entries = trash_entries()

        assert all(isinstance(entry, TrashEntry) for entry in entries)
        assert [(e.item.text, e.list_name) for e in entries] == [
            ("b", "home"),
            ("a", "work"),
        ]

    def test_expired_entry_kept_until_next_write(self, taskli_env, config):
        add("work", ["old", "new"], {})
        batch_actions("work", remove=["1"])
        age_trash(taskli_env, 31)

        assert trashed_texts() == ["old"]

        batch_actions("work", remove=["2"])

        assert trashed_texts() == ["new"]

    def test_never_reuses_expired_id_after_lost_counter(
        self, taskli_env, config
    ):
        add("work", ["new", "old"], {})
        batch_actions("work", remove=["2"])
        age_trash(taskli_env, 31)
        (taskli_env / ".taskli.next-id").unlink()
        batch_actions("work", remove=["1"])
        assert trashed_texts() == ["new"]

        result = add("work", ["c"], {})

        assert [c.summary for c in result.changes] == ["added #3 c (work)"]

    def test_zero_retention_keeps_entries(self, taskli_env, config):
        config.trash_retention_days = 0
        save_config(taskli_env, config)
        add("work", ["old", "new"], {})
        batch_actions("work", remove=["1"])
        age_trash(taskli_env, 1000)

        batch_actions("work", remove=["2"])

        assert trashed_texts() == ["new", "old"]


class TestRestore:
    def test_brings_back_item_unchanged(self, taskli_env, config):
        modifiers = {
            "priority": "high",
            "tags": ["urgent"],
            "due_date": "01-15-2026",
            "description": "the details",
        }
        add("work", ["parent"], modifiers)
        add("work", ["child"], {}, parent_id="1")
        batch_actions("work", in_progress=["1"])
        batch_actions("work", done=["1.1"])
        [original] = load_list(taskli_env, "work").items
        batch_actions("work", remove=["1"])

        restore(["1"])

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
        save_config(taskli_env, config)
        add("work.sub", ["a"], {})
        batch_actions("work.sub", remove=["1"])

        result = restore(["1"])

        assert isinstance(result, CommandResult)
        assert result.exit_code == 0
        assert result.warnings == []
        assert [c.summary for c in result.changes] == [
            "restored #1 a (work/sub)"
        ]
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("restored", "1", "a", "work/sub")]
        assert [tl.name for tl in result.tree_view] == ["work.sub"]
        assert trash_entries() == []

    def test_finds_renumbered_parent(self, taskli_env, config):
        add("work", ["root"], {})
        add("work", ["first", "parent"], {}, parent_id="1")
        add("work", ["child"], {}, parent_id="1.2")
        batch_actions("work", remove=["1.2.1"])
        batch_actions("work", remove=["1.1"])

        result = restore(["2"])

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1.1.1", "child")
        ]
        [root] = load_list(taskli_env, "work").items
        [parent] = root.children
        assert parent.text == "parent"
        assert [child.text for child in parent.children] == ["child"]

    def test_item_gets_old_id_back(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})
        batch_actions("work", remove=["1"])
        add("work", ["c"], {})

        result = restore(["1"])

        assert [c.summary for c in result.changes] == ["restored #1 a (work)"]
        assert ids_and_texts(taskli_env, "work") == [
            ("1", "a"),
            ("2", "b"),
            ("3", "c"),
        ]

    def test_used_id_is_replaced(self, taskli_env, config):
        add("work", ["a"], {})
        batch_actions("work", remove=["1"])
        home = TaskliList(name="home")
        add_item(home, "other", item_id="1")
        save_list(taskli_env, home)

        result = restore(["1"])

        assert [c.summary for c in result.changes] == ["restored #2 a (work)"]
        assert ids_and_texts(taskli_env, "work") == [("2", "a")]
        assert ids_and_texts(taskli_env, "home") == [("1", "other")]

    def test_id_shared_in_one_call_is_replaced(self, taskli_env, config):
        add("work", ["a"], {})
        copy_file(taskli_env, "work", "home")
        batch_actions("work", remove=["1"])
        batch_actions("home", remove=["1"])

        result = restore(["1", "2"])

        assert [(c.item_id, c.list_name) for c in result.changes] == [
            ("1", "home"),
            ("2", "work"),
        ]

    def test_migrated_trash(self, taskli_env, config):
        (taskli_env / "inbox.json").write_text(resource_text("list_v1.json"))
        trash_file_path(taskli_env).write_text(resource_text("trash_v1.json"))
        assert "migrated 'trash'." in migrate().messages

        result = restore(["1", "2"])

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("4", "plan the offsite"),
            ("1.2", "announce the release"),
        ]
        items = load_list(taskli_env, "inbox").items
        assert [item.id for item in items] == ["1", "2", "3", "4"]
        assert [child.id for child in items[3].children] == ["4.1"]

    def test_parent_gone_goes_to_top_level(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")
        batch_actions("work", remove=["1.1"])
        batch_actions("work", remove=["1"])

        result = restore(["2"])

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
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")
        batch_actions("work", remove=["1.1"])
        batch_actions("work", remove=["1"])

        result = restore(numbers)

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1", "parent"),
            ("1.1", "child"),
        ]
        [parent] = load_list(taskli_env, "work").items
        assert [child.text for child in parent.children] == ["child"]

    def test_unknown_number_writes_nothing(self, taskli_env, config):
        add("work", ["a", "b"], {})
        batch_actions("work", remove=["1"])
        age_trash(taskli_env, 31)
        paths = [
            list_file_path(taskli_env, "work"),
            trash_file_path(taskli_env),
        ]
        before = [path.read_text() for path in paths]

        result = restore(["9"])

        assert result.exit_code == 1
        assert result.warnings == ["no item numbered 9 in the trash."]
        assert result.messages == []
        assert result.changes == []
        assert result.tree_view is None
        assert [path.read_text() for path in paths] == before

    def test_unknown_number_among_valid_warns(self, taskli_env, config):
        add("work", ["a"], {})
        batch_actions("work", remove=["1"])

        result = restore(["9", "1"])

        assert result.exit_code == 1
        assert result.warnings == ["no item numbered 9 in the trash."]
        assert [c.summary for c in result.changes] == ["restored #1 a (work)"]
        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["a"]

    def test_recreates_deleted_list(self, taskli_env, config):
        add("work.sub", ["a"], {})
        batch_actions("work.sub", remove=["1"])
        delete_confirmed("work")

        restore(["1"])

        assert [name for name, _ in list_entries()] == ["work", "work.sub"]
        items = load_list(taskli_env, "work.sub").items
        assert [item.text for item in items] == ["a"]

    def test_several_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})
        add("home", ["c"], {})
        batch_actions("work", remove=["1", "2"])
        batch_actions("home", remove=["3"])

        result = restore(["1", "2", "3"])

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
        save_config(taskli_env, config)
        add("work", ["low task"], {"priority": "low"})
        add("work", ["high task"], {"priority": "high"})
        batch_actions("work", remove=["2"])

        result = restore(["1"])

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("2", "high task")
        ]
        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["high task", "low task"]

    def test_follows_renamed_list(self, taskli_env, config):
        add("work", ["a"], {})
        add("work.sub", ["b"], {})
        batch_actions("work", remove=["1"])
        batch_actions("work.sub", remove=["2"])
        rename("work", "office")

        restore(["1", "2"])

        assert [name for name, _ in list_entries()] == ["office", "office.sub"]
        [item] = load_list(taskli_env, "office").items
        [sub_item] = load_list(taskli_env, "office.sub").items
        assert item.text == "a"
        assert sub_item.text == "b"

    def test_expired_entry_restores_and_purges_rest(self, taskli_env, config):
        add("work", ["a", "b"], {})
        batch_actions("work", remove=["1", "2"])
        age_trash(taskli_env, 31)

        result = restore(["1"])

        assert result.exit_code == 0
        assert [c.text for c in result.changes] == ["a"]
        assert trash_entries() == []

    def test_one_list_in_two_spellings(self, case_insensitive_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})
        batch_actions("work", remove=["1"])
        batch_actions("work", remove=["2"])
        relabel_newest_entry(case_insensitive_env, "Work")

        result = restore(["1", "2"])

        assert [tl.name for tl in result.tree_view] == ["work"]
        assert ids_and_texts(case_insensitive_env, "work") == [
            ("1", "a"),
            ("2", "b"),
        ]

    def test_symlinked_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})
        link_list(taskli_env, "home", "work")
        batch_actions("work", remove=["1"])
        batch_actions("work", remove=["2"])
        relabel_newest_entry(taskli_env, "home")

        result = restore(["1", "2"])

        assert len(result.tree_view) == 1
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]


class TestWriteOrder:
    def test_interrupted_restore_keeps_item_in_trash(
        self, taskli_env, monkeypatch
    ):
        add("work", ["a"], {})
        batch_actions("work", remove=["1"])

        with failing_writes(monkeypatch, TRASH_FILE_NAME):
            with pytest.raises(OSError, match="disk full"):
                restore(["1"])

        assert [i.text for i in load_list(taskli_env, "work").items] == ["a"]
        assert trashed_texts() == ["a"]

    def test_interrupted_remove_keeps_item_in_list(
        self, taskli_env, monkeypatch
    ):
        add("work", ["a"], {})

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(OSError, match="disk full"):
                batch_actions("work", remove=["1"])

        assert [i.text for i in load_list(taskli_env, "work").items] == ["a"]
        assert trashed_texts() == ["a"]
