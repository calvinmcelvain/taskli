import pytest

from taskli.commands.add import add
from taskli.commands.edit import edit
from taskli.commands.status import batch_actions
from taskli.exceptions import (
    AmbiguousItemError,
    InvalidModifierValueError,
    ItemNotFoundError,
)
from taskli.models.attributes import Priority, Status
from taskli.storage.config import save_config
from taskli.storage.lists import load_list
from utils import copy_file, failing_writes, file_contents, ids_and_texts


class TestEdit:
    def test_updates_item_text(self, taskli_env, config):
        add("work", ["old"], {})

        result = edit("work", ["1"], {"text": "new"})

        assert result.exit_code == 0
        assert result.messages == ["updated #1 in 'work'."]
        assert result.item_view.items[0].text == "new"

    def test_add_tag_appends_to_existing_tags(self, taskli_env, config):
        add("work", ["x"], {"tags": ["a"]})

        result = edit("work", ["1"], {"add_tag": ["b"]})

        assert result.item_view.items[0].tags == ["a", "b"]

    def test_records_updated_change(self, taskli_env, config):
        add("work", ["old"], {})

        result = edit("work", ["1"], {"text": "new"})

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [("updated", "1", "new", "work")]
        assert load_list(taskli_env, "work").items[0].text == "new"

    def test_parent_id_change_has_nested_id(self, taskli_env, config):
        add("work", ["a", "b"], {})

        result = edit("work", ["2"], {"text": "b2"}, parent_id="1")

        assert result.messages == ["updated #1.1 in 'work'."]
        assert [(c.item_id, c.text) for c in result.changes] == [("1.1", "b2")]

    def test_several_ids_keep_user_order(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})

        result = edit("work", ["3", "1"], {"priority": "high"})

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
        add("work", ["a", "b"], {})

        result = edit("work", ["1", "2"], {"tags": ["t"]})

        first, second = result.item_view.items
        assert first.tags is not second.tags
        assert first.tags == second.tags == ["t"]

    def test_duplicate_id_acts_once(self, taskli_env, config):
        add("work", ["a"], {})

        result = edit("work", ["1", "1"], {"priority": "high"})

        assert result.exit_code == 0
        assert result.messages == ["updated #1 in 'work'."]
        assert len(result.changes) == 1
        assert result.warnings == []

    def test_missing_id_among_several_warns(self, taskli_env, config):
        add("work", ["a", "b"], {})

        result = edit("work", ["1", "99", "2"], {"priority": "high"})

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
        add("work", ["a"], {})

        with pytest.raises(ItemNotFoundError, match="no item with id 99"):
            edit("work", ["99"], {"priority": "high"})

    def test_bad_value_changes_nothing(self, taskli_env, config):
        add("work", ["a", "b"], {})

        with pytest.raises(InvalidModifierValueError):
            edit(
                "work",
                ["1", "2"],
                {"tags": ["t"], "priority": "nonsense"},
            )

        items = load_list(taskli_env, "work").items
        assert all(item.tags == [] for item in items)
        assert all(item.priority is Priority.MEDIUM for item in items)

    def test_bad_value_wins_over_missing_id(self, taskli_env, config):
        add("work", ["a"], {})

        with pytest.raises(InvalidModifierValueError):
            edit("work", ["99"], {"priority": "nonsense"})

    def test_edits_across_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = edit(None, ["1", "2"], {"priority": "high"})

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
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = edit(None, ["1", "99", "2"], {"text": "new"})

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 99."]
        assert ids_and_texts(taskli_env, "work") == [("1", "new")]
        assert ids_and_texts(taskli_env, "home") == [("2", "new")]

    def test_nests_under_parent_in_other_list(self, taskli_env, config):
        config.sublist_delimiter = "/"
        save_config(taskli_env, config)
        add("work.sub", ["a"], {})
        add("home", ["parent"], {})
        add("home", ["first"], {}, parent_id="2")
        batch_actions("work.sub", done=["1"])

        result = edit(None, ["1"], {"text": "new"}, parent_id="2")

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
        add("work", ["a"], {})
        add("home", ["parent"], {})

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(OSError, match="disk full"):
                edit(None, ["1"], {}, parent_id="2")

        assert ids_and_texts(taskli_env, "work") == [("1", "a")]
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["a"]

    def test_nested_id_is_retired(self, taskli_env, config):
        add("work", ["a", "b"], {})
        edit(None, ["2"], {}, parent_id="1")

        result = add("work", ["c"], {})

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
        add("work", ["a"], {})
        add("home", ["b"], {})
        copy_file(taskli_env, "home", "away")
        before = file_contents(taskli_env)

        with pytest.raises(error, match=f"id {parent_id}\\b"):
            edit(
                list_name,
                ["1"],
                {"text": "new"},
                parent_id=parent_id,
            )

        assert file_contents(taskli_env) == before

    def test_unnested_subtask_gets_new_id(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")
        add("home", ["other"], {})

        result = edit(None, ["1.1"], {}, parent_id="")

        assert result.messages == ["updated #3 in 'work'."]
        assert result.item_view.items[0].children == []
        assert ids_and_texts(taskli_env, "work") == [
            ("1", "parent"),
            ("3", "child"),
        ]

    def test_unnested_root_keeps_id(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})

        result = edit("work", ["1"], {}, parent_id="")

        assert result.messages == ["updated #1 in 'work'."]
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]
