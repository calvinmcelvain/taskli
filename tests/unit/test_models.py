import subprocess
import sys
from datetime import date, datetime
from typing import get_args

import pytest
from pydantic import ValidationError
from rich.color import Color as RichColor

from taskli.exceptions import (
    AmbiguousItemError,
    InvalidConfigValueError,
    InvalidReparentError,
    ItemNotFoundError,
    UnknownConfigKeyError,
)
from taskli.models.attributes import Color, Priority, Status
from taskli.models.config import AfterChange, Config, Delimters
from taskli.models.paths import path_key
from taskli.models.query import Filter
from taskli.models.tasks import TaskliItem, TaskliList, walk_items
from utils import (
    add_item,
    add_subtask,
    edit_item,
    freeze_today,
    priority_criterion,
    resource_dict,
    sort,
    tag_criterion,
)


class TestColor:
    @pytest.mark.parametrize("member", list(Color))
    def test_values_parse_as_rich_colors(self, member):
        RichColor.parse(member.value)


class TestStatus:
    @pytest.mark.parametrize(
        ("status", "marker"),
        [
            (Status.TODO, "☐"),
            (Status.IN_PROGRESS, "■"),
            (Status.DONE, "■"),
        ],
        ids=["todo", "in-progress", "done"],
    )
    def test_marker(self, status, marker):
        assert status.marker == marker

    def test_in_progress_color_is_cyan(self):
        assert Status.IN_PROGRESS.color == Color.CYAN.value

    @pytest.mark.parametrize(
        ("status", "style"),
        [
            (Status.TODO, Color.WHITE.value),
            (Status.IN_PROGRESS, Color.CYAN.value),
            (Status.DONE, "dim"),
        ],
        ids=["todo", "in-progress", "done"],
    )
    def test_marker_style(self, status, style):
        assert status.marker_style == style


class TestConfig:
    def test_get_value(self):
        config = Config()

        assert config.get_value("default_list") == "inbox"

    def test_get_value_unknown_key_raises(self):
        config = Config()

        with pytest.raises(UnknownConfigKeyError):
            config.get_value("nope")

    def test_set_value_bool(self):
        config = Config()

        config.set_value("auto_prune", "true")

        assert config.auto_prune is True

    def test_silent_prune_defaults_false(self):
        config = Config()

        assert config.silent_prune is False

    def test_set_value_silent_prune(self):
        config = Config()

        config.set_value("silent_prune", "true")

        assert config.silent_prune is True

    def test_after_change_defaults_line(self):
        config = Config()

        assert config.after_change == "line"

    @pytest.mark.parametrize(
        "mode",
        list(get_args(AfterChange.__value__)),
        ids=["quiet", "line", "list", "last-view"],
    )
    def test_set_value_after_change(self, mode):
        config = Config()

        config.set_value("after_change", mode)

        assert config.after_change == mode

    def test_set_value_rejects_bad_after_change(self):
        config = Config()

        with pytest.raises(
            InvalidConfigValueError,
            match="'loud' is not a valid value for 'after_change'.",
        ):
            config.set_value("after_change", "loud")

    def test_set_value_rejects_bad_bool(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("auto_prune", "sortof")

    def test_set_value_sort_by(self):
        config = Config()

        config.set_value("default_sort", "priority")

        assert config.default_sort == "priority"

    def test_set_value_rejects_bad_sort_by(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_sort", "size")

    def test_set_value_priority(self):
        config = Config()

        config.set_value("default_priority", "high")

        assert config.default_priority == Priority.HIGH

    def test_set_value_rejects_bad_priority(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_priority", "urgent")

    def test_set_value_color(self):
        config = Config()

        config.set_value("default_color", "teal")

        assert config.default_color == Color.TEAL

    def test_set_value_rejects_bad_color(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_color", "notacolor")

    @pytest.mark.parametrize(
        "delimiter",
        list(get_args(Delimters.__value__)),
        ids=["dot", "slash", "dash", "pipe"],
    )
    def test_sets_allowed_delimiters(self, delimiter):
        config = Config()
        config.set_value("sublist_delimiter", delimiter)

        assert config.sublist_delimiter == delimiter

    def test_rejects_disallowed_delimiter(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("sublist_delimiter", ":")

    def test_set_value_rejects_empty_string(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_list", "")

    def test_set_value_unknown_key_raises(self):
        config = Config()

        with pytest.raises(UnknownConfigKeyError):
            config.set_value("nope", "x")

    def test_show_reminders_defaults_true(self):
        config = Config()

        assert config.show_reminders is True

    def test_agenda_window_defaults_week(self):
        config = Config()

        assert config.agenda_window == "week"

    def test_set_value_agenda_window(self):
        config = Config()

        config.set_value("agenda_window", "today")

        assert config.agenda_window == "today"

    def test_set_value_rejects_bad_agenda_window(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("agenda_window", "someday")

    def test_set_value_rejects_too_large_agenda_window(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("agenda_window", "9999999")

        assert config.agenda_window == "week"

    def test_inherit_sublist_color_defaults_true(self):
        config = Config()

        assert config.inherit_sublist_color is True

    def test_set_value_inherit_sublist_color(self):
        config = Config()

        config.set_value("inherit_sublist_color", "false")

        assert config.inherit_sublist_color is False

    def test_set_value_rejects_bad_inherit_sublist_color(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("inherit_sublist_color", "maybe")

    def test_trash_defaults(self):
        config = Config()

        assert config.prune_to_trash is False
        assert config.trash_retention_days == 30

    def test_set_value_prune_to_trash(self):
        config = Config()

        config.set_value("prune_to_trash", "true")

        assert config.prune_to_trash is True

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("45", 45), ("0", 0), ("none", 0), ("", 0), ("36500", 36500)],
        ids=["days", "zero", "none", "blank", "cap"],
    )
    def test_set_value_trash_retention_days(self, raw, expected):
        config = Config()

        config.set_value("trash_retention_days", raw)

        assert config.trash_retention_days == expected

    @pytest.mark.parametrize(
        "raw",
        ["-1", "abc", "36501"],
        ids=["negative", "non-numeric", "over-cap"],
    )
    def test_set_value_rejects_bad_trash_retention_days(self, raw):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("trash_retention_days", raw)

    def test_undo_depth_defaults_ten(self):
        config = Config()

        assert config.undo_depth == 10

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("25", 25), ("0", 0), ("100", 100)],
        ids=["depth", "zero", "cap"],
    )
    def test_set_value_undo_depth(self, raw, expected):
        config = Config()

        config.set_value("undo_depth", raw)

        assert config.undo_depth == expected

    @pytest.mark.parametrize(
        "raw",
        ["-1", "abc", "101"],
        ids=["negative", "non-numeric", "over-cap"],
    )
    def test_set_value_rejects_bad_undo_depth(self, raw):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("undo_depth", raw)


class TestTaskliItem:
    def test_due_date_defaults_none(self):
        item = TaskliItem(id="1", text="x", created_at=datetime(2020, 1, 1))

        assert item.due_date is None

    def test_due_date_survives_json_round_trip(self):
        item = TaskliItem(
            id="1",
            text="x",
            created_at=datetime(2020, 1, 1),
            due_date=datetime(2020, 6, 1),
        )

        restored = TaskliItem.model_validate(item.model_dump(mode="json"))

        assert restored.due_date == datetime(2020, 6, 1)

    def test_old_shape_without_due_date_validates_to_none(self):
        restored = TaskliItem.model_validate(
            {"id": "1", "text": "x", "created_at": "2020-01-01T00:00:00"}
        )

        assert restored.due_date is None

    def test_start_date_survives_json_round_trip(self):
        item = TaskliItem(
            id="1",
            text="x",
            created_at=datetime(2020, 1, 1),
            start_date=datetime(2020, 6, 1),
        )

        restored = TaskliItem.model_validate(item.model_dump(mode="json"))

        assert restored.start_date == datetime(2020, 6, 1)

    @pytest.mark.parametrize(
        ("start_date", "expected"),
        [
            (datetime(2026, 3, 9), False),
            (datetime(2026, 3, 10), False),
            (datetime(2026, 3, 11), True),
            (None, False),
        ],
        ids=["day-before", "same-day", "day-after", "no-start-date"],
    )
    def test_starts_after(self, start_date, expected):
        item = TaskliItem(
            id="1",
            text="x",
            created_at=datetime(2020, 1, 1),
            start_date=start_date,
        )

        assert item.starts_after(date(2026, 3, 10)) is expected

    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            (Status.TODO, True),
            (Status.IN_PROGRESS, True),
            (Status.DONE, False),
        ],
        ids=["todo", "in-progress", "done"],
    )
    def test_starts_after_by_status(self, status, expected):
        item = TaskliItem(
            id="1",
            text="x",
            status=status,
            created_at=datetime(2020, 1, 1),
            start_date=datetime(2026, 3, 11),
        )

        assert item.starts_after(date(2026, 3, 10)) is expected

    def test_description_defaults_none(self):
        item = TaskliItem(id="1", text="x", created_at=datetime(2020, 1, 1))

        assert item.description is None

    def test_description_survives_json_round_trip(self):
        item = TaskliItem(
            id="1",
            text="x",
            created_at=datetime(2020, 1, 1),
            description="a note",
        )

        restored = TaskliItem.model_validate(item.model_dump(mode="json"))

        assert restored.description == "a note"

    def test_old_shape_without_description_validates_to_none(self):
        restored = TaskliItem.model_validate(
            {"id": "1", "text": "x", "created_at": "2020-01-01T00:00:00"}
        )

        assert restored.description is None

    def test_children_default_empty(self):
        item = TaskliItem(id="1", text="x", created_at=datetime(2020, 1, 1))

        assert item.children == []

    def test_rejects_non_path_id(self):
        with pytest.raises(ValidationError):
            TaskliItem(id="1.x", text="x", created_at=datetime(2020, 1, 1))

    def test_accepts_deep_path_id(self):
        item = TaskliItem.model_validate(
            {"id": "1.2.3", "text": "x", "created_at": "2020-01-01T00:00:00"}
        )

        assert item.id == "1.2.3"

    @pytest.mark.parametrize(
        ("item_id", "expected"),
        [("142", True), ("142.1", False), ("142.1.3", False)],
        ids=["root", "subtask", "deep-subtask"],
    )
    def test_is_root(self, item_id, expected):
        item = TaskliItem(
            id=item_id, text="x", created_at=datetime(2020, 1, 1)
        )

        assert item.is_root is expected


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
            todo_list.get_item(1)

    def test_get_item_shared_id_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a", item_id="1")
        add_item(todo_list, "b", item_id="1")
        other = add_item(todo_list, "c", item_id="2")

        with pytest.raises(
            AmbiguousItemError,
            match="^id 1 is used more than once in list 'work'; give each",
        ):
            todo_list.get_item(1)

        assert todo_list.get_item(2) is other

    def test_mark_done_sets_completed_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        todo_list.mark_done(item.id)

        assert item.done is True
        assert item.completed_at is not None

    def test_mark_undone_clears_completed_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        todo_list.mark_done(item.id)

        todo_list.mark_undone(item.id)

        assert item.done is False
        assert item.completed_at is None

    def test_mark_done_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        todo_list.mark_done(item.id)

        assert item.modified_at != datetime(2020, 1, 1)

    def test_mark_undone_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        todo_list.mark_done(item.id)
        item.modified_at = datetime(2020, 1, 1)

        todo_list.mark_undone(item.id)

        assert item.modified_at != datetime(2020, 1, 1)

    def test_mark_in_progress_sets_status(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        todo_list.mark_in_progress(item.id)

        assert item.status == Status.IN_PROGRESS
        assert item.done is False

    def test_mark_in_progress_from_done_clears_completed_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        todo_list.mark_done(item.id)

        todo_list.mark_in_progress(item.id)

        assert item.status == Status.IN_PROGRESS
        assert item.completed_at is None

    def test_mark_in_progress_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        todo_list.mark_in_progress(item.id)

        assert item.modified_at != datetime(2020, 1, 1)

    def test_mark_undone_resets_in_progress_to_todo(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        todo_list.mark_in_progress(item.id)

        todo_list.mark_undone(item.id)

        assert item.status == Status.TODO
        assert item.completed_at is None

    def test_remove_item(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        todo_list.remove_item(item.id)

        assert todo_list.items == []

    def test_prune_keeps_open_items(self):
        todo_list = TaskliList(name="work")
        done_item = add_item(todo_list, "done task")
        not_done_item = add_item(todo_list, "open task")
        todo_list.mark_done(done_item.id)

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

    def test_edit_item_updates_given_fields_only(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", tags=["a"])

        edit_item(todo_list, item.id, text="new text")

        assert item.text == "new text"
        assert item.tags == ["a"]

    def test_edit_item_updates_modified_at_when_changed(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        edit_item(todo_list, item.id, text="new text")

        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_item_sets_due_date_and_bumps_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        edit_item(todo_list, item.id, due_date=datetime(2021, 3, 4))

        assert item.due_date == datetime(2021, 3, 4)
        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_item_sets_description_and_bumps_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        edit_item(todo_list, item.id, description="a note")

        assert item.description == "a note"
        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_item_clears_description_and_bumps_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", description="a note")
        item.modified_at = datetime(2020, 1, 1)

        edit_item(todo_list, item.id, description=None)

        assert item.description is None
        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_item_leaves_modified_at_when_nothing_changes(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        edit_item(todo_list, item.id)

        assert item.modified_at == datetime(2020, 1, 1)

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

    def test_add_tags_appends_new_only(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", tags=["a"])

        todo_list.add_tags(item.id, ["a", "b"])

        assert item.tags == ["a", "b"]

    def test_add_tags_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", tags=["a"])
        item.modified_at = datetime(2020, 1, 1)

        todo_list.add_tags(item.id, ["b"])

        assert item.modified_at != datetime(2020, 1, 1)

    def test_copy_item_adds_to_target_with_new_id(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", priority=Priority.HIGH, tags=["a"])

        copied = source.copy_item(item.id, target, "7")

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

        copied = source.copy_item(item.id, target, "7")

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
        source.mark_done(item.id)

        copied = source.copy_item(item.id, target, "7")

        assert copied.done is False
        assert copied.completed_at is None

    def test_copy_item_preserves_created_at_and_bumps_modified_at(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task")
        item.created_at = datetime(2020, 1, 1)
        item.modified_at = datetime(2020, 1, 1)

        copied = source.copy_item(item.id, target, "7")

        assert copied.created_at == datetime(2020, 1, 1)
        assert copied.modified_at != datetime(2020, 1, 1)

    def test_copy_item_interleaves_target_by_created_at(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        old_item = add_item(source, "old task")
        old_item.created_at = datetime(2020, 1, 1)
        add_item(target, "existing task")

        source.copy_item(old_item.id, target, "7")
        target.resort(sort("created_at"))

        assert [item.text for item in target.items] == [
            "old task",
            "existing task",
        ]
        assert [item.id for item in target.items] == ["7", "1"]

    def test_copy_item_missing_id_raises(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")

        with pytest.raises(ItemNotFoundError):
            source.copy_item(1, target, "7")

    def test_move_item_removes_from_source(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", priority=Priority.LOW, tags=["a"])

        moved = source.move_item(item.id, target)

        assert moved is item
        assert source.items == []
        assert target.items == [item]
        assert moved.priority == Priority.LOW
        assert moved.tags == ["a"]

    def test_move_item_keeps_other_ids(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        first = add_item(source, "first")
        second = add_item(source, "second")
        existing = add_item(target, "existing", item_id="7")

        source.move_item(first.id, target)

        assert second.id == "2"
        assert existing.id == "7"

    def test_move_item_keeps_id_and_status(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", item_id="142")
        child = add_subtask(source, "142", "child")
        source.mark_done("142")
        source.mark_in_progress("142.1")
        completed_at = item.completed_at

        moved = source.move_item("142", target)

        assert moved.id == "142"
        assert moved.status == Status.DONE
        assert moved.completed_at == completed_at
        assert child.id == "142.1"
        assert child.status == Status.IN_PROGRESS

    def test_move_item_within_one_list(self):
        todo_list = TaskliList(name="work")
        first = add_item(todo_list, "first")
        add_item(todo_list, "second")
        todo_list.mark_done(first.id)

        moved = todo_list.move_item(first.id, todo_list)

        assert moved is first
        assert moved.status == Status.DONE
        assert moved.completed_at is not None
        assert [item.id for item in todo_list.items] == ["2", "1"]

    def test_move_item_preserves_created_at_and_bumps_modified_at(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task")
        item.created_at = datetime(2020, 1, 1)
        item.modified_at = datetime(2020, 1, 1)

        moved = source.move_item(item.id, target)

        assert moved.created_at == datetime(2020, 1, 1)
        assert moved.modified_at != datetime(2020, 1, 1)

    def test_move_item_missing_id_raises(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")

        with pytest.raises(ItemNotFoundError):
            source.move_item(1, target)

    def test_remove_item_ref_keeps_other_ids(self):
        todo_list = TaskliList(name="work")
        first = add_item(todo_list, "first")
        second = add_item(todo_list, "second")

        todo_list.remove_item_ref(first)

        assert todo_list.items == [second]
        assert second.id == "2"

    def test_mark_done_ref_updates_item(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        result = todo_list.mark_done_ref(item)

        assert isinstance(result, TaskliItem)
        assert result is item
        assert item.status == Status.DONE
        assert item.completed_at is not None

    def test_copy_item_ref_adds_to_target(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task", priority=Priority.HIGH, tags=["a"])

        copied = source.copy_item_ref(item, target, "7")

        assert isinstance(copied, TaskliItem)
        assert copied.id == "7"
        assert copied.text == "task"
        assert copied.priority == Priority.HIGH
        assert copied in target.items
        assert item in source.items

    def test_move_item_ref_removes_from_source(self):
        source = TaskliList(name="work")
        target = TaskliList(name="groceries")
        item = add_item(source, "task")

        moved = source.move_item_ref(item, target)

        assert moved is item
        assert source.items == []
        assert target.items == [item]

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

    def test_view_only_excluded_from_dump(self):
        todo_list = TaskliList(name="work", view_only=True)

        assert "view_only" not in todo_list.model_dump()


class TestPathKey:
    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("1", (1,)),
            ("1.2", (1, 2)),
            ("1.2.3", (1, 2, 3)),
        ],
        ids=["single", "nested", "deep"],
    )
    def test_segments(self, path, expected):
        assert path_key(path) == expected

    def test_orders_numerically(self):
        assert path_key("1.10") > path_key("1.2")

    def test_non_numeric_segment_raises(self):
        with pytest.raises(ValueError):
            path_key("1.x")


class TestWalkItems:
    def test_pre_order_dfs(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_subtask(todo_list, "1", "a1")
        add_subtask(todo_list, "1.1", "a1a")
        add_subtask(todo_list, "1", "a2")
        add_item(todo_list, "b")

        flat = walk_items(todo_list.items)

        assert [item.text for item in flat] == ["a", "a1", "a1a", "a2", "b"]


class TestTaskliListTree:
    def test_get_item_by_dotted_path(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = todo_list.add_item("child", parent_path="1")
        grandchild = todo_list.add_item("grandchild", parent_path="1.1")

        assert todo_list.get_item("1.1") is child
        assert todo_list.get_item("1.1.1") is grandchild

    def test_get_item_missing_nested_path_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")

        with pytest.raises(ItemNotFoundError):
            todo_list.get_item("1.5")

    def test_add_item_under_parent_assigns_dotted_id(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        first = todo_list.add_item("first", parent_path="1")
        second = todo_list.add_item("second", parent_path="1")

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

    def test_sort_by_index_uses_path_key_order(self):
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
        todo_list.mark_done("2")

        removed = todo_list.prune()

        assert removed == [done_leaf]
        assert [item.text for item in todo_list.items] == ["keep"]

    def test_prune_keeps_done_parent_with_open_child(self):
        todo_list = TaskliList(name="work")
        parent = add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "open child")
        todo_list.mark_done("1")

        removed = todo_list.prune()

        assert removed == []
        assert todo_list.get_item("1") is parent
        assert len(parent.children) == 1

    def test_prune_removes_fully_done_subtree(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")
        todo_list.mark_done("1.1")
        todo_list.mark_done("1")

        removed = todo_list.prune()

        assert {item.text for item in removed} == {"parent", "child"}
        assert todo_list.items == []

    def test_done_subtrees_returns_only_the_root(self):
        todo_list = TaskliList(name="work")
        parent = add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")
        add_item(todo_list, "open")
        todo_list.mark_done("1")
        todo_list.mark_done("1.1")

        roots = todo_list.done_subtrees()

        assert len(roots) == 1
        assert roots[0] is parent

    def test_done_subtrees_skips_done_parent_with_open_child(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "open child")
        done_child = add_subtask(todo_list, "1", "done child")
        todo_list.mark_done("1")
        todo_list.mark_done("1.2")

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
            todo_list.mark_done(path)

        roots = todo_list.done_subtrees()
        covered = [item.text for item in walk_items(roots)]

        assert [item.text for item in roots] == ["a1", "b"]
        assert [item.id for item in roots] == ["1.1", "2"]
        assert sorted(covered) == sorted(i.text for i in todo_list.prune())

    def test_attach_item_ref_under_parent(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        item = add_item(source, "mover")
        child = add_subtask(source, "1", "child")
        parent = add_item(target, "parent")
        add_subtask(target, "1", "sibling")

        attached = target.attach_item_ref(item, parent)

        assert attached is item
        assert target.get_item("1.2") is item
        assert target.get_item("1.2.1") is child

    def test_attach_item_ref_at_top_level(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        item = add_item(source, "mover", item_id="142")
        child = add_subtask(source, "142", "child")
        add_item(target, "first")

        target.attach_item_ref(item, None)

        assert target.get_item("142") is item
        assert target.get_item("142.1") is child

    def test_attach_item_ref_with_root_id(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        item = add_subtask(source, "1", "mover")
        child = add_subtask(source, "1.1", "child")

        target.attach_item_ref(item, None, "7")

        assert target.items == [item]
        assert item.id == "7"
        assert child.id == "7.1"

    @pytest.mark.parametrize(
        "root_id", [None, "7.1"], ids=["missing", "nested"]
    )
    def test_attach_item_ref_without_root_id_raises(self, root_id):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "parent")
        item = add_subtask(source, "1", "mover")

        with pytest.raises(ValueError, match="not a top-level item id"):
            target.attach_item_ref(item, None, root_id)

        assert item.id == "1.1"
        assert target.items == []

    def test_attach_item_ref_keeps_status_and_timestamps(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        item = add_item(source, "mover", created_at=datetime(2020, 1, 1))
        source.mark_done("1")
        item.modified_at = datetime(2020, 1, 2)
        item.completed_at = datetime(2020, 1, 3)

        target.attach_item_ref(item, None)

        assert item.status == Status.DONE
        assert item.created_at == datetime(2020, 1, 1)
        assert item.modified_at == datetime(2020, 1, 2)
        assert item.completed_at == datetime(2020, 1, 3)

    def test_remove_item_ref_cascades_subtree(self):
        todo_list = TaskliList(name="work")
        first = add_item(todo_list, "first")
        add_subtask(todo_list, "1", "child")
        add_subtask(todo_list, "1.1", "grandchild")
        add_item(todo_list, "second")

        todo_list.remove_item_ref(first)

        assert [item.id for item in walk_items(todo_list.items)] == ["2"]
        assert todo_list.items[0].text == "second"

    def test_remove_item_nested_path_reindexes_siblings(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "a")
        add_subtask(todo_list, "1", "b")
        add_item(todo_list, "other")
        add_subtask(todo_list, "2", "c")
        add_subtask(todo_list, "2", "d")

        todo_list.remove_item("1.1")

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

        copied = source.copy_item("1", target, "7")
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
        source.mark_done("1.1")

        source.copy_item("1", target, "7")
        target.resort(sort("created_at"))

        assert target.get_item("7.1").status == Status.TODO
        assert source.get_item("1.1").status == Status.DONE

    def test_move_item_carries_subtree_and_clears_source(self):
        source = TaskliList(name="work")
        target = TaskliList(name="archive")
        add_item(source, "keep")
        add_item(source, "parent")
        add_subtask(source, "2", "child")

        source.move_item("2", target)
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
        source.mark_done("1.1")

        moved = source.move_item("1.1", target, "7")

        assert moved is item
        assert moved.id == "7"
        assert moved.status == Status.DONE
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
            source.move_item("1.1", target)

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
        todo_list.mark_done("5")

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


class TestReparentItem:
    def test_subtree_travels_three_levels(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_item(todo_list, "mover")
        add_subtask(todo_list, "2", "child")
        grandchild = add_subtask(todo_list, "2.1", "grandchild")

        todo_list.reparent_item("2", "1")

        assert grandchild.id == "1.1.1.1"
        assert grandchild.text == "grandchild"

    def test_other_roots_keep_ids(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")
        add_item(todo_list, "c")

        todo_list.reparent_item("2", "1")

        assert [item.id for item in todo_list.items] == ["1", "3"]

    def test_former_siblings_renumber(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_subtask(todo_list, "1", "mover")
        sibling = add_subtask(todo_list, "1", "sibling")
        add_item(todo_list, "b")

        todo_list.reparent_item("1.1", "2")

        assert sibling.id == "1.1"

    def test_preserves_status_and_timestamps(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = add_subtask(todo_list, "1", "child")
        todo_list.mark_done("1.1")
        child.modified_at = datetime(2020, 1, 1)
        completed_at = child.completed_at
        add_item(todo_list, "target")

        todo_list.reparent_item("1.1", "2")

        assert child.status == Status.DONE
        assert child.completed_at == completed_at
        assert child.modified_at == datetime(2020, 1, 1)

    def test_unnest_to_top_level(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = add_subtask(todo_list, "1", "child")

        todo_list.reparent_item("1.1", None, "7")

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
            todo_list.reparent_item("1.1", None)

        assert todo_list == before

    def test_unnest_already_top_level_keeps_id(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_item(todo_list, "b")

        todo_list.reparent_item("1", None)

        assert [item.text for item in todo_list.items] == ["b", "a"]
        assert [item.id for item in todo_list.items] == ["2", "1"]

    def test_reparent_under_current_parent_survives(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        child = add_subtask(todo_list, "1", "child")

        todo_list.reparent_item("1.1", "1")

        assert child.id == "1.1"
        assert todo_list.get_item("1.1") is child

    def test_reparent_under_self_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "solo")

        with pytest.raises(InvalidReparentError):
            todo_list.reparent_item("1", "1")

    def test_reparent_under_own_descendant_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_subtask(todo_list, "1", "child")

        with pytest.raises(InvalidReparentError):
            todo_list.reparent_item("1", "1.1")

    def test_missing_parent_path_raises(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "solo")

        with pytest.raises(ItemNotFoundError):
            todo_list.reparent_item("1", "9")

    def test_held_ref_survives(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "parent")
        add_item(todo_list, "mover")

        moved = todo_list.reparent_item("2", "1")

        assert todo_list.get_item("1.1") is moved


class TestLazyPackage:
    def test_import_leaves_pydantic_unloaded(self):
        result = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-c",
                "import taskli.models, sys;"
                " sys.exit('pydantic' in sys.modules)",
            ],
            capture_output=True,
        )

        assert result.returncode == 0, result.stderr.decode()
