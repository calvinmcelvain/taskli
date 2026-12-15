import pytest

from taskli.commands.add import add
from taskli.commands.status import batch_actions
from taskli.commands.transfer import copy, move
from taskli.models.attributes import Status
from taskli.storage.config import save_config
from taskli.storage.lists import list_file_path, load_list
from utils import failing_writes, ids_and_texts, link_list, save_shared_id


class TestMove:
    def test_moves_and_returns_target_view(self, taskli_env, config):
        add("src", ["task"], {})

        result = move("src", "dst", [])

        assert result.item_view.name == "dst"
        assert [i.text for i in result.item_view.items] == ["task"]
        assert load_list(taskli_env, "src").items == []

    def test_missing_id_taints_exit_and_moves_rest(self, taskli_env, config):
        add("src", ["task"], {})

        result = move("src", "dst", ["1", "99"])

        assert result.exit_code == 1
        assert len(result.messages) == 1
        assert len(result.warnings) == 1
        assert load_list(taskli_env, "src").items == []

    def test_duplicate_id_moves_once(self, taskli_env, config):
        add("src", ["a", "b"], {})

        result = move("src", "dst", ["1", "1"])

        assert len(result.messages) == 1
        assert len(load_list(taskli_env, "dst").items) == 1

    def test_nested_path_partial_success(self, taskli_env, config):
        add("src", ["parent"], {})
        add("src", ["child"], {}, parent_id="1")

        result = move("src", "dst", ["1.1", "1.9"])

        assert result.exit_code == 1
        assert len(result.messages) == 1
        assert len(result.warnings) == 1
        assert [i.text for i in load_list(taskli_env, "dst").items] == [
            "child"
        ]
        assert load_list(taskli_env, "src").items[0].children == []

    def test_ancestor_and_child_moves_once(self, taskli_env, config):
        add("src", ["parent"], {})
        add("src", ["child"], {}, parent_id="1")

        result = move("src", "dst", ["1", "1.1"])

        assert result.exit_code == 0
        assert len(result.messages) == 1
        assert load_list(taskli_env, "src").items == []

        target = load_list(taskli_env, "dst")
        assert [i.text for i in target.items] == ["parent"]
        assert [c.text for c in target.items[0].children] == ["child"]

    def test_change_has_target_path(self, taskli_env, config):
        config.sublist_delimiter = "/"
        save_config(taskli_env, config)
        add("dst.sub", ["existing"], {})
        add("src", ["task"], {})

        result = move("src", "dst.sub", ["2"])

        assert result.messages == ["moved #2 from 'src' to 'dst/sub'."]
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("moved", "2", "task", "dst/sub")]

    def test_keeps_id_and_status(self, taskli_env, config):
        add("src", ["task"], {})
        batch_actions("src", done=["1"])
        [original] = load_list(taskli_env, "src").items

        move(None, "dst", ["1"])

        [moved] = load_list(taskli_env, "dst").items
        assert moved.id == "1"
        assert moved.status is Status.DONE
        assert moved.completed_at == original.completed_at

    def test_subtask_gets_new_id(self, taskli_env, config):
        add("src", ["parent"], {})
        add("src", ["a", "b"], {}, parent_id="1")

        result = move(None, "dst", ["1.1", "1.2"])

        assert result.messages == [
            "moved #1.1 from 'src' to 'dst'.",
            "moved #1.2 from 'src' to 'dst'.",
        ]
        assert ids_and_texts(taskli_env, "dst") == [("2", "a"), ("3", "b")]

    def test_moves_from_several_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})
        add("dst", ["c"], {})

        result = move(None, "dst", ["1", "2", "99"])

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
        add("src", ["a", "b"], {})
        add("src", ["child"], {}, parent_id="1")

        result = move(list_name, "src", ["2", "1.1"])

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
        add("src", ["a"], {})
        add("src", ["b"], {})

        move(None, "SRC", ["1"])

        assert ids_and_texts(case_insensitive_env, "src") == [
            ("1", "a"),
            ("2", "b"),
        ]

    def test_within_renamed_list_in_other_case(
        self, case_insensitive_env, config
    ):
        add("work", ["a"], {})
        add("work", ["b"], {})

        # renamed by hand, so the file still holds the old name.
        list_file_path(case_insensitive_env, "work").rename(
            list_file_path(case_insensitive_env, "notes")
        )

        result = move("notes", "Notes", [])

        assert result.exit_code == 0
        assert result.item_view.name == "notes"
        assert ids_and_texts(case_insensitive_env, "notes") == [
            ("1", "a"),
            ("2", "b"),
        ]

    def test_between_symlinked_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})
        link_list(taskli_env, "home", "work")

        result = move("work", "home", ["1"])

        assert result.exit_code == 0
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]
        assert list_file_path(taskli_env, "home").is_symlink()

    def test_id_shared_in_source_warns_once(self, taskli_env, config):
        save_shared_id(taskli_env)

        result = move("work", "home", [])

        assert result.exit_code == 1
        assert len(result.warnings) == 1
        assert ids_and_texts(taskli_env, "home") == [("2", "c")]
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("1", "b")]

    def test_id_already_in_target_gets_new_one(self, taskli_env, config):
        add("work", ["task"], {})
        list_file_path(taskli_env, "home").write_bytes(
            list_file_path(taskli_env, "work").read_bytes()
        )

        result = move("work", "home", ["1"])

        items = load_list(taskli_env, "home").items
        assert result.exit_code == 0
        assert [item.id for item in items] == ["1", "2"]
        assert load_list(taskli_env, "work").items == []

    def test_interrupted_move_keeps_item(
        self, taskli_env, config, monkeypatch
    ):
        add("src", ["a"], {})

        with failing_writes(monkeypatch, "src.json"):
            with pytest.raises(OSError, match="disk full"):
                move(None, "dst", ["1"])

        assert ids_and_texts(taskli_env, "src") == [("1", "a")]
        assert ids_and_texts(taskli_env, "dst") == [("1", "a")]


class TestCopy:
    def test_copies_leaving_source_intact(self, taskli_env, config):
        add("src", ["task"], {})

        result = copy("src", "dst", [])

        assert [i.text for i in result.item_view.items] == ["task"]
        assert len(load_list(taskli_env, "src").items) == 1

    def test_duplicate_id_copies_once(self, taskli_env, config):
        add("src", ["a", "b"], {})

        result = copy("src", "dst", ["1", "1"])

        assert len(result.messages) == 1
        assert len(load_list(taskli_env, "dst").items) == 1

    def test_copies_nested_path_partial_success(self, taskli_env, config):
        add("src", ["parent"], {})
        add("src", ["child"], {}, parent_id="1")

        result = copy("src", "dst", ["1.1", "1.9"])

        assert result.exit_code == 1
        assert len(result.warnings) == 1
        assert [i.text for i in result.item_view.items] == ["child"]
        assert len(load_list(taskli_env, "src").items[0].children) == 1

    def test_ancestor_and_child_copies_once(self, taskli_env, config):
        add("src", ["parent"], {})
        add("src", ["child"], {}, parent_id="1")

        result = copy("src", "dst", ["1", "1.1"])

        assert result.exit_code == 0

        target = load_list(taskli_env, "dst")
        assert [i.text for i in target.items] == ["parent"]
        assert [c.text for c in target.items[0].children] == ["child"]

    def test_change_has_target_path(self, taskli_env, config):
        add("dst", ["existing"], {})
        add("src", ["task"], {})

        result = copy("src", "dst", ["2"])

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("copied", "3", "task", "dst")]

    def test_copies_from_several_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = copy(None, "dst", ["1", "99", "2"])

        assert result.exit_code == 1
        assert result.messages == [
            "copied #1 from 'work' to 'dst'.",
            "copied #2 from 'home' to 'dst'.",
        ]
        assert ids_and_texts(taskli_env, "dst") == [("3", "a"), ("4", "b")]
        assert ids_and_texts(taskli_env, "work") == [("1", "a")]
        assert ids_and_texts(taskli_env, "home") == [("2", "b")]

    def test_within_one_list(self, taskli_env, config):
        add("src", ["a"], {})
        add("src", ["child"], {}, parent_id="1")
        batch_actions("src", done=["1"])

        copy(None, "src", ["1"])

        original, copied = load_list(taskli_env, "src").items
        assert original.id == "1"
        assert original.status is Status.DONE
        assert copied.id == "2"
        assert copied.status is Status.TODO
        assert [child.id for child in copied.children] == ["2.1"]

    def test_between_symlinked_lists(self, taskli_env, config):
        add("work", ["a"], {})
        link_list(taskli_env, "home", "work")

        copy("work", "home", ["1"])

        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "a")]
