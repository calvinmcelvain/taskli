from datetime import datetime

import pytest

from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from taskli.models.trash import Trash, TrashEntry
from utils import add_item, add_subtask


def build_entry(
    text: str,
    *,
    list_name: str = "work",
    removed_at: datetime = datetime(2026, 1, 31),
) -> TrashEntry:
    return TrashEntry(
        item=TaskliItem(id="1", text=text, created_at=datetime(2026, 1, 1)),
        list_name=list_name,
        removed_at=removed_at,
    )


def entry_texts(entries: list[TrashEntry]) -> list[str]:
    return [entry.item.text for entry in entries]


class TestTrashEntry:
    def test_from_item_top_level(self):
        task_list = TaskliList(name="work.meetings")
        item = add_item(task_list, "solo")

        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 2))

        assert entry.item.text == "solo"
        assert entry.list_name == "work.meetings"
        assert entry.parent_path is None
        assert entry.parent_created_at is None
        assert entry.removed_at == datetime(2026, 1, 2)

    def test_from_item_records_parent(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "root")
        parent = add_subtask(task_list, "1", "parent")
        item = add_subtask(task_list, "1.1", "child")

        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 2))

        assert entry.parent_path == "1.1"
        assert entry.parent_created_at == parent.created_at

    def test_from_item_records_parent_with_shared_id(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent", created_at=datetime(2026, 1, 2))
        item = add_subtask(task_list, "1", "child")
        add_item(
            task_list, "other", item_id="1", created_at=datetime(2026, 1, 1)
        )
        task_list.items.reverse()

        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))

        assert entry.parent_path == "1"
        assert entry.parent_created_at == datetime(2026, 1, 2)

    def test_from_item_dotted_top_level_id(self):
        task_list = TaskliList(name="work")
        item = add_item(task_list, "hand-edited", item_id="7.1")

        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 2))

        assert entry.parent_created_at is None
        assert entry.find_parent(task_list) is None

    def test_from_item_survives_reindex(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "root")
        add_subtask(task_list, "1", "first")
        item = add_subtask(task_list, "1", "second")
        add_subtask(task_list, "1.2", "child")

        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 2))
        task_list.remove_item(task_list.get_item("1.1"))

        assert item.id == "1.1"
        assert entry.item.id == "1.2"
        assert entry.item.children[0].id == "1.2.1"

    def test_survives_json_round_trip(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent")
        item = add_subtask(task_list, "1", "child")
        add_subtask(task_list, "1.1", "grandchild")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 2))

        restored = TrashEntry.model_validate(entry.model_dump(mode="json"))

        assert restored.item.children[0].text == "grandchild"
        assert restored.parent_created_at == entry.parent_created_at

    def test_find_parent_after_renumber(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "root", created_at=datetime(2026, 1, 1))
        add_subtask(task_list, "1", "first")
        parent = add_subtask(task_list, "1", "parent")
        parent.created_at = datetime(2026, 1, 2)
        item = add_subtask(task_list, "1.2", "child")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))
        task_list.remove_item(task_list.get_item("1.1"))

        assert parent.id == "1.1"
        assert entry.find_parent(task_list) is parent

    def test_find_parent_without_recorded_path(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "other", created_at=datetime(2026, 1, 1))
        parent = add_item(task_list, "parent", created_at=datetime(2026, 1, 2))
        entry = build_entry("child")
        entry.parent_created_at = datetime(2026, 1, 2)

        assert entry.parent_path is None
        assert entry.find_parent(task_list) is parent

    def test_find_parent_prefers_recorded_path(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "copy", created_at=datetime(2026, 1, 1))
        parent = add_item(task_list, "parent", created_at=datetime(2026, 1, 1))
        item = add_subtask(task_list, "2", "child")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))

        assert entry.find_parent(task_list) is parent

    def test_find_parent_falls_back_to_first_match(self):
        task_list = TaskliList(name="work")
        first = add_item(task_list, "a", created_at=datetime(2026, 1, 1))
        add_item(task_list, "b", created_at=datetime(2026, 1, 1))
        entry = build_entry("child")
        entry.parent_path = "9"
        entry.parent_created_at = datetime(2026, 1, 1)

        assert entry.find_parent(task_list) is first

    def test_find_parent_gone_returns_none(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent", created_at=datetime(2026, 1, 1))
        add_item(task_list, "other", created_at=datetime(2026, 1, 2))
        item = add_subtask(task_list, "1", "child")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))
        task_list.remove_item(task_list.get_item("1"))

        assert entry.find_parent(task_list) is None

    def test_find_parent_top_level_returns_none(self):
        task_list = TaskliList(name="work")
        item = add_item(task_list, "solo")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 2))

        assert entry.find_parent(task_list) is None


class TestTrash:
    def test_add_puts_new_entries_first_in_order(self):
        trash = Trash(entries=[build_entry("old")])

        trash.add([build_entry("a"), build_entry("b")])

        assert entry_texts(trash.entries) == ["a", "b", "old"]

    def test_take_returns_trash_order(self):
        trash = Trash(entries=[build_entry(text) for text in "abcd"])

        taken, unknown = trash.take(["3", "1"])

        assert entry_texts(taken) == ["a", "c"]
        assert unknown == []
        assert entry_texts(trash.entries) == ["b", "d"]

    def test_take_reports_unknown_in_typed_order(self):
        trash = Trash(entries=[build_entry("a"), build_entry("b")])

        taken, unknown = trash.take(["9", "2", "x", "0"])

        assert entry_texts(taken) == ["b"]
        assert unknown == ["9", "x", "0"]

    def test_take_ignores_duplicates(self):
        trash = Trash(entries=[build_entry("a"), build_entry("b")])

        taken, unknown = trash.take(["1", "9", "1", "9"])

        assert entry_texts(taken) == ["a"]
        assert unknown == ["9"]
        assert entry_texts(trash.entries) == ["b"]

    @pytest.mark.parametrize(
        ("days", "expected"),
        [
            (30, ["new", "edge"]),
            (31, ["new", "edge", "old"]),
            (0, ["new", "edge", "old"]),
        ],
        ids=["drops-older", "wider-window", "zero-keeps-all"],
    )
    def test_purge(self, days, expected):
        trash = Trash(
            entries=[
                build_entry("new", removed_at=datetime(2026, 1, 31)),
                build_entry("edge", removed_at=datetime(2026, 1, 1)),
                build_entry("old", removed_at=datetime(2025, 12, 31)),
            ]
        )

        trash.purge(days, datetime(2026, 1, 31))

        assert entry_texts(trash.entries) == expected

    def test_rename_lists_matches_full_name(self):
        trash = Trash(
            entries=[
                build_entry("a", list_name="work"),
                build_entry("b", list_name="work.meetings"),
                build_entry("c", list_name="workshop"),
            ]
        )

        changed = trash.rename_lists(
            {"work": "job", "work.meetings": "job.meetings"}
        )

        assert changed is True
        assert [entry.list_name for entry in trash.entries] == [
            "job",
            "job.meetings",
            "workshop",
        ]

    def test_rename_lists_without_match_returns_false(self):
        trash = Trash(entries=[build_entry("a", list_name="home")])

        changed = trash.rename_lists({"work": "job"})

        assert changed is False
        assert trash.entries[0].list_name == "home"
