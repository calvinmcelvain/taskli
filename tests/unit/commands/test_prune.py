from datetime import datetime

import pytest

from taskli.commands.add import add
from taskli.commands.prune import prune
from taskli.commands.status import batch_actions
from taskli.commands.trash import restore, trash_entries
from taskli.exceptions import CorruptedTrashFileError
from taskli.models.lists import TaskliList
from taskli.storage.config import save_config
from taskli.storage.lists import list_file_path, load_list, save_list
from taskli.storage.trash import trash_file_path
from utils import add_item, add_subtask, link_list, trashed_texts


class TestPrune:
    def test_returns_tree_view_and_change(self, taskli_env, config):
        add("work", ["task"], {})
        batch_actions("work", done=["1"])

        result = prune("work", False, True)

        assert result.tree_view is not None
        assert [c.summary for c in result.changes] == ["pruned #1 task (work)"]
        assert result.messages == []
        assert load_list(taskli_env, "work").items == []

    def test_silent_omits_tree_view(self, taskli_env, config):
        add("work", ["task"], {})
        batch_actions("work", done=["1"])
        config.silent_prune = True
        save_config(taskli_env, config)

        result = prune("work", False, True)

        assert result.tree_view is None
        assert [c.summary for c in result.changes] == ["pruned #1 task (work)"]
        assert load_list(taskli_env, "work").items == []

    def test_silent_all_omits_tree_view(self, taskli_env, config):
        add("work", ["task"], {})
        batch_actions("work", done=["1"])
        add("work.sub", ["child"], {})
        batch_actions("work.sub", done=["2"])
        config.silent_prune = True
        save_config(taskli_env, config)

        result = prune("work", True, True)

        assert result.tree_view is None
        assert [c.list_name for c in result.changes] == ["work", "work.sub"]
        assert load_list(taskli_env, "work.sub").items == []

    def test_changes_keep_pre_prune_paths(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})
        batch_actions("work", done=["1", "3"])

        result = prune("work", False, True)

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [
            ("pruned", "1", "a", "work"),
            ("pruned", "3", "c", "work"),
        ]

    def test_all_reports_default_list_once(self, taskli_env, config):
        config.prune_to_trash = True
        save_config(taskli_env, config)
        add("inbox", ["a"], {})
        add("work", ["b"], {})
        batch_actions("inbox", done=["1"])
        batch_actions("work", done=["2"])

        result = prune("inbox", True, False)

        assert [c.summary for c in result.changes] == [
            "pruned #1 a (inbox)",
            "pruned #2 b (work)",
        ]
        assert [tl.name for tl in result.tree_view] == ["inbox", "work"]
        assert trashed_texts() == ["b", "a"]

    def test_all_prunes_symlinked_list_once(self, taskli_env, config):
        config.prune_to_trash = True
        save_config(taskli_env, config)
        add("work", ["a"], {})
        batch_actions("work", done=["1"])
        link_list(taskli_env, "home", "work")

        result = prune("inbox", True, False)

        assert result.messages == []
        assert [c.text for c in result.changes] == ["a"]
        assert trashed_texts() == ["a"]
        assert load_list(taskli_env, "work").items == []
        assert list_file_path(taskli_env, "home").is_symlink()

    def test_all_prunes_default_list_in_other_case_once(
        self, case_insensitive_env, config
    ):
        config.prune_to_trash = True
        save_config(case_insensitive_env, config)
        add("notes", ["a"], {})
        batch_actions("notes", done=["1"])

        result = prune("Notes", True, False)

        assert [c.summary for c in result.changes] == ["pruned #1 a (notes)"]
        assert trashed_texts() == ["a"]
        assert load_list(case_insensitive_env, "notes").items == []

    def test_nothing_to_prune_says_so_once(self, taskli_env, config):
        add("work", ["task"], {})

        result = prune("work", False, True)

        assert result.changes == []
        assert result.messages == ["nothing to prune."]

    def test_all_nothing_to_prune_says_so_once(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})
        add("work.sub", ["c"], {})

        result = prune("work", True, False)

        assert result.changes == []
        assert result.messages == ["nothing to prune."]

    def test_skips_trash_by_default(self, taskli_env, config):
        add("work", ["task"], {})
        batch_actions("work", done=["1"])

        prune("work", False, True)

        assert not trash_file_path(taskli_env).exists()

    def test_done_subtree_is_one_trash_entry(self, taskli_env, config):
        config.prune_to_trash = True
        save_config(taskli_env, config)
        add("work", ["open"], {})
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="2")
        batch_actions("work", done=["2", "2.1"])

        result = prune("work", False, True)

        assert [c.text for c in result.changes] == ["child", "parent"]
        [entry] = trash_entries()
        assert entry.item.id == "2"
        assert entry.item.text == "parent"
        assert [child.text for child in entry.item.children] == ["child"]
        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["open"]

    def test_nested_item_restores_under_parent(self, taskli_env, config):
        config.prune_to_trash = True
        save_config(taskli_env, config)
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")
        batch_actions("work", done=["1.1"])
        prune("work", False, True)

        restore(["1"])

        [parent] = load_list(taskli_env, "work").items
        assert [child.text for child in parent.children] == ["child"]

    def test_trashes_subtask_of_shared_id(self, taskli_env, config):
        config.prune_to_trash = True
        save_config(taskli_env, config)
        work = TaskliList(name="work")
        add_item(work, "parent", item_id="1", created_at=datetime(2026, 1, 2))
        add_subtask(work, "1", "child")
        work.get_item("1.1").mark_done()
        add_item(work, "other", item_id="1", created_at=datetime(2026, 1, 1))
        work.items.reverse()
        save_list(taskli_env, work)

        prune("work", False, True)
        restore(["1"])

        other, parent = load_list(taskli_env, "work").items
        assert other.children == []
        assert parent.text == "parent"
        assert [child.text for child in parent.children] == ["child"]

    def test_corrupted_trash_leaves_list_untouched(self, taskli_env, config):
        config.prune_to_trash = True
        save_config(taskli_env, config)
        add("work", ["task"], {})
        batch_actions("work", done=["1"])
        trash_file_path(taskli_env).write_text("not json")

        with pytest.raises(CorruptedTrashFileError):
            prune("work", False, True)

        assert len(load_list(taskli_env, "work").items) == 1
