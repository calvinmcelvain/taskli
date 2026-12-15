import pytest

from taskli.commands.add import add
from taskli.commands.edit import edit
from taskli.commands.lists import delete_confirmed, new_list
from taskli.commands.prune import prune
from taskli.commands.result import Change, CommandResult
from taskli.commands.status import batch_actions
from taskli.exceptions import InvalidModifierValueError, ItemNotFoundError
from taskli.models.attributes import Color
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
