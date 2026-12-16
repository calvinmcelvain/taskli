from datetime import date, datetime

import pytest

from taskli.exceptions import (
    AmbiguousItemError,
    InvalidModifierValueError,
    InvalidPlacementError,
    InvalidReparentError,
    ItemNotFoundError,
)
from taskli.models.attributes import Color, Priority, Status
from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from taskli.models.query import Filter
from taskli.models.tree import walk_items
from utils import (
    add_item,
    add_subtask,
    freeze_today,
    priority_criterion,
    resource_dict,
    sort,
    tag_criterion,
)


class TestTaskliList:
    def test_add_item_uses_given_id(self):
        todo_list = TaskliList(name="work")

        item = todo_list.add_item("task", item_id="142")

        assert item.id == "142"
        assert todo_list.get_item("142") is item

    def test_add_item_without_id_raises(self):
        todo_list = TaskliList(name="work")

        with pytest.raises(ValueError, match="needs an item_id"):
            todo_list.add_item("no id")

        assert todo_list.items == []

    def test_add_item_defaults(self):
        todo_list = TaskliList(name="work")

        item = todo_list.add_item("task", item_id="1")

        assert isinstance(item, TaskliItem)
        assert item.priority == Priority.MEDIUM
        assert item.tags == []
        assert item.done is False

    def test_add_item_defaults_modified_at_to_created_at(self):
        todo_list = TaskliList(name="work")

        item = todo_list.add_item("task", item_id="1")

        assert item.modified_at == item.created_at

    def test_get_item_missing_id_raises(self):
        todo_list = TaskliList(name="work")

        with pytest.raises(ItemNotFoundError):
            todo_list.get_item("1")

    def test_get_item_shared_id_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", item_id="1")
        add_item(todo_list, "b", item_id="1")
        other = add_item(todo_list, "c", item_id="2")

        with pytest.raises(
            AmbiguousItemError,
            match="^id 1 is used more than once in list 'work'; give each",
        ):
            todo_list.get_item("1")

        assert todo_list.get_item("2") is other

    def test_remove_item(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        todo_list.remove_item(item)

        assert todo_list.items == []

    def test_prune_keeps_open_items(self):
        todo_list = TaskliList(name="work")
        done_item = add_item(todo_list, "done task")
        not_done_item = add_item(todo_list, "open task")
        done_item.mark_done()

        removed = todo_list.prune()

        assert removed == [done_item]
        assert todo_list.items == [not_done_item]
        assert not_done_item.id == "2"

    def test_prune_noop_when_none_done(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        removed = todo_list.prune()

        assert removed == []
        assert todo_list.items == [item]

    def test_filtered_items_by_tag_case_insensitive(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", tags=["Urgent"])
        add_item(todo_list, "b", tags=["later"])

        result = todo_list.filtered_items(Filter((tag_criterion("urgent"),)))

        assert len(result) == 1
        assert result[0].text == "a"

    def test_filtered_items_no_filter_returns_all(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")

        result = todo_list.filtered_items(Filter())

        assert len(result) == 2

    def test_filtered_items_by_priority(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", priority=Priority.HIGH)
        add_item(todo_list, "b", priority=Priority.LOW)

        result = todo_list.filtered_items(
            Filter((priority_criterion(Priority.HIGH),))
        )

        assert len(result) == 1
        assert result[0].text == "a"

    def test_filtered_items_combines_tag_and_priority(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", tags=["urgent"], priority=Priority.HIGH)
        add_item(todo_list, "b", tags=["urgent"], priority=Priority.LOW)
        add_item(todo_list, "c", tags=["later"], priority=Priority.HIGH)
        item_filter = Filter(
            (tag_criterion("urgent"), priority_criterion(Priority.HIGH))
        )

        result = todo_list.filtered_items(item_filter)

        assert len(result) == 1
        assert result[0].text == "a"

    def test_copy_item_adds_to_target_with_new_id(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", priority=Priority.HIGH, tags=["a"])

        copied = target.copy_item(item, "7")

        assert copied.id == "7"
        assert item.id == "1"
        assert copied.text == "task"
        assert copied.priority == Priority.HIGH
        assert copied.tags == ["a"]
        assert copied in target.items
        assert item in source.items

    def test_copy_item_copies_all_settable_attributes(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(
            source,
            "task",
            priority=Priority.HIGH,
            tags=["a"],
            due_date=datetime(2020, 6, 1),
            start_date=datetime(2020, 5, 1),
            description="a note",
        )

        copied = target.copy_item(item, "7")

        assert copied.priority == Priority.HIGH
        assert copied.tags == ["a"]
        assert copied.tags is not item.tags
        assert copied.due_date == datetime(2020, 6, 1)
        assert copied.start_date == datetime(2020, 5, 1)
        assert copied.description == "a note"

    def test_copy_item_resets_done_state(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task")
        item.mark_done()

        copied = target.copy_item(item, "7")

        assert copied.done is False
        assert copied.completed_at is None

    def test_copy_item_preserves_created_at_and_bumps_modified_at(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task")
        item.created_at = datetime(2020, 1, 1)
        item.modified_at = datetime(2020, 1, 1)

        copied = target.copy_item(item, "7")

        assert copied.created_at == datetime(2020, 1, 1)
        assert copied.modified_at != datetime(2020, 1, 1)

    def test_copy_item_interleaves_target_by_created_at(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        old_item = add_item(source, "old task")
        old_item.created_at = datetime(2020, 1, 1)
        add_item(target, "existing task")

        target.copy_item(old_item, "7")
        target.resort(sort("created_at"))

        assert [item.text for item in target.items] == [
            "old task",
            "existing task",
        ]
        assert [item.id for item in target.items] == ["7", "1"]

    def test_move_item_removes_from_source(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", priority=Priority.LOW, tags=["a"])

        source.move_item(item, target)

        assert source.items == []
        assert target.items == [item]
        assert item.priority == Priority.LOW
        assert item.tags == ["a"]

    def test_move_item_keeps_other_ids(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        first = add_item(source, "first")
        second = add_item(source, "second")
        existing = add_item(target, "existing", item_id="7")

        source.move_item(first, target)

        assert second.id == "2"
        assert existing.id == "7"

    def test_move_item_keeps_id_and_status(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", item_id="142")
        child = add_subtask(source, "142", "child")
        source.get_item("142").mark_done()
        source.get_item("142.1").mark_in_progress()
        completed_at = item.completed_at

        source.move_item(item, target)

        assert item.id == "142"
        assert item.status == Status.DONE
        assert item.completed_at == completed_at
        assert child.id == "142.1"
        assert child.status == Status.IN_PROGRESS

    def test_move_item_within_one_list(self):
        todo_list = TaskliList(name="work")
        first = add_item(todo_list, "first")
        add_item(todo_list, "second")
        first.mark_done()

        todo_list.move_item(first, todo_list)

        assert first.status == Status.DONE
        assert first.completed_at is not None
        assert [item.id for item in todo_list.items] == ["2", "1"]

    def test_move_item_preserves_created_at_and_bumps_modified_at(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task")
        item.created_at = datetime(2020, 1, 1)
        item.modified_at = datetime(2020, 1, 1)

        source.move_item(item, target)

        assert item.created_at == datetime(2020, 1, 1)
        assert item.modified_at != datetime(2020, 1, 1)

    def test_remove_item_keeps_other_ids(self):
        todo_list = TaskliList(name="work")
        first = add_item(todo_list, "first")
        second = add_item(todo_list, "second")

        todo_list.remove_item(first)

        assert todo_list.items == [second]
        assert second.id == "2"

    def test_color_defaults(self):
        todo_list = TaskliList(name="work")

        assert todo_list.color == Color.WHITE

    def test_set_color_updates_field(self):
        todo_list = TaskliList(name="work")

        todo_list.set_color(Color.CORAL)

        assert todo_list.color is Color.CORAL

    def test_color_survives_json_round_trip(self):
        todo_list = TaskliList(name="work", color=Color.CORAL)

        restored = TaskliList.model_validate_json(todo_list.model_dump_json())

        assert restored.color is Color.CORAL

    def test_missing_color_key_defaults(self):
        restored = TaskliList.model_validate_json(
            '{"name": "work", "items": []}'
        )

        assert restored.color == Color.WHITE

    def test_display_name_defaults_to_stored_name(self):
        todo_list = TaskliList(name="work")

        assert todo_list.display_name() == "work"

    def test_display_name_substitutes_delimiter_for_dots(self):
        todo_list = TaskliList(name="work.meetings")

        assert todo_list.display_name("/") == "work/meetings"

    def test_sort_by_tags_orders_by_joined_sorted_tags(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "first", tags=["z", "a"])
        add_item(todo_list, "second", tags=["m"])
        add_item(todo_list, "third")

        todo_list.sort_by(sort("tags"))

        assert [item.text for item in todo_list.items] == [
            "first",
            "second",
            "third",
        ]

    def test_sort_by_priority_orders_high_to_low(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "c", priority=Priority.HIGH)
        add_item(todo_list, "a", priority=Priority.LOW)
        add_item(todo_list, "b", priority=Priority.MEDIUM)

        todo_list.sort_by(sort("priority"))

        assert [item.text for item in todo_list.items] == ["c", "b", "a"]

    def test_sort_by_index_keeps_root_order(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", item_id="30")
        add_item(todo_list, "b", item_id="4")
        add_item(todo_list, "c", item_id="12")

        todo_list.sort_by_index()

        assert [item.id for item in todo_list.items] == ["30", "4", "12"]

    def test_resort_moves_roots_and_keeps_ids(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "low", priority=Priority.LOW)
        add_item(todo_list, "high", priority=Priority.HIGH)

        todo_list.resort(sort("priority"))

        assert [item.text for item in todo_list.items] == ["high", "low"]
        assert [item.id for item in todo_list.items] == ["2", "1"]

    def test_resort_none_keeps_order_and_reindexes_subtasks(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "low", priority=Priority.LOW)
        add_item(todo_list, "high", priority=Priority.HIGH)
        first = add_subtask(todo_list, "2", "a")
        second = add_subtask(todo_list, "2", "b")
        todo_list.get_item("2").children.reverse()

        todo_list.resort(None)

        assert [item.text for item in todo_list.items] == ["low", "high"]
        assert (second.id, first.id) == ("2.1", "2.2")

    def test_view_only_excluded_from_dump(self):
        todo_list = TaskliList(name="work", view_only=True)

        assert "view_only" not in todo_list.model_dump()


class TestTaskliListTree:
    def test_get_item_by_dotted_id(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = todo_list.add_item("child", parent=todo_list.get_item("1"))
        grandchild = todo_list.add_item(
            "grandchild", parent=todo_list.get_item("1.1")
        )

        assert todo_list.get_item("1.1") is child
        assert todo_list.get_item("1.1.1") is grandchild

    def test_get_item_missing_nested_id_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")

        with pytest.raises(ItemNotFoundError):
            todo_list.get_item("1.5")

    def test_add_item_under_parent_assigns_dotted_id(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        first = todo_list.add_item("first", parent=todo_list.get_item("1"))
        second = todo_list.add_item("second", parent=todo_list.get_item("1"))

        assert first.id == "1.1"
        assert second.id == "1.2"

    def test_add_item_under_parent_survives_resort(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "first")
        add_subtask(todo_list, "1", "second")

        todo_list.resort(sort("created_at"))

        assert todo_list.get_item("1.2").text == "second"

    def test_reindex_renumbers_subtasks_and_keeps_refs(self):
        todo_list = TaskliList(name="work")
        root = add_item(todo_list, "root", item_id="142")
        first = add_subtask(todo_list, "142", "first")
        second = add_subtask(todo_list, "142", "second")
        nested = add_subtask(todo_list, "142.2", "nested")
        root.children.reverse()

        todo_list.reindex()

        assert root.id == "142"
        assert second.id == "142.1"
        assert nested.id == "142.1.1"
        assert first.id == "142.2"

    def test_reindex_leaves_roots_alone(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", item_id="30")
        add_item(todo_list, "b", item_id="4")
        child = add_subtask(todo_list, "4", "child")

        todo_list.reindex()

        assert [item.id for item in todo_list.items] == ["30", "4"]
        assert child.id == "4.1"

    def test_sort_by_orders_children(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "low", priority=Priority.LOW)
        add_subtask(todo_list, "1", "high", priority=Priority.HIGH)

        todo_list.sort_by(sort("priority"))

        children = todo_list.items[0].children
        assert [child.text for child in children] == ["high", "low"]

    def test_sort_by_index_uses_id_key_order(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        for n in range(10):
            add_subtask(todo_list, "1", f"child {n}")
        todo_list.items[0].children.reverse()

        todo_list.sort_by_index()

        ids = [child.id for child in todo_list.items[0].children]
        assert ids == [f"1.{n}" for n in range(1, 11)]
        assert ids.index("1.10") > ids.index("1.2")

    def test_prune_removes_done_leaf(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "keep")
        done_leaf = add_item(todo_list, "done")
        todo_list.get_item("2").mark_done()

        removed = todo_list.prune()

        assert removed == [done_leaf]
        assert [item.text for item in todo_list.items] == ["keep"]

    def test_prune_keeps_done_parent_with_open_child(self):
        todo_list = TaskliList(name="work")
        parent = add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "open child")
        todo_list.get_item("1").mark_done()

        removed = todo_list.prune()

        assert removed == []
        assert todo_list.get_item("1") is parent
        assert len(parent.children) == 1

    def test_prune_removes_fully_done_subtree(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")
        todo_list.get_item("1.1").mark_done()
        todo_list.get_item("1").mark_done()

        removed = todo_list.prune()

        assert {item.text for item in removed} == {"parent", "child"}
        assert todo_list.items == []

    def test_done_subtrees_returns_only_the_root(self):
        todo_list = TaskliList(name="work")
        parent = add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")
        add_item(todo_list, "open")
        todo_list.get_item("1").mark_done()
        todo_list.get_item("1.1").mark_done()

        roots = todo_list.done_subtrees()

        assert len(roots) == 1
        assert roots[0] is parent

    def test_done_subtrees_skips_done_parent_with_open_child(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "open child")
        done_child = add_subtask(todo_list, "1", "done child")
        todo_list.get_item("1").mark_done()
        todo_list.get_item("1.2").mark_done()

        roots = todo_list.done_subtrees()

        assert len(roots) == 1
        assert roots[0] is done_child

    def test_done_subtrees_covers_what_prune_removes(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_subtask(todo_list, "1", "a1")
        add_subtask(todo_list, "1.1", "a1a")
        add_subtask(todo_list, "1", "a2")
        add_item(todo_list, "b")
        for path in ("1", "1.1", "1.1.1", "2"):
            todo_list.get_item(path).mark_done()

        roots = todo_list.done_subtrees()
        covered = [item.text for item in walk_items(roots)]

        assert [item.text for item in roots] == ["a1", "b"]
        assert [item.id for item in roots] == ["1.1", "2"]
        assert sorted(covered) == sorted(i.text for i in todo_list.prune())

    def test_attach_item_under_parent(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        item = add_item(source, "mover")
        child = add_subtask(source, "1", "child")
        parent = add_item(target, "parent")
        add_subtask(target, "1", "sibling")

        target.attach_item(item, parent)

        assert target.get_item("1.2") is item
        assert target.get_item("1.2.1") is child

    def test_attach_item_at_top_level(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        item = add_item(source, "mover", item_id="142")
        child = add_subtask(source, "142", "child")
        add_item(target, "first")

        target.attach_item(item, None)

        assert target.get_item("142") is item
        assert target.get_item("142.1") is child

    def test_attach_item_with_root_id(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        item = add_subtask(source, "1", "mover")
        child = add_subtask(source, "1.1", "child")

        target.attach_item(item, None, "7")

        assert target.items == [item]
        assert item.id == "7"
        assert child.id == "7.1"

    @pytest.mark.parametrize(
        "root_id", [None, "7.1"], ids=["missing", "nested"]
    )
    def test_attach_item_without_root_id_raises(self, root_id):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        item = add_subtask(source, "1", "mover")

        with pytest.raises(ValueError, match="not a top-level item id"):
            target.attach_item(item, None, root_id)

        assert item.id == "1.1"
        assert target.items == []

    def test_attach_item_keeps_status_and_timestamps(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        item = add_item(source, "mover", created_at=datetime(2020, 1, 1))
        source.get_item("1").mark_done()
        item.modified_at = datetime(2020, 1, 2)
        item.completed_at = datetime(2020, 1, 3)

        target.attach_item(item, None)

        assert item.status == Status.DONE
        assert item.created_at == datetime(2020, 1, 1)
        assert item.modified_at == datetime(2020, 1, 2)
        assert item.completed_at == datetime(2020, 1, 3)

    def test_remove_item_cascades_subtree(self):
        todo_list = TaskliList(name="work")
        first = add_item(todo_list, "first")
        add_subtask(todo_list, "1", "child")
        add_subtask(todo_list, "1.1", "grandchild")
        add_item(todo_list, "second")

        todo_list.remove_item(first)

        assert [item.id for item in walk_items(todo_list.items)] == ["2"]
        assert todo_list.items[0].text == "second"

    def test_remove_item_nested_id_reindexes_siblings(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "a")
        add_subtask(todo_list, "1", "b")
        add_item(todo_list, "other")
        add_subtask(todo_list, "2", "c")
        add_subtask(todo_list, "2", "d")

        todo_list.remove_item(todo_list.get_item("1.1"))

        assert [
            (item.id, item.text) for item in walk_items(todo_list.items)
        ] == [
            ("1", "parent"),
            ("1.1", "b"),
            ("2", "other"),
            ("2.1", "c"),
            ("2.2", "d"),
        ]

    def test_filtered_items_keeps_ancestor_of_match(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child", tags=["urgent"])
        add_item(todo_list, "other")

        result = todo_list.filtered_items(Filter((tag_criterion("urgent"),)))

        assert [item.text for item in result] == ["parent"]
        assert [item.text for item in result[0].children] == ["child"]

    def test_filtered_items_drops_non_matching_branch(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child", tags=["urgent"])
        add_subtask(todo_list, "1", "sibling", tags=["later"])

        result = todo_list.filtered_items(Filter((tag_criterion("urgent"),)))

        assert [item.text for item in result[0].children] == ["child"]

    def test_filtered_items_returns_deep_copies(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child", tags=["urgent"])

        result = todo_list.filtered_items(Filter((tag_criterion("urgent"),)))
        result[0].text = "mutated"
        result[0].children.clear()

        assert todo_list.get_item("1").text == "parent"
        assert [c.text for c in todo_list.get_item("1").children] == ["child"]

    def test_filtered_items_copies_isolate_nested_mutations(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child", tags=["urgent"])

        result = todo_list.filtered_items(Filter((tag_criterion("urgent"),)))
        result[0].children[0].text = "mutated"
        result[0].children[0].tags.append("extra")

        assert todo_list.get_item("1.1").text == "child"
        assert todo_list.get_item("1.1").tags == ["urgent"]

    def test_copy_item_carries_subtree(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        add_subtask(source, "1", "child")
        add_subtask(source, "1.1", "grandchild")

        copied = target.copy_item(source.get_item("1"), "7")
        target.resort(sort("created_at"))

        assert copied.text == "parent"
        assert [item.text for item in walk_items(target.items)] == [
            "parent",
            "child",
            "grandchild",
        ]
        assert [item.id for item in walk_items(target.items)] == [
            "7",
            "7.1",
            "7.1.1",
        ]

    def test_copy_item_makes_fresh_items(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        add_subtask(source, "1", "child")
        source.get_item("1.1").mark_done()

        target.copy_item(source.get_item("1"), "7")
        target.resort(sort("created_at"))

        assert target.get_item("7.1").status == Status.TODO
        assert source.get_item("1.1").status == Status.DONE

    def test_move_item_carries_subtree_and_clears_source(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "keep")
        add_item(source, "parent")
        add_subtask(source, "2", "child")

        source.move_item(source.get_item("2"), target)
        target.resort(sort("created_at"))

        assert [item.text for item in walk_items(source.items)] == ["keep"]
        assert [item.text for item in walk_items(target.items)] == [
            "parent",
            "child",
        ]
        assert [item.id for item in walk_items(target.items)] == ["2", "2.1"]

    def test_move_subtask_takes_root_id(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        item = add_subtask(source, "1", "mover")
        sibling = add_subtask(source, "1", "sibling")
        source.get_item("1.1").mark_done()

        source.move_item(item, target, "7")

        assert item.id == "7"
        assert item.status == Status.DONE
        assert target.items == [item]
        assert sibling.id == "1.1"

    def test_move_subtask_without_root_id_raises(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        add_subtask(source, "1", "mover")
        add_subtask(source, "1", "sibling")
        before = source.model_copy(deep=True)

        with pytest.raises(ValueError, match="not a top-level item id"):
            source.move_item(source.get_item("1.1"), target)

        assert source == before
        assert target.items == []


class TestPlannedItems:
    @pytest.fixture
    def todo_list(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        todo_list = TaskliList(name="work")
        add_item(todo_list, "visible", tags=["urgent"])
        add_subtask(
            todo_list, "1", "later child", start_date=datetime(2026, 3, 11)
        )
        add_subtask(todo_list, "1", "open child")
        add_item(
            todo_list,
            "later",
            tags=["home"],
            start_date=datetime(2026, 3, 12),
        )
        add_subtask(todo_list, "2", "nested", tags=["urgent"])
        add_subtask(
            todo_list, "2", "nested later", start_date=datetime(2026, 4, 1)
        )
        add_item(todo_list, "now", start_date=datetime(2026, 3, 10))
        add_item(todo_list, "past", start_date=datetime(2026, 3, 9))
        add_item(todo_list, "done", start_date=datetime(2026, 3, 12))
        todo_list.get_item("5").mark_done()

        return todo_list

    def test_planned_false_drops_planned_subtrees(self, todo_list):
        result = todo_list.filtered_items(Filter(), planned=False)

        assert [item.text for item in walk_items(result)] == [
            "visible",
            "open child",
            "now",
            "past",
            "done",
        ]

    def test_planned_false_ignores_matches_inside_planned(self, todo_list):
        result = todo_list.filtered_items(
            Filter((tag_criterion("urgent"),)), planned=False
        )

        assert [item.text for item in walk_items(result)] == ["visible"]

    def test_planned_true_keeps_planned_subtrees_and_ancestors(
        self, todo_list
    ):
        result = todo_list.filtered_items(Filter(), planned=True)

        assert [item.text for item in walk_items(result)] == [
            "visible",
            "later child",
            "later",
            "nested",
            "nested later",
        ]
        assert [item.id for item in walk_items(result)] == [
            "1",
            "1.1",
            "2",
            "2.1",
            "2.2",
        ]

    def test_planned_true_skips_match_on_visible_parent(self, todo_list):
        result = todo_list.filtered_items(
            Filter((tag_criterion("urgent"),)), planned=True
        )

        assert [item.text for item in walk_items(result)] == [
            "later",
            "nested",
        ]

    def test_default_ignores_start_dates(self, todo_list):
        result = todo_list.filtered_items(Filter())

        assert len(walk_items(result)) == len(walk_items(todo_list.items))

    @pytest.mark.parametrize("planned", [True, False])
    def test_copies_isolate_nested_mutations(self, todo_list, planned):
        before = todo_list.model_copy(deep=True)

        result = todo_list.filtered_items(Filter(), planned=planned)
        for item in walk_items(result):
            item.text = "mutated"
            item.tags.append("extra")
            item.children.clear()

        assert todo_list == before

    def test_started_items_drops_later_subtrees(self, todo_list):
        result = todo_list.started_items(date(2026, 3, 12))

        assert [item.text for item in walk_items(result)] == [
            "visible",
            "later child",
            "open child",
            "later",
            "nested",
            "now",
            "past",
            "done",
        ]

    def test_started_items_copies_isolate_mutations(self, todo_list):
        before = todo_list.model_copy(deep=True)

        result = todo_list.started_items(date(2026, 3, 12))
        for item in walk_items(result):
            item.tags.append("extra")
            item.children.clear()

        assert todo_list == before

    @pytest.mark.parametrize(
        ("tag", "expected"),
        [(None, 2), ("urgent", 1), ("home", 1), ("missing", 0)],
        ids=["no-filter", "nested-match", "root-match", "no-match"],
    )
    def test_planned_count(self, todo_list, tag, expected):
        item_filter = Filter((tag_criterion(tag),)) if tag else Filter()

        assert todo_list.planned_count(item_filter) == expected

    def test_old_list_file_has_no_start_dates(self):
        restored = TaskliList.model_validate(resource_dict("list_v1.json"))

        assert all(
            item.start_date is None for item in walk_items(restored.items)
        )


class TestRepeatItem:
    @pytest.fixture(autouse=True)
    def fixed_today(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

    def test_top_level_item_gets_next_occurrence(self):
        todo_list = TaskliList(name="work")
        item = add_item(
            todo_list,
            "water plants",
            recurrence="week",
            due_date=datetime(2026, 3, 13),
            priority=Priority.HIGH,
            tags=["home"],
        )
        item.mark_done()

        fresh = todo_list.repeat_item(item, "5")

        assert fresh.id == "5"
        assert fresh.text == "water plants"
        assert fresh.due_date == datetime(2026, 3, 20)
        assert fresh.status == Status.TODO
        assert fresh.completed_at is None
        assert fresh.priority == Priority.HIGH
        assert fresh.tags == ["home"]
        assert fresh.tags is not item.tags
        assert todo_list.items == [item, fresh]
        assert item.status == Status.DONE
        assert item.due_date == datetime(2026, 3, 13)

    def test_rule_moves_to_new_occurrence(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "x", recurrence="week")

        fresh = todo_list.repeat_item(item, "2")

        assert item.recurrence is None
        assert fresh.recurrence == "week"

    def test_undated_item_counts_from_today(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "x", recurrence="3 days")

        fresh = todo_list.repeat_item(item, "2")

        assert fresh.due_date == datetime(2026, 3, 13)
        assert item.due_date is None

    def test_late_item_skips_to_after_today(self):
        todo_list = TaskliList(name="work")
        item = add_item(
            todo_list, "x", recurrence="day", due_date=datetime(2026, 3, 1)
        )

        fresh = todo_list.repeat_item(item, "2")

        assert fresh.due_date == datetime(2026, 3, 11)

    def test_new_timestamps_not_reused(self):
        todo_list = TaskliList(name="work")
        item = add_item(
            todo_list,
            "x",
            recurrence="day",
            created_at=datetime(2020, 1, 1),
        )

        fresh = todo_list.repeat_item(item, "2")

        assert fresh.created_at == datetime(2026, 3, 10)
        assert fresh.modified_at == datetime(2026, 3, 10)
        assert item.created_at == datetime(2020, 1, 1)

    def test_subtask_lands_under_same_parent(self):
        todo_list = TaskliList(name="work")
        parent = add_item(todo_list, "parent")
        first = add_subtask(
            todo_list,
            "1",
            "first",
            recurrence="day",
            due_date=datetime(2026, 3, 10),
        )
        last = add_subtask(todo_list, "1", "last")

        fresh = todo_list.repeat_item(first)

        assert fresh.id == "1.3"
        assert parent.children == [first, last, fresh]
        assert todo_list.items == [parent]
        assert fresh.due_date == datetime(2026, 3, 11)
        assert fresh.recurrence == "day"
        assert first.recurrence is None

    def test_subtree_is_copied_with_dates_moved_together(self):
        todo_list = TaskliList(name="work")
        item = add_item(
            todo_list,
            "root",
            recurrence="week",
            due_date=datetime(2026, 3, 13),
            start_date=datetime(2026, 3, 9),
        )
        child = add_subtask(
            todo_list,
            "1",
            "child",
            recurrence="day",
            due_date=datetime(2026, 3, 14),
        )
        grandchild = add_subtask(
            todo_list, "1.1", "grandchild", due_date=datetime(2026, 3, 20)
        )
        item.mark_done()
        child.mark_in_progress()
        grandchild.mark_done()

        fresh = todo_list.repeat_item(item, "9")

        copies = walk_items([fresh])
        assert [node.id for node in copies] == ["9", "9.1", "9.1.1"]
        assert [node.due_date for node in copies] == [
            datetime(2026, 3, 20),
            datetime(2026, 3, 21),
            datetime(2026, 3, 27),
        ]
        assert [node.start_date for node in copies] == [
            datetime(2026, 3, 16),
            None,
            None,
        ]
        assert [node.status for node in copies] == [Status.TODO] * 3
        assert [node.completed_at for node in copies] == [None] * 3
        assert [node.recurrence for node in copies] == ["week", "day", None]
        assert [node.recurrence for node in walk_items([item])] == [
            None,
            None,
            None,
        ]
        assert child.status == Status.IN_PROGRESS
        assert grandchild.status == Status.DONE
        assert copies[1] is not child

    def test_item_not_in_list_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "x", recurrence="day")
        stray = TaskliItem(
            id="1",
            text="stray",
            created_at=datetime(2020, 1, 1),
            recurrence="day",
        )
        before = todo_list.model_copy(deep=True)

        with pytest.raises(ValueError, match="not in the list"):
            todo_list.repeat_item(stray, "2")

        assert todo_list == before

    def test_item_without_rule_raises(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "x")
        before = todo_list.model_copy(deep=True)

        with pytest.raises(ValueError, match="no recurrence"):
            todo_list.repeat_item(item, "2")

        assert todo_list == before

    def test_top_level_item_without_root_id_raises(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "x", recurrence="day")
        before = todo_list.model_copy(deep=True)

        with pytest.raises(ValueError, match="needs a root_id"):
            todo_list.repeat_item(item)

        assert todo_list == before

    def test_dotted_root_id_raises(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "x", recurrence="day")
        before = todo_list.model_copy(deep=True)

        with pytest.raises(ValueError, match="not a top-level item id"):
            todo_list.repeat_item(item, "2.1")

        assert todo_list == before

    def test_overflowing_subtask_date_leaves_list_unchanged(self):
        todo_list = TaskliList(name="work")
        item = add_item(
            todo_list, "x", recurrence="day", due_date=datetime(2026, 3, 10)
        )
        add_subtask(todo_list, "1", "far", due_date=datetime(9999, 12, 31))
        before = todo_list.model_copy(deep=True)

        with pytest.raises(InvalidModifierValueError):
            todo_list.repeat_item(item, "2")

        assert todo_list == before
        assert item.recurrence == "day"

    def test_overflowing_next_due_leaves_list_unchanged(self):
        todo_list = TaskliList(name="work")
        item = add_item(
            todo_list, "x", recurrence="day", due_date=datetime(9999, 12, 31)
        )
        before = todo_list.model_copy(deep=True)

        with pytest.raises(InvalidModifierValueError):
            todo_list.repeat_item(item, "2")

        assert todo_list == before


class TestReparentItem:
    def test_subtree_travels_three_levels(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_item(todo_list, "mover")
        add_subtask(todo_list, "2", "child")
        grandchild = add_subtask(todo_list, "2.1", "grandchild")

        todo_list.reparent_item(
            todo_list.get_item("2"), todo_list.get_item("1")
        )

        assert grandchild.id == "1.1.1.1"
        assert grandchild.text == "grandchild"

    def test_other_roots_keep_ids(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")
        add_item(todo_list, "c")

        todo_list.reparent_item(
            todo_list.get_item("2"), todo_list.get_item("1")
        )

        assert [item.id for item in todo_list.items] == ["1", "3"]

    def test_former_siblings_renumber(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_subtask(todo_list, "1", "mover")
        sibling = add_subtask(todo_list, "1", "sibling")
        add_item(todo_list, "b")

        todo_list.reparent_item(
            todo_list.get_item("1.1"), todo_list.get_item("2")
        )

        assert sibling.id == "1.1"

    def test_preserves_status_and_timestamps(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = add_subtask(todo_list, "1", "child")
        todo_list.get_item("1.1").mark_done()
        child.modified_at = datetime(2020, 1, 1)
        completed_at = child.completed_at
        add_item(todo_list, "target")

        todo_list.reparent_item(
            todo_list.get_item("1.1"), todo_list.get_item("2")
        )

        assert child.status == Status.DONE
        assert child.completed_at == completed_at
        assert child.modified_at == datetime(2020, 1, 1)

    def test_unnest_to_top_level(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = add_subtask(todo_list, "1", "child")

        todo_list.reparent_item(todo_list.get_item("1.1"), None, "7")

        assert child.id == "7"
        assert todo_list.get_item("7") is child
        assert todo_list.get_item("1").children == []

    def test_unnest_without_root_id_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")
        add_subtask(todo_list, "1", "sibling")
        before = todo_list.model_copy(deep=True)

        with pytest.raises(ValueError, match="not a top-level item id"):
            todo_list.reparent_item(todo_list.get_item("1.1"), None)

        assert todo_list == before

    def test_unnest_already_top_level_keeps_id(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")

        todo_list.reparent_item(todo_list.get_item("1"), None)

        assert [item.text for item in todo_list.items] == ["b", "a"]
        assert [item.id for item in todo_list.items] == ["2", "1"]

    def test_reparent_under_current_parent_survives(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = add_subtask(todo_list, "1", "child")

        todo_list.reparent_item(
            todo_list.get_item("1.1"), todo_list.get_item("1")
        )

        assert child.id == "1.1"
        assert todo_list.get_item("1.1") is child

    def test_reparent_under_self_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "solo")

        with pytest.raises(InvalidReparentError):
            todo_list.reparent_item(
                todo_list.get_item("1"), todo_list.get_item("1")
            )

    def test_reparent_under_own_descendant_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")

        with pytest.raises(InvalidReparentError):
            todo_list.reparent_item(
                todo_list.get_item("1"), todo_list.get_item("1.1")
            )

    def test_held_ref_survives(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_item(todo_list, "mover")

        mover = todo_list.get_item("2")

        todo_list.reparent_item(mover, todo_list.get_item("1"))

        assert todo_list.get_item("1.1") is mover


def texts(items):
    return [item.text for item in items]


class TestPlaceItem:
    def test_before_moves_item_ahead_of_anchor(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")
        c = add_item(todo_list, "c")

        todo_list.place_item(c, todo_list.get_item("1"), after=False)

        assert texts(todo_list.items) == ["c", "a", "b"]
        assert [item.id for item in todo_list.items] == ["3", "1", "2"]

    def test_after_moves_item_behind_anchor(self):
        todo_list = TaskliList(name="work")
        a = add_item(todo_list, "a")
        add_item(todo_list, "b")
        add_item(todo_list, "c")

        todo_list.place_item(a, todo_list.get_item("2"), after=True)

        assert texts(todo_list.items) == ["b", "a", "c"]

    def test_after_last_sibling_goes_to_end(self):
        todo_list = TaskliList(name="work")
        a = add_item(todo_list, "a")
        add_item(todo_list, "b")
        add_item(todo_list, "c")

        todo_list.place_item(a, todo_list.get_item("3"), after=True)

        assert texts(todo_list.items) == ["b", "c", "a"]

    def test_subtasks_renumber(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        first = add_subtask(todo_list, "1", "first")
        second = add_subtask(todo_list, "1", "second")
        third = add_subtask(todo_list, "1", "third")

        todo_list.place_item(third, first, after=False)

        assert (third.id, first.id, second.id) == ("1.1", "1.2", "1.3")

    def test_moves_subtree_with_item(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        mover = add_item(todo_list, "b")
        child = add_subtask(todo_list, "2", "child")

        todo_list.place_item(mover, todo_list.get_item("1"), after=False)

        assert child.id == "2.1"
        assert mover.children == [child]

    def test_bumps_modified_at(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        item = add_item(todo_list, "b")
        item.modified_at = datetime(2020, 1, 1)

        todo_list.place_item(item, todo_list.get_item("1"), after=False)

        assert item.modified_at == datetime(2026, 3, 10)

    def test_itself_raises(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "a")

        with pytest.raises(InvalidPlacementError, match="next to itself"):
            todo_list.place_item(item, item, after=True)

    def test_other_parent_raises_and_changes_nothing(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")
        child = add_subtask(todo_list, "2", "child")

        with pytest.raises(InvalidPlacementError, match="same parent"):
            todo_list.place_item(child, todo_list.get_item("1"), after=True)

        assert texts(todo_list.items) == ["a", "b"]
        assert child.id == "2.1"

    def test_anchor_in_another_list_raises(self):
        todo_list = TaskliList(name="work")
        other = TaskliList(name="home")
        item = add_item(todo_list, "a")
        anchor = add_item(other, "b")

        with pytest.raises(InvalidPlacementError, match="same parent"):
            todo_list.place_item(item, anchor, after=False)


class TestAddBeside:
    @pytest.mark.parametrize(
        ("anchor_id", "after", "expected"),
        [
            ("2", False, ["a", "new", "b"]),
            ("1", True, ["a", "new", "b"]),
            ("1", False, ["new", "a", "b"]),
            ("2", True, ["a", "b", "new"]),
        ],
        ids=["before-last", "after-first", "before-first", "after-last"],
    )
    def test_top_level_position(self, anchor_id, after, expected):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")

        item = todo_list.add_beside(
            "new",
            None,
            todo_list.get_item(anchor_id),
            after=after,
            item_id="3",
        )

        assert texts(todo_list.items) == expected
        assert item.id == "3"

    def test_subtask_anchor_renumbers_siblings_on_reindex(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        first = add_subtask(todo_list, "1", "first")
        second = add_subtask(todo_list, "1", "second")

        item = todo_list.add_beside(
            "new", None, first, after=True, item_id="9"
        )
        todo_list.reindex()

        assert (first.id, item.id, second.id) == ("1.1", "1.2", "1.3")

    def test_nested_subtask_anchor(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")
        grandchild = add_subtask(todo_list, "1.1", "grandchild")

        item = todo_list.add_beside("new", None, grandchild, after=False)
        todo_list.reindex()

        assert item.id == "1.1.1"
        assert grandchild.id == "1.1.2"

    def test_applies_attrs(self):
        todo_list = TaskliList(name="work")
        anchor = add_item(todo_list, "a")

        item = todo_list.add_beside(
            "new", {"priority": Priority.HIGH}, anchor, after=True, item_id="2"
        )

        assert item.priority == Priority.HIGH
        assert item.modified_at == item.created_at

    def test_top_level_without_id_raises(self):
        todo_list = TaskliList(name="work")
        anchor = add_item(todo_list, "a")

        with pytest.raises(ValueError, match="needs an item_id"):
            todo_list.add_beside("new", None, anchor, after=True)

    def test_anchor_not_in_list_raises(self):
        todo_list = TaskliList(name="work")
        stranger = add_item(TaskliList(name="home"), "a")

        with pytest.raises(ValueError, match="not in the list"):
            todo_list.add_beside(
                "new", None, stranger, after=True, item_id="2"
            )
