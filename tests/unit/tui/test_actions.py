import pytest

from taskli.commands.history import undo
from taskli.commands.status import batch_actions
from taskli.exceptions import InvalidPlacementError, StaleItemError
from taskli.models.config import Config
from taskli.models.lists import TaskliList
from taskli.storage.config import save_config
from taskli.storage.lists import load_list, save_list
from taskli.tui import actions
from utils import (
    add_item,
    add_subtask,
    ids_and_texts,
    item_texts,
    save_items,
    trashed_texts,
)


class TestParentOf:
    def test_a_top_level_id_has_no_parent(self):
        assert actions.parent_of("142") == ""

    def test_a_subtask_id_drops_its_last_position(self):
        assert actions.parent_of("142.3") == "142"
        assert actions.parent_of("142.3.1") == "142.3"


class TestIndentParent:
    def test_goes_under_the_sibling_above(self):
        assert actions.indent_parent("4", ["1", "4", "7"]) == "1"
        assert actions.indent_parent("1.2", ["1.1", "1.2"]) == "1.1"

    def test_the_first_sibling_has_nothing_above(self):
        assert actions.indent_parent("1", ["1", "4"]) is None

    def test_an_id_that_is_not_listed_has_nothing_above(self):
        assert actions.indent_parent("9", ["1", "4"]) is None


class TestOutdentParent:
    def test_a_top_level_item_cannot_be_lifted(self):
        assert actions.outdent_parent("5") is None

    def test_a_child_of_a_root_goes_to_the_top_level(self):
        assert actions.outdent_parent("5.2") == ""

    def test_a_deeper_item_goes_under_its_grandparent(self):
        assert actions.outdent_parent("5.2.1") == "5"


class TestNeighbourId:
    def test_steps_to_the_sibling_either_way(self):
        siblings = ["1", "4", "7"]

        assert actions.neighbour_id("4", siblings, -1) == "1"
        assert actions.neighbour_id("4", siblings, 1) == "7"

    def test_has_none_past_either_end(self):
        siblings = ["1", "4"]

        assert actions.neighbour_id("1", siblings, -1) is None
        assert actions.neighbour_id("4", siblings, 1) is None

    def test_has_none_for_an_id_that_is_not_listed(self):
        assert actions.neighbour_id("9", ["1"], 1) is None


class TestSharedList:
    def test_names_the_one_list(self):
        assert actions.shared_list([("work", "1"), ("work", "2")]) == "work"

    def test_has_none_for_several_lists(self):
        assert actions.shared_list([("work", "1"), ("home", "2")]) is None

    def test_has_none_for_no_keys(self):
        assert actions.shared_list([]) is None


class TestMarkStatus:
    @pytest.mark.parametrize(
        ("kind", "expected"),
        [("done", "done"), ("in_progress", "in_progress"), ("undone", "todo")],
    )
    def test_marks_the_items(self, taskli_env, kind, expected):
        save_items(taskli_env, "work", "1", "2")

        actions.mark_status(
            kind, [("work", "1", "task 1"), ("work", "2", "task 2")]
        )

        statuses = [
            i.status.label for i in load_list(taskli_env, "work").items
        ]
        assert statuses == [expected, expected]

    def test_removes_to_the_trash(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")

        actions.mark_status("remove", [("work", "1", "task 1")])

        assert item_texts(taskli_env, "work") == ["task 2"]
        assert trashed_texts() == ["task 1"]

    def test_items_in_two_lists_are_one_undo_entry(self, taskli_env):
        save_items(taskli_env, "work", "1")
        save_items(taskli_env, "home", "2")

        actions.mark_status(
            "done", [("work", "1", "task 1"), ("home", "2", "task 2")]
        )

        assert load_list(taskli_env, "work").items[0].done
        assert load_list(taskli_env, "home").items[0].done

        undo()

        assert not load_list(taskli_env, "work").items[0].done
        assert not load_list(taskli_env, "home").items[0].done


class TestAddItem:
    def test_adds_to_the_list(self, taskli_env):
        save_items(taskli_env, "work", "1")

        result = actions.add_item("work", "new", {}, None, None)

        assert result.changes[0].item_id == "2"
        assert item_texts(taskli_env, "work") == ["task 1", "new"]

    def test_adds_under_a_parent(self, taskli_env):
        save_items(taskli_env, "work", "1")

        result = actions.add_item("work", "child", {}, "1", None)

        assert result.changes[0].item_id == "1.1"
        assert load_list(taskli_env, "work").items[0].children[0].text == (
            "child"
        )

    def test_adds_right_after_an_anchor(self, taskli_env):
        save_config(taskli_env, Config(default_sort="manual"))
        save_items(taskli_env, "work", "1", "2")

        actions.add_item("work", "between", {}, None, "1")

        assert item_texts(taskli_env, "work") == [
            "task 1",
            "between",
            "task 2",
        ]

    def test_an_anchor_needs_manual_sort(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(InvalidPlacementError):
            actions.add_item("work", "x", {}, None, "1")

    def test_a_changed_parent_adds_nothing(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(StaleItemError):
            actions.add_item(
                "work", "x", {}, "1", None, [("work", "1", "other")]
            )

        assert load_list(taskli_env, "work").items[0].children == []


class TestEditItem:
    def test_applies_the_modifiers(self, taskli_env):
        save_items(taskli_env, "work", "1")

        actions.edit_item(("work", "1", "task 1"), {"text": "renamed"})

        assert item_texts(taskli_env, "work") == ["renamed"]

    def test_an_empty_parent_moves_a_subtask_to_the_top(self, taskli_env):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "child")
        save_list(taskli_env, work)

        actions.edit_item(("work", "1.1", "child"), {}, "")

        assert ids_and_texts(taskli_env, "work") == [
            ("1", "parent"),
            ("2", "child"),
        ]

    def test_a_changed_text_edits_nothing(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(StaleItemError):
            actions.edit_item(("work", "1", "old"), {"text": "renamed"})

        assert item_texts(taskli_env, "work") == ["task 1"]


class TestReparent:
    def test_nests_an_item_under_another(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")

        actions.reparent(("work", "2", "task 2"), "1")

        items = load_list(taskli_env, "work").items
        assert [i.id for i in items] == ["1"]
        assert items[0].children[0].text == "task 2"

    def test_a_gone_item_moves_nothing(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(StaleItemError):
            actions.reparent(("work", "2", "task 2"), "1")

        assert [i.id for i in load_list(taskli_env, "work").items] == ["1"]


class TestReorder:
    def test_puts_an_item_after_a_sibling(self, taskli_env):
        save_config(taskli_env, Config(default_sort="manual"))
        save_items(taskli_env, "work", "1", "2", "3")

        actions.reorder(("work", "1", "task 1"), "2", True)

        assert item_texts(taskli_env, "work") == [
            "task 2",
            "task 1",
            "task 3",
        ]

    def test_needs_manual_sort(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")

        with pytest.raises(InvalidPlacementError):
            actions.reorder(("work", "1", "task 1"), "2", True)

    def test_a_changed_text_reorders_nothing(self, taskli_env):
        save_config(taskli_env, Config(default_sort="manual"))
        save_items(taskli_env, "work", "1", "2")

        with pytest.raises(StaleItemError):
            actions.reorder(("work", "1", "old"), "2", True)

        assert item_texts(taskli_env, "work") == ["task 1", "task 2"]


class TestMoveItems:
    def test_moves_items_to_the_target_list(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")

        actions.move_items("work", "home", [("work", "1", "task 1")])

        assert item_texts(taskli_env, "work") == ["task 2"]
        assert item_texts(taskli_env, "home") == ["task 1"]

    def test_a_changed_text_moves_nothing(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")

        with pytest.raises(StaleItemError):
            actions.move_items(
                "work",
                "home",
                [("work", "1", "task 1"), ("work", "2", "old")],
            )

        assert item_texts(taskli_env, "work") == ["task 1", "task 2"]


class TestCheckCurrent:
    def test_passes_when_every_item_matches(self, taskli_env):
        save_items(taskli_env, "work", "1")
        save_items(taskli_env, "home", "2")

        actions.check_current(
            [("work", "1", "task 1"), ("home", "2", "task 2")]
        )

    def test_passes_for_no_targets(self, taskli_env):
        actions.check_current([])

    def test_raises_when_the_text_differs(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(StaleItemError):
            actions.check_current([("work", "1", "old")])

    def test_raises_when_the_item_is_gone(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(StaleItemError):
            actions.check_current([("work", "2", "task 2")])

    def test_raises_when_the_list_is_gone(self, taskli_env):
        save_items(taskli_env, "work", "1")

        with pytest.raises(StaleItemError):
            actions.check_current([("home", "1", "task 1")])

    def test_one_stale_target_fails_the_lot(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")

        with pytest.raises(StaleItemError):
            actions.check_current(
                [("work", "1", "task 1"), ("work", "2", "old")]
            )


class TestCheckTrash:
    def seed(self, taskli_env) -> None:
        save_items(taskli_env, "work", "1", "2")
        batch_actions("work", remove=["1"])
        batch_actions("work", remove=["2"])

    def test_passes_when_every_entry_matches(self, taskli_env):
        self.seed(taskli_env)

        actions.check_trash([(1, "task 2"), (2, "task 1")])

    def test_raises_when_the_text_differs(self, taskli_env):
        self.seed(taskli_env)

        with pytest.raises(StaleItemError):
            actions.check_trash([(1, "task 1")])

    def test_raises_when_the_number_is_gone(self, taskli_env):
        self.seed(taskli_env)

        with pytest.raises(StaleItemError):
            actions.check_trash([(3, "task 1")])


class TestRestore:
    def test_a_renumbered_entry_restores_nothing(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        batch_actions("work", remove=["1"])

        with pytest.raises(StaleItemError):
            actions.restore([(1, "task 2")])

        assert trashed_texts() == ["task 1"]

    def test_puts_the_entry_back(self, taskli_env):
        save_items(taskli_env, "work", "1", "2")
        batch_actions("work", remove=["1"])

        actions.restore([(1, "task 1")])

        assert sorted(item_texts(taskli_env, "work")) == ["task 1", "task 2"]
        assert trashed_texts() == []


class TestUndo:
    def test_reverts_the_last_change(self, taskli_env):
        save_items(taskli_env, "work", "1")
        actions.mark_status("done", [("work", "1", "task 1")])

        result = actions.undo()

        assert result.messages
        assert not load_list(taskli_env, "work").items[0].done
