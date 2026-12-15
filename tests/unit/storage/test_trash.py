import json
from datetime import datetime

import pytest

from taskli.exceptions import CorruptedTrashFileError, OutdatedTrashFileError
from taskli.migrations import CURRENT_TRASH_VERSION
from taskli.models.attributes import Priority, Status
from taskli.models.lists import TaskliList
from taskli.models.trash import Trash, TrashEntry
from taskli.storage.trash import load_trash, save_trash, trash_file_path
from utils import add_item, add_subtask, resource_text


class TestTrash:
    def test_round_trips_nested_item(self, tmp_path):
        task_list = TaskliList(name="work")
        item = add_item(
            task_list,
            "report",
            created_at=datetime(2026, 1, 1, 9, 30),
            priority=Priority.HIGH,
            tags=["q1", "docs"],
            due_date=datetime(2026, 2, 1),
            description="a longer note",
        )
        add_subtask(task_list, "1", "draft", tags=["writing"])
        add_subtask(task_list, "1.1", "outline")
        task_list.get_item("1").mark_done()
        task_list.get_item("1.1").mark_in_progress()
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))

        save_trash(tmp_path, Trash(entries=[entry]))
        restored = load_trash(tmp_path).entries[0].item

        # equality covers every field of the subtree, timestamps included.
        assert restored == item
        assert restored.status is Status.DONE
        assert restored.completed_at is not None
        assert restored.children[0].status is Status.IN_PROGRESS
        assert restored.children[0].children[0].text == "outline"

    def test_round_trips_entry_fields(self, tmp_path):
        task_list = TaskliList(name="work.meetings")
        parent = add_item(task_list, "parent")
        item = add_subtask(task_list, "1", "child")
        removed_at = datetime(2026, 1, 3, 14, 5, 6, 789)
        entry = TrashEntry.from_item(task_list, item, removed_at)

        save_trash(tmp_path, Trash(entries=[entry]))
        restored = load_trash(tmp_path).entries[0]

        assert restored.list_name == "work.meetings"
        assert restored.parent_path == "1"
        assert restored.parent_created_at == parent.created_at
        assert restored.removed_at == removed_at

    def test_save_stamps_current_version(self, tmp_path):
        save_trash(tmp_path, Trash())

        raw = json.loads(trash_file_path(tmp_path).read_text())

        assert raw["version"] == CURRENT_TRASH_VERSION

    def test_missing_file_gives_empty_trash(self, tmp_path):
        trash = load_trash(tmp_path)

        assert trash.entries == []
        assert not trash_file_path(tmp_path).exists()

    @pytest.mark.parametrize(
        "content",
        [
            b"not valid json",
            b"[1, 2]",
            b'{"version": 2, "entries": [{"list_name": "work"}]}',
            b'{"version": 2, "entries": "\xff"}',
        ],
        ids=["invalid-json", "non-object", "invalid-entry", "invalid-utf8"],
    )
    def test_load_raises_for_corrupted_file(self, tmp_path, content):
        trash_file_path(tmp_path).write_bytes(content)

        with pytest.raises(CorruptedTrashFileError, match="trash file"):
            load_trash(tmp_path)

    def test_load_raises_for_outdated_file(self, tmp_path):
        trash_file_path(tmp_path).write_text(resource_text("trash_v1.json"))

        with pytest.raises(OutdatedTrashFileError, match="tk --migrate"):
            load_trash(tmp_path)

    def test_save_propagates_write_error(self, tmp_path):
        storage_dir = tmp_path / "f"
        storage_dir.write_text("")

        with pytest.raises(OSError):
            save_trash(storage_dir, Trash())
