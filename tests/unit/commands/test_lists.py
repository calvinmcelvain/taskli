import pytest

from taskli.commands.add import add
from taskli.commands.config import set_config
from taskli.commands.lists import (
    delete_confirmed,
    delete_prompt,
    has_any_lists,
    list_entries,
    new_list,
    rename,
    set_list_color,
)
from taskli.commands.status import batch_actions
from taskli.commands.trash import restore, trash_entries
from taskli.exceptions import CorruptedTrashFileError
from taskli.models.attributes import Color
from taskli.storage.config import load_config, save_config
from taskli.storage.lists import list_file_path, load_list
from taskli.storage.trash import trash_file_path


class TestSetListColor:
    def test_recolor_returns_view(self, taskli_env, config):
        add("work", ["a"], {})

        result = set_list_color("work", "teal")

        assert result.item_view.color == Color.TEAL
        assert load_list(taskli_env, "work").color == Color.TEAL


class TestRename:
    def test_renames_and_reports(self, taskli_env, config):
        add("work", ["a"], {})

        result = rename("work", "office")

        assert result.messages == ["renamed 'work' to 'office'."]
        assert "office" in [name for name, _ in list_entries()]

    def test_noop_when_same_name(self, taskli_env, config):
        add("work", ["a"], {})

        result = rename("work", "work")

        assert "already named" in result.messages[0]

    def test_updates_trash_entries(self, taskli_env, config):
        add("work", ["a"], {})
        add("work.sub", ["b"], {})
        add("home", ["c"], {})
        batch_actions("work", remove=["1"])
        batch_actions("work.sub", remove=["2"])
        batch_actions("home", remove=["3"])

        rename("work", "office")

        assert [entry.list_name for entry in trash_entries()] == [
            "home",
            "office.sub",
            "office",
        ]

    def test_deleted_sublist_restores_under_new_name(self, taskli_env, config):
        add("work.sub", ["a"], {})
        batch_actions("work.sub", remove=["1"])
        delete_confirmed("work.sub")

        rename("work", "office")
        restore(["1"])

        assert [name for name, _ in list_entries()] == ["office", "office.sub"]
        [item] = load_list(taskli_env, "office.sub").items
        assert item.text == "a"

    def test_too_deep_trashed_name_is_kept(self, taskli_env, config):
        add("work.sub", ["a"], {})
        add("work.sub.deep", ["b"], {})
        batch_actions("work.sub", remove=["1"])
        batch_actions("work.sub.deep", remove=["2"])
        delete_confirmed("work.sub")

        rename("work", "office.main")

        assert [entry.list_name for entry in trash_entries()] == [
            "work.sub.deep",
            "office.main.sub",
        ]

        result = restore(["1"])

        assert result.exit_code == 0
        [item] = load_list(taskli_env, "work.sub.deep").items
        assert item.text == "b"

    def test_shared_prefix_leaves_trash_entry(self, taskli_env, config):
        add("work", ["a"], {})
        add("workshop", ["b"], {})
        batch_actions("work", remove=["1"])
        batch_actions("workshop", remove=["2"])
        delete_confirmed("workshop")

        rename("work", "office")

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
        save_config(taskli_env, config)
        add("work", ["a"], {})
        batch_actions("work", remove=["1"])
        monkeypatch.setattr("taskli.workspace.save_trash", fail_save)

        with pytest.raises(OSError, match="disk full"):
            rename("work", "office")

        assert load_config(taskli_env).default_list == "office"
        assert [name for name, _ in list_entries()] == ["office"]

    def test_without_trashed_items_writes_no_trash(self, taskli_env, config):
        add("work", ["a"], {})

        rename("work", "office")

        assert not trash_file_path(taskli_env).exists()

    def test_corrupted_trash_renames_nothing(self, taskli_env, config):
        add("work", ["a"], {})
        list_path = list_file_path(taskli_env, "work")
        before = list_path.read_text()
        trash_file_path(taskli_env).write_text("not json")

        with pytest.raises(CorruptedTrashFileError):
            rename("work", "office")

        assert [name for name, _ in list_entries()] == ["work"]
        assert list_path.read_text() == before

    def test_same_name_ignores_corrupted_trash(self, taskli_env, config):
        add("work", ["a"], {})
        trash_path = trash_file_path(taskli_env)
        trash_path.write_text("not json")

        result = rename("work", "work")

        assert "already named" in result.messages[0]
        assert trash_path.read_text() == "not json"

    def test_new_parent_takes_config_color(self, taskli_env):
        set_config("default_color", "teal")
        add("a", ["x"], {})

        rename("a", "work.sub")

        assert load_list(taskli_env, "work").color is Color.TEAL

    def test_new_parent_inherits_color(self, taskli_env):
        new_list("proj", "coral")
        add("a", ["x"], {})

        rename("a", "proj.mid.deep")

        assert load_list(taskli_env, "proj.mid").color is Color.CORAL

    def test_new_parent_matches_one_made_by_add(self, taskli_env):
        set_config("default_color", "teal")
        add("other.sub", ["y"], {})
        add("a", ["x"], {})

        rename("a", "work.sub")

        assert (
            load_list(taskli_env, "work").color
            is load_list(taskli_env, "other").color
        )


class TestDeletePrompt:
    def test_names_descendants(self, taskli_env, config):
        add("work", ["a"], {})
        add("work.sub", ["b"], {})

        prompt = delete_prompt("work")

        assert "work.sub" in prompt
        assert "sublist(s)" in prompt

    def test_simple_when_no_descendants(self, taskli_env, config):
        add("work", ["a"], {})

        prompt = delete_prompt("work")

        assert prompt == "delete list 'work' and all its items?"


class TestDeleteConfirmed:
    def test_removes_list_and_reports(self, taskli_env, config):
        add("work", ["a"], {})

        result = delete_confirmed("work")

        assert result.messages == ["deleted list 'work'."]
        assert "work" not in [name for name, _ in list_entries()]


class TestListEntries:
    def test_pairs_name_with_color(self, taskli_env, config):
        add("work", ["a"], {})
        set_list_color("work", "teal")

        entries = list_entries()

        assert entries == [("work", Color.TEAL)]


class TestHasAnyLists:
    def test_false_on_fresh_env(self, taskli_env):
        assert has_any_lists() is False

    def test_true_once_a_list_exists(self, taskli_env, config):
        add("work", ["a"], {})

        assert has_any_lists() is True
