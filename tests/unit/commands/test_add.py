import pytest

from taskli.commands.add import NewItem, add
from taskli.commands.edit import edit
from taskli.commands.lists import delete_confirmed, new_list
from taskli.commands.prune import prune
from taskli.commands.result import Change, CommandResult
from taskli.commands.status import batch_actions
from taskli.exceptions import InvalidModifierValueError, ItemNotFoundError
from taskli.models.attributes import Color, Priority
from taskli.models.lists import TaskliList
from taskli.storage.config import save_config
from taskli.storage.lists import load_list
from taskli.storage.trash import trash_file_path
from utils import file_contents, ids_and_texts


class TestAdd:
    def test_creates_list_and_returns_result(self, taskli_env, config):
        result = add("work", ["task one"], {})

        assert isinstance(result, CommandResult)
        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "added #1 task one (work)"
        ]
        assert isinstance(result.item_view, TaskliList)
        assert len(result.item_view.items) == 1

    def test_one_summary_per_item(self, taskli_env, config):
        result = add("work", ["a", "b"], {})

        assert [c.summary for c in result.changes] == [
            "added #1 a (work)",
            "added #2 b (work)",
        ]

    def test_rejects_bad_modifier_value(self, taskli_env, config):
        with pytest.raises(InvalidModifierValueError):
            add("work", ["x"], {"priority": "nonsense"})

    def test_two_items_dont_share_tag_list(self, taskli_env, config):
        result = add("work", ["a", "b"], {"tags": ["t"]})

        first, second = result.item_view.items
        assert first.tags is not second.tags
        assert first.tags == second.tags == ["t"]

    def test_auto_created_sublist_inherits_parent_color(
        self, taskli_env, config
    ):
        new_list("work", "blue")

        add("work.meetings", ["sync"], {})

        assert load_list(taskli_env, "work.meetings").color is Color.BLUE

    def test_parent_id_nests_item(self, taskli_env, config):
        add("work", ["parent"], {})

        result = add("work", ["child"], {}, parent_id="1")

        assert [c.summary for c in result.changes] == [
            "added #1.1 child (work)"
        ]
        child = result.item_view.items[0].children[0]
        assert child.text == "child"
        assert child.id == "1.1"

    def test_records_one_change_per_item(self, taskli_env, config):
        config.sublist_delimiter = "/"
        save_config(taskli_env, config)

        result = add("work.sub", ["a", "b"], {})

        assert all(isinstance(c, Change) for c in result.changes)
        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [
            ("added", "1", "a", "work/sub"),
            ("added", "2", "b", "work/sub"),
        ]

    def test_change_path_is_post_sort(self, taskli_env, config):
        config.default_sort = "priority"
        save_config(taskli_env, config)
        add("work", ["parent"], {})
        add("work", ["low"], {"priority": "low"}, parent_id="1")

        result = add("work", ["high"], {"priority": "high"}, parent_id="1")

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1.1", "high")
        ]

    def test_sorted_first_keeps_new_id(self, taskli_env, config):
        config.default_sort = "priority"
        save_config(taskli_env, config)
        add("work", ["low"], {"priority": "low"})

        result = add("work", ["high"], {"priority": "high"})

        assert [c.summary for c in result.changes] == ["added #2 high (work)"]
        assert ids_and_texts(taskli_env, "work") == [
            ("2", "high"),
            ("1", "low"),
        ]

    def test_ids_continue_across_lists(self, taskli_env, config):
        add("work", ["a", "b"], {})

        result = add("home", ["c"], {})

        assert [c.summary for c in result.changes] == ["added #3 c (home)"]

    def test_subtask_uses_no_global_id(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = add("work", ["next"], {})

        assert [c.summary for c in result.changes] == ["added #2 next (work)"]

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: batch_actions("work", remove=["2"]),
            lambda config: prune("work", False, True),
            lambda config: delete_confirmed("work"),
        ],
        ids=["removed", "pruned", "deleted"],
    )
    def test_never_reuses_id(self, taskli_env, config, command):
        add("work", ["a", "b"], {})
        batch_actions("work", done=["2"])
        command(config)

        result = add("home", ["c"], {})

        assert [c.summary for c in result.changes] == ["added #3 c (home)"]

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: batch_actions("work", remove=["2"]),
            lambda config: prune("work", False, True),
            lambda config: edit("work", ["2"], {}, parent_id="1"),
            lambda config: delete_confirmed("work"),
        ],
        ids=["removed", "pruned", "nested", "deleted"],
    )
    def test_never_reuses_id_after_lost_counter(
        self, taskli_env, config, command
    ):
        add("work", ["a", "b"], {})
        batch_actions("work", done=["2"])
        (taskli_env / ".taskli.next-id").unlink()
        command(config)

        # an item still in the trash would keep its id in use.
        trash_file_path(taskli_env).unlink(missing_ok=True)

        result = add("home", ["c"], {})

        assert [c.summary for c in result.changes] == ["added #3 c (home)"]

    def test_parent_id_finds_list(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = add(None, ["child"], {}, parent_id="2")

        assert [c.summary for c in result.changes] == [
            "added #2.1 child (home)"
        ]
        assert result.item_view.name == "home"
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["child"]

    def test_missing_parent_in_any_list_raises(self, taskli_env, config):
        add("work", ["a"], {})
        before = file_contents(taskli_env)

        with pytest.raises(ItemNotFoundError, match="no item with id 9\\.$"):
            add(None, ["child"], {}, parent_id="9")

        assert file_contents(taskli_env) == before


class TestAddPerItem:
    def test_own_value_replaces_shared(self, taskli_env, config):
        result = add(
            "work",
            [NewItem("a", {"priority": "low"}), NewItem("b", {})],
            {"priority": "high"},
        )

        first, second = result.item_view.items
        assert first.priority is Priority.LOW
        assert second.priority is Priority.HIGH

    def test_tags_merge_without_duplicates(self, taskli_env, config):
        result = add(
            "work",
            [NewItem("a", {"tags": ["y", "x"]}), NewItem("b", {})],
            {"tags": ["x", "z"]},
        )

        first, second = result.item_view.items
        assert first.tags == ["x", "z", "y"]
        assert second.tags == ["x", "z"]
        assert first.tags is not second.tags

    def test_clear_value_drops_shared_due_date(self, taskli_env, config):
        result = add(
            "work",
            [NewItem("a", {"due_date": "none"}), NewItem("b", {})],
            {"due_date": "01-01-2030"},
        )

        first, second = result.item_view.items
        assert first.due_date is None
        assert second.due_date is not None

    def test_default_priority_fills_in(self, taskli_env, config):
        result = add("work", [NewItem("a", {"tags": ["t"]})], {})

        [item] = result.item_view.items
        assert item.priority is config.default_priority

    def test_own_parent_nests_item(self, taskli_env, config):
        add("work", ["p", "q"], {})

        result = add("work", [NewItem("a", {}), NewItem("b", {}, "2")], {})

        assert [c.summary for c in result.changes] == [
            "added #3 a (work)",
            "added #2.1 b (work)",
        ]

    def test_own_parent_replaces_shared_parent(self, taskli_env, config):
        add("work", ["p", "q"], {})

        result = add(
            "work",
            [NewItem("a", {}, "2"), NewItem("b", {})],
            {},
            parent_id="1",
        )

        assert [c.summary for c in result.changes] == [
            "added #2.1 a (work)",
            "added #1.1 b (work)",
        ]

    def test_mixed_parents_across_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = add(
            None,
            [NewItem("x", {}, "1"), NewItem("y", {}, "2"), NewItem("z", {})],
            {},
        )

        assert [c.summary for c in result.changes] == [
            "added #1.1 x (work)",
            "added #2.1 y (home)",
            "added #3 z (inbox)",
        ]
        assert result.item_view is None
        assert [task_list.name for task_list in result.tree_view] == [
            "work",
            "home",
            "inbox",
        ]

    def test_parentless_item_goes_to_default_list(self, taskli_env, config):
        config.sublist_delimiter = "/"
        config.default_list = "work/inbox"
        save_config(taskli_env, config)

        result = add(None, ["a"], {})

        assert [c.summary for c in result.changes] == [
            "added #1 a (work/inbox)"
        ]
        stored = load_list(taskli_env, "work.inbox")
        assert [item.text for item in stored.items] == ["a"]

    def test_ids_shift_under_priority_sort(self, taskli_env, config):
        config.default_sort = "priority"
        save_config(taskli_env, config)
        add("work", ["p", "q"], {})

        result = add(
            "work",
            [
                NewItem("a", {"priority": "low"}, "1"),
                NewItem("b", {"priority": "high"}, "1"),
                NewItem("c", {"priority": "low"}, "2"),
                NewItem("d", {"priority": "high"}, "2"),
            ],
            {},
        )

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1.2", "a"),
            ("1.1", "b"),
            ("2.2", "c"),
            ("2.1", "d"),
        ]

    def test_parent_renumbered_by_same_call(self, taskli_env, config):
        config.default_sort = "priority"
        save_config(taskli_env, config)
        add("work", ["p"], {})
        add("work", ["old"], {"priority": "low"}, parent_id="1")

        result = add(
            "work",
            [
                NewItem("new", {"priority": "high"}, "1"),
                NewItem("deep", {}, "1.1"),
            ],
            {},
        )

        assert [(c.item_id, c.text) for c in result.changes] == [
            ("1.1", "new"),
            ("1.2.1", "deep"),
        ]

    def test_missing_parent_leaves_files_unchanged(self, taskli_env, config):
        add("work", ["a"], {})
        before = file_contents(taskli_env)

        with pytest.raises(ItemNotFoundError, match="no item with id 99"):
            add("work", [NewItem("x", {}), NewItem("y", {}, "99")], {})

        assert file_contents(taskli_env) == before

    def test_empty_parent_is_an_error(self, taskli_env, config):
        add("work", ["a"], {})

        with pytest.raises(
            ItemNotFoundError, match="no item with id  in list"
        ):
            add("work", [NewItem("x", {}, "")], {}, parent_id="1")

    def test_bad_own_value_leaves_files_unchanged(self, taskli_env, config):
        add("work", ["a"], {})
        before = file_contents(taskli_env)

        with pytest.raises(InvalidModifierValueError):
            add(
                None,
                [NewItem("x", {}), NewItem("y", {"priority": "nonsense"})],
                {},
            )

        assert file_contents(taskli_env) == before
