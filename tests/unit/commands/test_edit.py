import pytest

from taskli.commands.add import add
from taskli.commands.edit import edit
from taskli.commands.status import batch_actions
from taskli.exceptions import (
    AmbiguousItemError,
    InvalidModifierValueError,
    InvalidPlacementError,
    ItemNotFoundError,
)
from taskli.models.attributes import Priority, Status
from taskli.storage.config import save_config
from taskli.storage.lists import load_list
from utils import (
    copy_file,
    failing_writes,
    file_contents,
    ids_and_texts,
    item_texts,
)


class TestEdit:
    def test_updates_item_text(self, taskli_env, config):
        add("work", ["old"], {})

        result = edit("work", ["1"], {"text": "new"})

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == ["updated #1 new (work)"]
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

        assert [c.summary for c in result.changes] == [
            "updated #1.1 b2 (work)"
        ]

    def test_several_ids_keep_user_order(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})

        result = edit("work", ["3", "1"], {"priority": "high"})

        assert result.exit_code == 0
        assert result.warnings == []
        assert [c.summary for c in result.changes] == [
            "updated #3 c (work)",
            "updated #1 a (work)",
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
        assert [c.summary for c in result.changes] == ["updated #1 a (work)"]
        assert result.warnings == []

    def test_missing_id_among_several_warns(self, taskli_env, config):
        add("work", ["a", "b"], {})

        result = edit("work", ["1", "99", "2"], {"priority": "high"})

        assert result.exit_code == 1
        assert [c.summary for c in result.changes] == [
            "updated #1 a (work)",
            "updated #2 b (work)",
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
        assert [c.summary for c in result.changes] == [
            "updated #1 a (work)",
            "updated #2 b (home)",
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
        assert result.warnings == []
        assert [
            (c.action, c.item_id, c.text, c.list_name, c.notes)
            for c in result.changes
        ] == [
            (
                "updated",
                "2.1",
                "new",
                "home",
                ("moved from 'work/sub', where it was #1",),
            )
        ]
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

        assert [c.summary for c in result.changes] == ["added #3 c (work)"]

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

        assert [c.summary for c in result.changes] == [
            "updated #3 child (work)"
        ]
        assert result.item_view.items[0].children == []
        assert ids_and_texts(taskli_env, "work") == [
            ("1", "parent"),
            ("3", "child"),
        ]

    def test_unnested_root_keeps_id(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["b"], {})

        result = edit("work", ["1"], {}, parent_id="")

        assert [c.summary for c in result.changes] == ["updated #1 a (work)"]
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("2", "b")]


class TestEditPlacement:
    def test_before_sibling(self, taskli_env, config, manual):
        add("work", ["a", "b", "c"], {})

        result = edit("work", ["3"], {}, anchor="1")

        assert [c.summary for c in result.changes] == ["updated #3 c (work)"]
        assert ids_and_texts(taskli_env, "work") == [
            ("3", "c"),
            ("1", "a"),
            ("2", "b"),
        ]

    def test_after_sibling(self, taskli_env, config, manual):
        add("work", ["a", "b", "c"], {})

        edit("work", ["1"], {}, anchor="3", after=True)

        assert item_texts(taskli_env, "work") == ["b", "c", "a"]

    def test_applies_modifiers_too(self, taskli_env, config, manual):
        add("work", ["a", "b"], {})

        edit("work", ["2"], {"text": "new"}, anchor="1")

        assert item_texts(taskli_env, "work") == ["new", "a"]

    def test_subtasks_are_renumbered(self, taskli_env, config, manual):
        add("work", ["p"], {})
        add("work", ["a", "b", "c"], {}, parent_id="1")

        result = edit("work", ["1.3"], {}, anchor="1.1")

        assert [c.summary for c in result.changes] == ["updated #1.1 c (work)"]
        [parent] = load_list(taskli_env, "work").items
        assert [(c.id, c.text) for c in parent.children] == [
            ("1.1", "c"),
            ("1.2", "a"),
            ("1.3", "b"),
        ]

    def test_finds_anchor_across_lists(self, taskli_env, config, manual):
        add("work", ["a", "b"], {})

        edit(None, ["2"], {}, anchor="1")

        assert item_texts(taskli_env, "work") == ["b", "a"]

    @pytest.mark.parametrize(
        ("item_id", "anchor"),
        [("1", "1.1"), ("1.1", "2"), ("1", "1")],
        ids=["parent-child", "child-root", "itself"],
    )
    def test_not_siblings_changes_nothing(
        self, taskli_env, config, manual, item_id, anchor
    ):
        add("work", ["a", "b"], {})
        add("work", ["child"], {}, parent_id="1")
        before = file_contents(taskli_env)

        with pytest.raises(InvalidPlacementError):
            edit("work", [item_id], {"text": "new"}, anchor=anchor)

        assert file_contents(taskli_env) == before

    def test_anchor_in_other_list_changes_nothing(
        self, taskli_env, config, manual
    ):
        add("work", ["a"], {})
        add("home", ["b"], {})
        before = file_contents(taskli_env)

        with pytest.raises(InvalidPlacementError, match="same parent"):
            edit(None, ["1"], {"text": "new"}, anchor="2")

        assert file_contents(taskli_env) == before

    def test_missing_anchor_changes_nothing(self, taskli_env, config, manual):
        add("work", ["a"], {})
        before = file_contents(taskli_env)

        with pytest.raises(ItemNotFoundError, match="no item with id 9"):
            edit("work", ["1"], {"text": "new"}, anchor="9")

        assert file_contents(taskli_env) == before

    def test_needs_manual_sort(self, taskli_env, config):
        add("work", ["a", "b"], {})
        before = file_contents(taskli_env)

        with pytest.raises(InvalidPlacementError, match="default_sort manual"):
            edit("work", ["2"], {}, anchor="1")

        assert file_contents(taskli_env) == before
