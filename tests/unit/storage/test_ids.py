import os
from datetime import datetime
from pathlib import Path

import pytest

from taskli.env import NEXT_ID_FILE_NAME
from taskli.models.lists import TaskliList
from taskli.models.trash import Trash, TrashEntry
from taskli.storage.ids import load_next_id, root_ids
from taskli.storage.lists import delete_list, list_all_lists, save_list
from taskli.storage.trash import save_trash, trash_file_path
from taskli.storage.undo import (
    apply_undo,
    load_undo,
    read_file_states,
    record_undo,
)
from utils import add_item, add_subtask, resource_text, save_items


class TestNextId:
    def test_starts_at_one(self, tmp_path):
        assert load_next_id(tmp_path) == 1
        assert not (tmp_path / NEXT_ID_FILE_NAME).exists()

    def test_saving_advances_counter(self, tmp_path):
        save_items(tmp_path, "work", "1", "2")

        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "3"
        assert load_next_id(tmp_path) == 3

    def test_saving_lower_ids_keeps_counter(self, tmp_path):
        save_items(tmp_path, "work", "49")

        save_items(tmp_path, "home", "1", "2")

        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "50"

    def test_saving_empty_list_writes_no_counter(self, tmp_path):
        save_items(tmp_path, "work")

        assert not (tmp_path / NEXT_ID_FILE_NAME).exists()

    def test_saved_before_list(self, tmp_path, monkeypatch):
        replace = os.replace
        targets = []

        def record_replace(source, target):
            targets.append(Path(target).name)
            replace(source, target)

        monkeypatch.setattr("os.replace", record_replace)

        save_items(tmp_path, "work", "1")

        assert targets == [NEXT_ID_FILE_NAME, "work.json"]

    def test_saved_before_trash(self, tmp_path, monkeypatch):
        replace = os.replace
        targets = []

        def record_replace(source, target):
            targets.append(Path(target).name)
            replace(source, target)

        task_list = TaskliList(name="work")
        item = add_item(task_list, "task", item_id="142")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))
        save_trash(tmp_path, Trash(entries=[entry]))
        monkeypatch.setattr("os.replace", record_replace)

        save_trash(tmp_path, Trash())

        assert targets == [NEXT_ID_FILE_NAME, trash_file_path(tmp_path).name]

    def test_removed_item_keeps_counter(self, tmp_path):
        task_list = save_items(tmp_path, "work", "1", "2")
        task_list.remove_item(task_list.get_item("2"))

        save_list(tmp_path, task_list)

        assert root_ids(tmp_path) == {1}
        assert load_next_id(tmp_path) == 3

    def test_deleted_list_keeps_counter(self, tmp_path):
        save_items(tmp_path, "work", "1", "2")

        delete_list(tmp_path, "work")

        assert root_ids(tmp_path) == set()
        assert load_next_id(tmp_path) == 3

    def test_emptied_list_passes_replaced_ids(self, tmp_path):
        save_items(tmp_path, "work", "1", "2")
        (tmp_path / NEXT_ID_FILE_NAME).unlink()

        save_items(tmp_path, "work")

        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "3"

    def test_deleting_passes_ids_of_every_file(self, tmp_path):
        save_items(tmp_path, "work", "1")
        save_items(tmp_path, "work.sub", "5")
        (tmp_path / NEXT_ID_FILE_NAME).unlink()

        delete_list(tmp_path, "work")

        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "6"

    def test_deleting_empty_list_writes_no_counter(self, tmp_path):
        save_items(tmp_path, "work")

        delete_list(tmp_path, "work")

        assert not (tmp_path / NEXT_ID_FILE_NAME).exists()

    def test_failed_counter_write_deletes_nothing(self, tmp_path, monkeypatch):
        def fail_replace(*args):
            raise OSError("disk full")

        save_items(tmp_path, "work", "1")
        save_items(tmp_path, "work.sub", "2")
        (tmp_path / NEXT_ID_FILE_NAME).unlink()
        monkeypatch.setattr("os.replace", fail_replace)

        with pytest.raises(OSError, match="disk full"):
            delete_list(tmp_path, "work")

        assert list_all_lists(tmp_path) == ["work", "work.sub"]

    def test_lost_counter_passes_every_list(self, tmp_path):
        save_items(tmp_path, "home", "3", "8")
        save_items(tmp_path, "work", "5")
        (tmp_path / NEXT_ID_FILE_NAME).unlink()

        assert root_ids(tmp_path) == {3, 5, 8}
        assert load_next_id(tmp_path) == 9

    @pytest.mark.parametrize(
        "content",
        [b"", b"abc", b"\xff", b"4.5", b"-3", b"2"],
        ids=["empty", "text", "invalid-utf8", "float", "negative", "stale"],
    )
    def test_damaged_counter_passes_existing_ids(self, tmp_path, content):
        task_list = save_items(tmp_path, "work", "7")
        (tmp_path / NEXT_ID_FILE_NAME).write_bytes(content)

        next_id = load_next_id(tmp_path)
        save_list(tmp_path, task_list)

        assert next_id == 8
        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "8"

    def test_lost_counter_passes_trashed_subtask(self, tmp_path):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent", item_id="142")
        item = add_subtask(task_list, "142", "child")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))

        save_trash(tmp_path, Trash(entries=[entry]))

        assert item.id == "142.1"
        assert root_ids(tmp_path) == set()
        assert load_next_id(tmp_path) == 143

    def test_emptied_trash_passes_replaced_ids(self, tmp_path):
        task_list = TaskliList(name="work")
        item = add_item(task_list, "task", item_id="142")
        entry = TrashEntry.from_item(task_list, item, datetime(2026, 1, 3))
        save_trash(tmp_path, Trash(entries=[entry]))
        assert not (tmp_path / NEXT_ID_FILE_NAME).exists()

        save_trash(tmp_path, Trash())

        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "143"

    def test_ignores_outdated_files(self, tmp_path):
        (tmp_path / "inbox.json").write_text(resource_text("list_v1.json"))
        trash_file_path(tmp_path).write_text(resource_text("trash_v1.json"))

        assert root_ids(tmp_path) == set()
        assert load_next_id(tmp_path) == 1

    @pytest.mark.parametrize(
        "content",
        [
            b"not valid json",
            b"\xff",
            b"[1, 2]",
            b'{"version": 2}',
            b'{"version": 2, "items": null, "entries": null}',
            b'{"version": 2, "items": [null], "entries": [null]}',
            b'{"version": 2, "items": [{"id": 9}], "entries": [{"item": 9}]}',
            b'{"version": 2, "items": [{"id": "x"}], "entries": [{}]}',
        ],
        ids=[
            "invalid-json",
            "invalid-utf8",
            "non-object",
            "missing-items",
            "null-items",
            "null-item",
            "int-id",
            "invalid-id",
        ],
    )
    def test_skips_malformed_files(self, tmp_path, content):
        (tmp_path / "broken.json").write_bytes(content)
        trash_file_path(tmp_path).write_bytes(content)
        save_items(tmp_path, "work", "4")
        (tmp_path / NEXT_ID_FILE_NAME).unlink()

        assert root_ids(tmp_path) == {4}
        assert load_next_id(tmp_path) == 5

    def test_undo_restores_counter(self, tmp_path):
        save_items(tmp_path, "work", "1")
        before = read_file_states(tmp_path)
        save_items(tmp_path, "work", "1", "2")
        record_undo(tmp_path, before, ["added"], 10)

        apply_undo(tmp_path, load_undo(tmp_path))

        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "2"
        assert load_next_id(tmp_path) == 2

    def test_undo_deletes_created_counter(self, tmp_path):
        before = read_file_states(tmp_path)
        save_items(tmp_path, "work", "1")
        record_undo(tmp_path, before, ["added"], 10)

        apply_undo(tmp_path, load_undo(tmp_path))

        assert not (tmp_path / NEXT_ID_FILE_NAME).exists()
        assert load_next_id(tmp_path) == 1
