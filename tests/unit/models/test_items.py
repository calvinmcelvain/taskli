from datetime import date, datetime

import pytest
from pydantic import ValidationError

from taskli.models.attributes import Status
from taskli.models.items import TaskliItem, short_title
from taskli.models.lists import TaskliList
from utils import (
    add_item,
)


class TestShortTitle:
    def test_at_limit_unchanged(self):
        assert short_title("a" * 45) == "a" * 45

    def test_over_limit_cut(self):
        assert short_title("a" * 46) == "a" * 45 + "..."

    def test_strips_space_before_dots(self):
        assert short_title("a" * 44 + " bb") == "a" * 44 + "..."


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

    def test_recurrence_survives_json_round_trip(self):
        item = TaskliItem(
            id="1",
            text="x",
            created_at=datetime(2020, 1, 1),
            recurrence="3 days",
        )

        restored = TaskliItem.model_validate(item.model_dump(mode="json"))

        assert restored.recurrence == "3 days"

    def test_old_shape_without_recurrence_validates_to_none(self):
        restored = TaskliItem.model_validate(
            {"id": "1", "text": "x", "created_at": "2020-01-01T00:00:00"}
        )

        assert restored.recurrence is None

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

    def test_mark_done_sets_completed_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        item.mark_done()

        assert item.done is True
        assert item.completed_at is not None

    def test_mark_undone_clears_completed_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.mark_done()

        item.mark_undone()

        assert item.done is False
        assert item.completed_at is None

    def test_mark_done_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        item.mark_done()

        assert item.modified_at != datetime(2020, 1, 1)

    def test_mark_undone_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.mark_done()
        item.modified_at = datetime(2020, 1, 1)

        item.mark_undone()

        assert item.modified_at != datetime(2020, 1, 1)

    def test_mark_in_progress_sets_status(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")

        item.mark_in_progress()

        assert item.status == Status.IN_PROGRESS
        assert item.done is False

    def test_mark_in_progress_from_done_clears_completed_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.mark_done()

        item.mark_in_progress()

        assert item.status == Status.IN_PROGRESS
        assert item.completed_at is None

    def test_mark_in_progress_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        item.mark_in_progress()

        assert item.modified_at != datetime(2020, 1, 1)

    def test_mark_undone_resets_in_progress_to_todo(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.mark_in_progress()

        item.mark_undone()

        assert item.status == Status.TODO
        assert item.completed_at is None

    def test_edit_updates_given_fields_only(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", tags=["a"])

        item.edit({"text": "new text"})

        assert item.text == "new text"
        assert item.tags == ["a"]

    def test_edit_updates_modified_at_when_changed(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        item.edit({"text": "new text"})

        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_sets_due_date_and_bumps_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        item.edit({"due_date": datetime(2021, 3, 4)})

        assert item.due_date == datetime(2021, 3, 4)
        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_sets_description_and_bumps_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        item.edit({"description": "a note"})

        assert item.description == "a note"
        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_clears_description_and_bumps_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", description="a note")
        item.modified_at = datetime(2020, 1, 1)

        item.edit({"description": None})

        assert item.description is None
        assert item.modified_at != datetime(2020, 1, 1)

    def test_edit_leaves_modified_at_when_nothing_changes(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task")
        item.modified_at = datetime(2020, 1, 1)

        item.edit({})

        assert item.modified_at == datetime(2020, 1, 1)

    def test_add_tags_appends_new_only(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", tags=["a"])

        item.add_tags(["a", "b"])

        assert item.tags == ["a", "b"]

    def test_add_tags_updates_modified_at(self):
        todo_list = TaskliList(name="work")
        item = add_item(todo_list, "task", tags=["a"])
        item.modified_at = datetime(2020, 1, 1)

        item.add_tags(["b"])

        assert item.modified_at != datetime(2020, 1, 1)
