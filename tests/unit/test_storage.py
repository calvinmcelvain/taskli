import errno
import json
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

from taskli.env import LOCK_FILE_NAME, NEXT_ID_FILE_NAME, UNDO_DIR_NAME
from taskli.migrations import (
    CURRENT_CONFIG_VERSION,
    CURRENT_LIST_VERSION,
    CURRENT_TRASH_VERSION,
    CURRENT_UNDO_VERSION,
)
from taskli.models.attributes import Color, Priority, Status
from taskli.models.config import Config
from taskli.models.tasks import TaskliList
from taskli.models.trash import Trash, TrashEntry
from taskli.storage import (
    CorruptedConfigFileError,
    CorruptedListFileError,
    CorruptedTrashFileError,
    CorruptedUndoFileError,
    InvalidListNameError,
    ListAlreadyExistsError,
    ListNotFoundError,
    OutdatedConfigFileError,
    OutdatedListFileError,
    OutdatedTrashFileError,
    StorageLockedError,
    TooManyAncestorListsError,
    apply_undo,
    clear_undo,
    config_file_path,
    create_list,
    delete_list,
    extend_undo,
    is_same_list,
    last_view_file_path,
    list_all_lists,
    list_exists,
    list_file_path,
    load_config,
    load_last_view,
    load_list,
    load_next_id,
    load_or_create_list,
    load_trash,
    load_undo,
    migrate_all,
    read_file_states,
    record_undo,
    rename_list,
    resort_all_lists,
    root_ids,
    save_config,
    save_last_view,
    save_list,
    save_trash,
    storage_lock,
    trash_file_path,
)
from utils import add_item, add_subtask, resource_text, sort


def record_write(
    storage_dir: Path, name: str, content: bytes, *, depth: int = 10
) -> bool:
    before = read_file_states(storage_dir)
    (storage_dir / name).write_bytes(content)

    return record_undo(storage_dir, before, [f"wrote {name}"], depth)


def save_items(storage_dir: Path, name: str, *item_ids: str) -> TaskliList:
    task_list = TaskliList(name=name)
    for item_id in item_ids:
        add_item(task_list, f"task {item_id}", item_id=item_id)
    save_list(storage_dir, task_list)

    return task_list


def undo_file_names(storage_dir: Path) -> list[str]:
    return sorted(
        path.name for path in (storage_dir / UNDO_DIR_NAME).glob("*")
    )


class TestAtomicWrite:
    def test_failed_list_save_keeps_old_contents(self, tmp_path, monkeypatch):
        def fail_replace(*args):
            raise OSError("disk full")

        task_list = create_list(tmp_path, "work")
        before = list_file_path(tmp_path, "work").read_text()
        add_item(task_list, "task")
        monkeypatch.setattr("os.replace", fail_replace)

        with pytest.raises(OSError, match="disk full"):
            save_list(tmp_path, task_list)

        assert list_file_path(tmp_path, "work").read_text() == before
        assert list(tmp_path.glob("*.tmp")) == []

    def test_failed_config_save_keeps_old_contents(
        self, tmp_path, monkeypatch
    ):
        def fail_replace(*args):
            raise OSError("disk full")

        save_config(tmp_path, Config())
        before = config_file_path(tmp_path).read_text()
        monkeypatch.setattr("os.replace", fail_replace)

        with pytest.raises(OSError, match="disk full"):
            save_config(tmp_path, Config(default_list="work"))

        assert config_file_path(tmp_path).read_text() == before
        assert list(tmp_path.glob("*.tmp")) == []

    def test_save_through_symlink_updates_target(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")
        link = list_file_path(tmp_path, "work")
        target = tmp_path / "synced" / "shared.json"
        target.parent.mkdir()
        link.rename(target)
        link.symlink_to(target)

        save_list(tmp_path, task_list)

        assert link.is_symlink()
        assert not target.is_symlink()
        assert json.loads(target.read_text())["items"][0]["text"] == "task"

    def test_save_keeps_existing_mode(self, tmp_path, monkeypatch):
        task_list = create_list(tmp_path, "work")
        path = list_file_path(tmp_path, "work")
        path.chmod(0o600)
        temp_modes = []

        def record_mode(fd):
            temp_modes.append(os.fstat(fd).st_mode & 0o777)

        monkeypatch.setattr("os.fsync", record_mode)

        save_list(tmp_path, task_list)

        assert path.stat().st_mode & 0o777 == 0o600
        assert temp_modes == [0o600]

    def test_matching_mode_needs_no_chmod(self, tmp_path, monkeypatch):
        def fail_chmod(*args, **kwargs):
            raise PermissionError("chmod refused")

        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")
        monkeypatch.setattr("os.chmod", fail_chmod)

        save_list(tmp_path, task_list)

        assert load_list(tmp_path, "work").items[0].text == "task"

    def test_new_file_gets_default_mode(self, tmp_path):
        plain = tmp_path / "plain.txt"
        plain.write_text("")

        create_list(tmp_path, "work")

        path = list_file_path(tmp_path, "work")
        assert path.stat().st_mode == plain.stat().st_mode


class TestStorageLock:
    def test_held_lock_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("taskli.storage.LOCK_TIMEOUT", 0)

        with storage_lock(tmp_path):
            with pytest.raises(StorageLockedError, match="try again"):
                with storage_lock(tmp_path):
                    pass

    def test_waits_for_release(self, tmp_path):
        held = threading.Event()
        releasing = threading.Event()

        def hold_briefly():
            with storage_lock(tmp_path):
                held.set()
                time.sleep(0.1)
                releasing.set()

        holder = threading.Thread(target=hold_briefly)
        holder.start()
        assert held.wait(timeout=5)

        with storage_lock(tmp_path):
            waited = releasing.is_set()

        holder.join()
        assert waited

    def test_free_after_exit(self, tmp_path, monkeypatch):
        monkeypatch.setattr("taskli.storage.LOCK_TIMEOUT", 0)
        entered = []

        with storage_lock(tmp_path):
            entered.append("first")
        with storage_lock(tmp_path):
            entered.append("second")

        assert entered == ["first", "second"]

    def test_free_after_body_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("taskli.storage.LOCK_TIMEOUT", 0)
        entered = []

        with pytest.raises(ValueError, match="boom"):
            with storage_lock(tmp_path):
                raise ValueError("boom")
        with storage_lock(tmp_path):
            entered.append("second")

        assert entered == ["second"]

    def test_body_os_error_propagates(self, tmp_path):
        error = BlockingIOError("from the body")

        with pytest.raises(BlockingIOError) as caught:
            with storage_lock(tmp_path):
                raise error

        assert caught.value is error

    def test_unsupported_lock_runs_body(self, tmp_path, monkeypatch):
        def fail_flock(*args):
            raise OSError(errno.ENOTSUP, "not supported")

        monkeypatch.setattr("fcntl.flock", fail_flock)
        entered = []

        with storage_lock(tmp_path):
            entered.append("body")

        assert entered == ["body"]

    def test_lock_file_excluded_from_list_all_lists(self, tmp_path):
        create_list(tmp_path, "work")

        with storage_lock(tmp_path):
            names = list_all_lists(tmp_path)

        assert (tmp_path / LOCK_FILE_NAME).exists()
        assert names == ["work"]


class TestConfigLifecycle:
    def test_config_file_path_is_dotfile(self, tmp_path):
        assert config_file_path(tmp_path) == tmp_path / ".taskli.json"

    def test_config_file_excluded_from_list_all_lists(self, tmp_path):
        save_config(tmp_path, Config())
        create_list(tmp_path, "work")

        assert list_all_lists(tmp_path) == ["work"]

    def test_load_config_creates_defaults_when_missing(self, tmp_path):
        config = load_config(tmp_path)

        assert isinstance(config, Config)
        assert config_file_path(tmp_path).exists()

    def test_load_config_round_trips(self, tmp_path):
        config = load_config(tmp_path)
        config.set_value("auto_prune", "true")
        save_config(tmp_path, config)

        reloaded = load_config(tmp_path)

        assert reloaded.auto_prune is True

    def test_load_config_raises_for_corrupted_file(self, tmp_path):
        config_file_path(tmp_path).write_text("not valid json")

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_non_dict_json(self, tmp_path):
        config_file_path(tmp_path).write_text("null")

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_bad_default_sort(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "default_sort": "bogus",
                }
            )
        )

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_caps_large_agenda_window(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "agenda_window": "9999999",
                }
            )
        )

        config = load_config(tmp_path)

        assert config.agenda_window == "36500"

    def test_load_config_raises_for_bad_agenda_window(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "agenda_window": "someday",
                }
            )
        )

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_outdated_file(self, tmp_path):
        config_file_path(tmp_path).write_text(
            resource_text("config_v0_legacy.json")
        )

        with pytest.raises(OutdatedConfigFileError, match="tk --migrate"):
            load_config(tmp_path)

    def test_save_config_stamps_current_version(self, tmp_path):
        save_config(tmp_path, Config())

        raw = json.loads(config_file_path(tmp_path).read_text())

        assert raw["version"] == CURRENT_CONFIG_VERSION


class TestLastView:
    def test_round_trips(self, tmp_path):
        view = {"list": "work", "all": True, "tags": ["a"]}
        save_last_view(tmp_path, view)

        result = load_last_view(tmp_path)

        assert result == view

    def test_save_swallows_write_error(self, tmp_path):
        storage_dir = tmp_path / "f"
        storage_dir.write_text("")

        save_last_view(storage_dir, {"op": "view"})

        assert load_last_view(storage_dir) is None

    def test_excluded_from_list_all_lists(self, tmp_path):
        save_last_view(tmp_path, {"list": "work"})
        create_list(tmp_path, "work")

        assert list_all_lists(tmp_path) == ["work"]

    def test_missing_returns_none(self, tmp_path):
        assert load_last_view(tmp_path) is None

    def test_corrupt_json_returns_none(self, tmp_path):
        last_view_file_path(tmp_path).write_text("not valid json")

        assert load_last_view(tmp_path) is None

    def test_non_dict_json_returns_none(self, tmp_path):
        last_view_file_path(tmp_path).write_text("[1, 2]")

        assert load_last_view(tmp_path) is None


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
        task_list.mark_done("1")
        task_list.mark_in_progress("1.1")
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

    def test_removed_item_keeps_counter(self, tmp_path):
        task_list = save_items(tmp_path, "work", "1", "2")
        task_list.remove_item("2")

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


class TestReadFileStates:
    def test_covers_every_undoable_file(self, tmp_path):
        save_config(tmp_path, Config())
        save_trash(tmp_path, Trash())
        save_last_view(tmp_path, {"op": "view"})
        create_list(tmp_path, "work.meetings")
        save_items(tmp_path, "work", "1")

        states = read_file_states(tmp_path)

        assert sorted(states) == [
            ".taskli.json",
            ".taskli.next-id",
            ".trash.json",
            "work.json",
            "work.meetings.json",
        ]

    def test_reads_contents_and_mode(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_bytes(b"\xff\r\n")
        path.chmod(0o600)

        state = read_file_states(tmp_path)["work.json"]

        assert state.text == "\xff\r\n"
        assert state.mode == 0o600

    def test_skips_non_files(self, tmp_path):
        (tmp_path / "folder.json").mkdir()
        (tmp_path / "dangling.json").symlink_to(tmp_path / "gone")

        assert read_file_states(tmp_path) == {}

    def test_unreadable_file_is_none(self, tmp_path, monkeypatch):
        def fail_read(*args):
            raise PermissionError("read refused")

        (tmp_path / "work.json").write_text("{}")
        monkeypatch.setattr(Path, "read_bytes", fail_read)

        assert read_file_states(tmp_path) == {"work.json": None}

    def test_names_limit_what_is_read(self, tmp_path, monkeypatch):
        read_bytes = Path.read_bytes
        read_names = []

        def record_read(path):
            read_names.append(path.name)
            return read_bytes(path)

        (tmp_path / "home.json").write_text("{}")
        (tmp_path / "work.json").write_text("[]")
        monkeypatch.setattr(Path, "read_bytes", record_read)

        states = read_file_states(tmp_path, ["work.json", "gone.json"])

        assert list(states) == ["work.json"]
        assert states["work.json"].text == "[]"
        assert read_names == ["work.json"]


class TestUndo:
    def test_restores_exact_bytes(self, tmp_path):
        original = b"\xff\x00\xc3(\r\n"
        path = tmp_path / "work.json"
        path.write_bytes(original)
        recorded = record_write(tmp_path, "work.json", b"{}")

        apply_undo(tmp_path, load_undo(tmp_path))

        assert recorded is True
        assert path.read_bytes() == original

    def test_restores_deleted_file_with_mode(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_text("{}")
        path.chmod(0o600)
        before = read_file_states(tmp_path)
        path.unlink()
        record_undo(tmp_path, before, ["deleted"], 10)

        apply_undo(tmp_path, load_undo(tmp_path))

        assert path.read_text() == "{}"
        assert path.stat().st_mode & 0o777 == 0o600

    def test_keeps_mode_of_existing_file(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_text("{}")
        path.chmod(0o644)
        record_write(tmp_path, "work.json", b"[]")
        path.chmod(0o600)

        apply_undo(tmp_path, load_undo(tmp_path))

        assert path.read_text() == "{}"
        assert path.stat().st_mode & 0o777 == 0o600

    def test_removes_created_file(self, tmp_path):
        record_write(tmp_path, "work.json", b"{}")

        apply_undo(tmp_path, load_undo(tmp_path))

        assert not (tmp_path / "work.json").exists()

    def test_walks_back_one_entry_at_a_time(self, tmp_path):
        record_write(tmp_path, "work.json", b"first")
        record_write(tmp_path, "work.json", b"second")

        apply_undo(tmp_path, load_undo(tmp_path))

        assert (tmp_path / "work.json").read_bytes() == b"first"
        assert undo_file_names(tmp_path) == ["00000001.json"]

    def test_failed_apply_keeps_entry(self, tmp_path, monkeypatch):
        def fail_replace(*args):
            raise OSError("disk full")

        (tmp_path / "work.json").write_text("{}")
        record_write(tmp_path, "work.json", b"[]")
        entry = load_undo(tmp_path)
        monkeypatch.setattr("os.replace", fail_replace)

        with pytest.raises(OSError, match="disk full"):
            apply_undo(tmp_path, entry)

        assert load_undo(tmp_path) == entry

    def test_record_stamps_version_and_messages(self, tmp_path):
        record_write(tmp_path, "work.json", b"{}")

        path = tmp_path / UNDO_DIR_NAME / "00000001.json"
        raw = json.loads(path.read_text())
        assert raw["version"] == CURRENT_UNDO_VERSION
        assert raw["messages"] == ["wrote work.json"]

    @pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX modes")
    def test_record_creates_private_folder(self, tmp_path):
        record_write(tmp_path, "work.json", b"{}")

        mode = (tmp_path / UNDO_DIR_NAME).stat().st_mode
        assert mode & 0o777 == 0o700

    def test_record_without_change_writes_nothing(self, tmp_path):
        create_list(tmp_path, "work")
        before = read_file_states(tmp_path)

        recorded = record_undo(tmp_path, before, ["nothing"], 10)

        assert recorded is True
        assert not (tmp_path / UNDO_DIR_NAME).exists()

    def test_record_trims_oldest(self, tmp_path):
        for content in (b"1", b"2", b"3"):
            record_write(tmp_path, "work.json", content, depth=2)

        assert undo_file_names(tmp_path) == ["00000002.json", "00000003.json"]

    def test_record_without_change_trims(self, tmp_path):
        record_write(tmp_path, "work.json", b"1")
        record_write(tmp_path, "work.json", b"2")

        record_undo(tmp_path, read_file_states(tmp_path), [], 1)

        assert undo_file_names(tmp_path) == ["00000002.json"]

    def test_record_orders_entries_by_number(self, tmp_path):
        record_write(tmp_path, "work.json", b"1")
        undo_dir = tmp_path / UNDO_DIR_NAME
        (undo_dir / "00000001.json").rename(undo_dir / "99999999.json")

        record_write(tmp_path, "work.json", b"2")
        record_write(tmp_path, "work.json", b"3")

        assert load_undo(tmp_path).files["work.json"].before.text == "2"
        assert undo_file_names(tmp_path) == [
            "100000000.json",
            "100000001.json",
            "99999999.json",
        ]

    def test_record_depth_zero_clears(self, tmp_path):
        record_write(tmp_path, "work.json", b"1")

        recorded = record_undo(tmp_path, read_file_states(tmp_path), [], 0)

        assert recorded is True
        assert undo_file_names(tmp_path) == []

    def test_record_failed_write_returns_false(self, tmp_path, monkeypatch):
        def fail_replace(*args):
            raise OSError("disk full")

        monkeypatch.setattr("os.replace", fail_replace)

        recorded = record_write(tmp_path, "work.json", b"{}")

        assert recorded is False
        assert undo_file_names(tmp_path) == []

    def test_record_deleted_unreadable_file_returns_false(self, tmp_path):
        (tmp_path / "home.json").write_text("{}")

        recorded = record_undo(tmp_path, {"work.json": None}, ["deleted"], 10)

        assert recorded is False
        assert list(load_undo(tmp_path).files) == ["home.json"]

    def test_record_ignores_file_still_unreadable(self, tmp_path, monkeypatch):
        def fail_read(*args):
            raise PermissionError("read refused")

        (tmp_path / "work.json").write_text("{}")
        monkeypatch.setattr(Path, "read_bytes", fail_read)

        recorded = record_undo(tmp_path, {"work.json": None}, ["nothing"], 10)

        assert recorded is True

    def test_clear_leaves_other_files(self, tmp_path):
        record_write(tmp_path, "work.json", b"1")
        (tmp_path / UNDO_DIR_NAME / "notes.json").write_text("{}")

        clear_undo(tmp_path)

        assert load_undo(tmp_path) is None
        assert undo_file_names(tmp_path) == ["notes.json"]

    def test_load_without_entries_returns_none(self, tmp_path):
        assert load_undo(tmp_path) is None

    @pytest.mark.parametrize(
        "content",
        [
            b"not valid json",
            b"[1, 2]",
            b'{"messages": [], "files": {"work.json": {}}}',
            b'{"messages": ["\xff"], "files": {}}',
        ],
        ids=["invalid-json", "non-object", "invalid-change", "invalid-utf8"],
    )
    def test_load_raises_for_corrupted_entry(self, tmp_path, content):
        (tmp_path / UNDO_DIR_NAME).mkdir()
        (tmp_path / UNDO_DIR_NAME / "00000001.json").write_bytes(content)

        with pytest.raises(CorruptedUndoFileError, match="undo file"):
            load_undo(tmp_path)

    @pytest.mark.parametrize(
        "name",
        ["../evil.json", "/evil.json", "a/evil.json", "a\\b.json", "..", "."],
        ids=["parent", "absolute", "nested", "backslash", "dots", "dot"],
    )
    def test_load_rejects_path_names(self, tmp_path, name):
        entry = {
            "messages": [],
            "files": {name: {"before": None, "after": None}},
        }
        (tmp_path / UNDO_DIR_NAME).mkdir()
        (tmp_path / UNDO_DIR_NAME / "00000001.json").write_text(
            json.dumps(entry)
        )

        with pytest.raises(CorruptedUndoFileError, match="undo file"):
            load_undo(tmp_path)

    def test_extend_updates_newest_entry(self, tmp_path):
        record_write(tmp_path, "home.json", b"1")
        record_write(tmp_path, "work.json", b"1")
        before = read_file_states(tmp_path, ["work.json"])
        (tmp_path / "work.json").write_bytes(b"2")

        extend_undo(tmp_path, before, ["work.json"])

        entry = load_undo(tmp_path)
        assert undo_file_names(tmp_path) == ["00000001.json", "00000002.json"]
        assert entry.messages == ["wrote work.json"]
        assert entry.files["work.json"].before is None
        assert entry.conflicts(read_file_states(tmp_path)) == []

    def test_extend_without_entry_reads_nothing(self, tmp_path, monkeypatch):
        read_names = []

        def record_read(path):
            read_names.append(path.name)
            return b""

        before = read_file_states(tmp_path, ["work.json"])
        (tmp_path / "work.json").write_text("{}")
        monkeypatch.setattr(Path, "read_bytes", record_read)

        extend_undo(tmp_path, before, ["work.json"])

        assert read_names == []
        assert not (tmp_path / UNDO_DIR_NAME).exists()

    def test_extend_leaves_corrupted_entry(self, tmp_path):
        path = tmp_path / UNDO_DIR_NAME / "00000001.json"
        path.parent.mkdir()
        path.write_text("not valid json")
        before = read_file_states(tmp_path, ["work.json"])
        (tmp_path / "work.json").write_text("{}")

        extend_undo(tmp_path, before, ["work.json"])

        assert path.read_text() == "not valid json"

    def test_extend_swallows_write_error(self, tmp_path, monkeypatch):
        def fail_replace(*args):
            raise OSError("disk full")

        record_write(tmp_path, "work.json", b"1")
        before = read_file_states(tmp_path, ["work.json"])
        (tmp_path / "work.json").write_bytes(b"2")
        monkeypatch.setattr("os.replace", fail_replace)

        extend_undo(tmp_path, before, ["work.json"])

        current = read_file_states(tmp_path)
        assert load_undo(tmp_path).conflicts(current) == ["work.json"]


class TestListLifecycle:
    def test_create_list_persists_empty_list(self, tmp_path):
        task_list = create_list(tmp_path, "work")

        assert isinstance(task_list, TaskliList)
        assert list_exists(tmp_path, "work")

    def test_create_list_rejects_duplicate(self, tmp_path):
        create_list(tmp_path, "work")

        with pytest.raises(ListAlreadyExistsError):
            create_list(tmp_path, "work")

    def test_create_list_without_color_defaults_to_none(self, tmp_path):
        task_list = create_list(tmp_path, "work")

        assert task_list.color is None

    def test_create_list_with_color_persists_it(self, tmp_path):
        task_list = create_list(tmp_path, "work", color=Color.CORAL)

        assert task_list.color is Color.CORAL
        assert load_list(tmp_path, "work").color is Color.CORAL

    @pytest.mark.parametrize(
        "name",
        ["work.", ".meetings", "work..meetings"],
        ids=["trailing-dot", "leading-dot", "consecutive-dots"],
    )
    def test_list_file_path_rejects_malformed_name(self, tmp_path, name):
        with pytest.raises(InvalidListNameError):
            list_file_path(tmp_path, name)

    def test_list_file_path_allows_two_ancestor_levels(self, tmp_path):
        list_file_path(tmp_path, "work.meetings.boring")

    def test_list_file_path_rejects_excessive_depth(self, tmp_path):
        with pytest.raises(TooManyAncestorListsError):
            list_file_path(tmp_path, "work.meetings.boring.extra")

    def test_create_list_auto_creates_missing_parent(self, tmp_path):
        create_list(tmp_path, "work.meetings")

        assert list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "work.meetings")
        assert load_list(tmp_path, "work").items == []

    def test_create_list_does_not_reset_existing_parent(self, tmp_path):
        parent = create_list(tmp_path, "work")
        add_item(parent, "existing task")
        save_list(tmp_path, parent)

        create_list(tmp_path, "work.meetings")

        assert load_list(tmp_path, "work").items[0].text == "existing task"

    def test_delete_list_removes_file(self, tmp_path):
        create_list(tmp_path, "work")

        delete_list(tmp_path, "work")

        assert not list_exists(tmp_path, "work")

    def test_delete_list_raises_for_missing(self, tmp_path):
        with pytest.raises(ListNotFoundError):
            delete_list(tmp_path, "ghost")

    def test_delete_list_cascades_to_descendants(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "work.meetings")
        create_list(tmp_path, "work.meetings.notes")

        deleted = delete_list(tmp_path, "work")

        assert deleted == ["work.meetings", "work.meetings.notes"]
        assert not list_exists(tmp_path, "work")
        assert not list_exists(tmp_path, "work.meetings")
        assert not list_exists(tmp_path, "work.meetings.notes")

    def test_delete_list_does_not_cascade_to_sibling(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "workshop")

        delete_list(tmp_path, "work")

        assert list_exists(tmp_path, "workshop")

    def test_rename_list_moves_file(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "existing task")
        save_list(tmp_path, task_list)

        rename_list(tmp_path, "work", "job")

        assert not list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "job")
        renamed = load_list(tmp_path, "job")
        assert renamed.name == "job"
        assert renamed.items[0].text == "existing task"

    def test_rename_list_returns_renamed_pairs(self, tmp_path):
        create_list(tmp_path, "work")

        renamed = rename_list(tmp_path, "work", "job")

        assert renamed == [("work", "job")]

    def test_rename_list_raises_for_missing_source(self, tmp_path):
        with pytest.raises(ListNotFoundError):
            rename_list(tmp_path, "ghost", "job")

    def test_rename_list_raises_for_existing_target(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "job")

        with pytest.raises(ListAlreadyExistsError):
            rename_list(tmp_path, "work", "job")

    def test_rename_list_cascades_to_descendants(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "work.meetings")
        create_list(tmp_path, "work.meetings.notes")

        renamed = rename_list(tmp_path, "work", "job")

        assert renamed == [
            ("work", "job"),
            ("work.meetings", "job.meetings"),
            ("work.meetings.notes", "job.meetings.notes"),
        ]
        assert not list_exists(tmp_path, "work")
        assert not list_exists(tmp_path, "work.meetings")
        assert not list_exists(tmp_path, "work.meetings.notes")
        assert list_exists(tmp_path, "job")
        assert list_exists(tmp_path, "job.meetings")
        assert list_exists(tmp_path, "job.meetings.notes")

    def test_rename_list_raises_for_colliding_descendant_target(
        self, tmp_path
    ):
        create_list(tmp_path, "work")
        create_list(tmp_path, "work.meetings")
        create_list(tmp_path, "job.meetings")

        with pytest.raises(ListAlreadyExistsError):
            rename_list(tmp_path, "work", "job")

        assert list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "work.meetings")

    def test_rename_list_self_rename_is_noop(self, tmp_path):
        create_list(tmp_path, "work")

        renamed = rename_list(tmp_path, "work", "work")

        assert renamed == []
        assert list_exists(tmp_path, "work")

    def test_rename_list_does_not_affect_sibling(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "workshop")

        rename_list(tmp_path, "work", "job")

        assert list_exists(tmp_path, "workshop")

    def test_list_all_lists_sorted(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "abc")

        assert list_all_lists(tmp_path) == ["abc", "work"]

    def test_is_same_list_follows_symlink(self, tmp_path):
        create_list(tmp_path, "work")
        list_file_path(tmp_path, "home").symlink_to(
            list_file_path(tmp_path, "work")
        )

        assert is_same_list(tmp_path, "work", "home")

    def test_is_same_list_rejects_copied_file(self, tmp_path):
        create_list(tmp_path, "work")
        contents = list_file_path(tmp_path, "work").read_bytes()
        list_file_path(tmp_path, "home").write_bytes(contents)

        assert not is_same_list(tmp_path, "work", "home")

    def test_is_same_list_compares_names_of_missing_files(self, tmp_path):
        create_list(tmp_path, "work")

        assert is_same_list(tmp_path, "gone", "gone")
        assert not is_same_list(tmp_path, "work", "gone")


class TestSublistColorInheritance:
    def test_sublist_inherits_colored_parent(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        sublist = create_list(tmp_path, "work.meetings", config=Config())

        assert sublist.color is Color.CORAL
        assert load_list(tmp_path, "work.meetings").color is Color.CORAL

    def test_deep_auto_created_ancestor_inherits(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        create_list(tmp_path, "work.meetings.q3", config=Config())

        assert load_list(tmp_path, "work.meetings").color is Color.CORAL
        assert load_list(tmp_path, "work.meetings.q3").color is Color.CORAL

    def test_explicit_color_overrides_inheritance(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        sublist = create_list(
            tmp_path, "work.meetings", color=Color.TEAL, config=Config()
        )

        assert sublist.color is Color.TEAL

    def test_inheritance_disabled_falls_back_to_default_color(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)
        config = Config(inherit_sublist_color=False, default_color=Color.TEAL)

        sublist = create_list(tmp_path, "work.meetings", config=config)

        assert sublist.color is Color.TEAL

    def test_root_list_takes_default_color(self, tmp_path):
        config = Config(default_color=Color.TEAL)

        task_list = create_list(tmp_path, "work", config=config)

        assert task_list.color is Color.TEAL

    def test_no_config_leaves_color_unset(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        sublist = create_list(tmp_path, "work.sub")

        assert sublist.color is None

    def test_corrupt_ancestor_falls_back_to_default_color(self, tmp_path):
        (tmp_path / "work.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config = Config(default_color=Color.TEAL)

        create_list(tmp_path, "work.meetings", config=config)

        assert load_list(tmp_path, "work.meetings").color is Color.TEAL

    def test_rename_into_nested_name_keeps_ancestor_white(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "existing task")
        save_list(tmp_path, task_list)

        rename_list(tmp_path, "work", "team.work")

        assert load_list(tmp_path, "team").color is Color.WHITE


class TestLoadList:
    def test_auto_creates_default_list(self, tmp_path):
        task_list = load_list(tmp_path, "inbox")

        assert task_list.name == "inbox"
        assert list_exists(tmp_path, "inbox")

    def test_raises_for_missing_non_default_list(self, tmp_path):
        with pytest.raises(ListNotFoundError):
            load_list(tmp_path, "work")

    def test_round_trips_saved_items(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")
        save_list(tmp_path, task_list)

        reloaded = load_list(tmp_path, "work")

        assert len(reloaded.items) == 1
        assert reloaded.items[0].text == "task"

    def test_copied_file_saves_to_itself(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")
        save_list(tmp_path, task_list)
        original = list_file_path(tmp_path, "work").read_bytes()
        list_file_path(tmp_path, "home").write_bytes(original)

        copied = load_list(tmp_path, "home")
        add_item(copied, "new")
        save_list(tmp_path, copied)

        assert copied.name == "home"
        assert list_file_path(tmp_path, "work").read_bytes() == original
        assert len(load_list(tmp_path, "home").items) == 2

    def test_symlinked_list_keeps_own_name(self, tmp_path):
        create_list(tmp_path, "work")
        list_file_path(tmp_path, "home").symlink_to(
            list_file_path(tmp_path, "work")
        )

        assert load_list(tmp_path, "home").name == "home"

    def test_symlink_sorted_after_target_keeps_own_name(self, tmp_path):
        create_list(tmp_path, "home")
        list_file_path(tmp_path, "work").symlink_to(
            list_file_path(tmp_path, "home")
        )

        assert load_list(tmp_path, "work").name == "work"

    def test_other_spelling_skips_dangling_symlink(self, case_insensitive_env):
        create_list(case_insensitive_env, "work")
        list_file_path(case_insensitive_env, "dangling").symlink_to(
            case_insensitive_env / "gone"
        )

        assert load_list(case_insensitive_env, "WORK").name == "work"

    def test_matching_name_needs_no_scan(self, tmp_path, monkeypatch):
        def fail_scan(*args):
            raise AssertionError("scanned the folder")

        create_list(tmp_path, "work")
        monkeypatch.setattr("taskli.storage.scan_list_names", fail_scan)

        assert load_list(tmp_path, "work").name == "work"

    def test_invalid_utf8_raises(self, tmp_path):
        list_file_path(tmp_path, "work").write_bytes(b'{"name": "\xff"}')

        with pytest.raises(CorruptedListFileError):
            load_list(tmp_path, "work")

    def test_load_list_preserves_due_date_and_description(self, tmp_path):
        (tmp_path / "inbox.json").write_text(resource_text("list_v2.json"))

        items = {i.text: i for i in load_list(tmp_path, "inbox").items}

        assert items["renew the domain"].due_date == datetime(2020, 2, 1)
        assert items["write the changelog"].description == "some longer note"

    def test_raises_for_corrupted_file(self, tmp_path):
        (tmp_path / "broken.json").write_text("not valid json")

        with pytest.raises(CorruptedListFileError):
            load_list(tmp_path, "broken")

    def test_raises_for_non_dict_json(self, tmp_path):
        (tmp_path / "broken.json").write_text("[1, 2, 3]")

        with pytest.raises(CorruptedListFileError):
            load_list(tmp_path, "broken")

    def test_save_list_persists_subtasks_in_id_order(self, tmp_path):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent")
        first = add_subtask(task_list, "1", "a")
        second = add_subtask(task_list, "1", "b")
        first.id, second.id = second.id, first.id

        save_list(tmp_path, task_list)
        reloaded = load_list(tmp_path, "work")

        children = reloaded.items[0].children
        assert [child.text for child in children] == ["b", "a"]

    def test_load_list_reindexes_subtasks_on_read(self, tmp_path):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent")
        add_subtask(task_list, "1", "a").id = "1.5"
        add_subtask(task_list, "1", "b").id = "1.9"

        save_list(tmp_path, task_list)
        reloaded = load_list(tmp_path, "work")

        children = reloaded.items[0].children
        assert [child.id for child in children] == ["1.1", "1.2"]

    def test_keeps_root_ids_and_order(self, tmp_path):
        save_items(tmp_path, "work", "9", "5")

        reloaded = load_list(tmp_path, "work")

        assert [item.id for item in reloaded.items] == ["9", "5"]

    def test_save_list_stamps_current_version(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")

        save_list(tmp_path, task_list)

        raw = json.loads(list_file_path(tmp_path, "work").read_text())
        assert raw["version"] == CURRENT_LIST_VERSION

    def test_save_list_refuses_view_only_list(self, tmp_path):
        with pytest.raises(RuntimeError, match="view-only"):
            save_list(tmp_path, TaskliList(name="work", view_only=True))

    def test_raises_for_v1_file(self, tmp_path):
        (tmp_path / "inbox.json").write_text(resource_text("list_v1.json"))

        with pytest.raises(OutdatedListFileError, match="tk --migrate"):
            load_list(tmp_path, "inbox")

    def test_raises_for_unversioned_legacy_file(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_text(
            json.dumps(
                {
                    "name": "work",
                    "items": [
                        {
                            "id": 1,
                            "text": "task",
                            "created_at": "2020-01-01T00:00:00",
                        }
                    ],
                }
            )
        )

        with pytest.raises(OutdatedListFileError, match="tk --migrate"):
            load_list(tmp_path, "work")

    def test_raises_for_legacy_done_bool_not_silently_todo(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_text(
            json.dumps(
                {
                    "name": "work",
                    "items": [
                        {
                            "id": 1,
                            "text": "task",
                            "done": True,
                            "created_at": "2020-01-01T00:00:00",
                        }
                    ],
                }
            )
        )

        with pytest.raises(OutdatedListFileError):
            load_list(tmp_path, "work")

    def test_auto_creates_configured_default_list(self, tmp_path):
        config = load_config(tmp_path)
        config.default_list = "work"
        save_config(tmp_path, config)

        task_list = load_list(tmp_path, "work")

        assert isinstance(task_list, TaskliList)
        assert task_list.name == "work"


class TestLoadOrCreateList:
    def test_creates_when_missing(self, tmp_path):
        task_list = load_or_create_list(tmp_path, "work")

        assert task_list.name == "work"
        assert list_exists(tmp_path, "work")

    def test_loads_existing(self, tmp_path):
        created = create_list(tmp_path, "work")
        add_item(created, "task")
        save_list(tmp_path, created)

        loaded = load_or_create_list(tmp_path, "work")

        assert len(loaded.items) == 1

    def test_creates_missing_parent_chain(self, tmp_path):
        task_list = load_or_create_list(tmp_path, "work.meetings")

        assert task_list.name == "work.meetings"
        assert list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "work.meetings")


class TestResortAllLists:
    def test_resorts_and_reindexes_every_list(self, tmp_path):
        for name in ("work", "home"):
            task_list = create_list(tmp_path, name)
            add_item(task_list, "low", priority=Priority.LOW)
            add_item(task_list, "high", priority=Priority.HIGH)
            add_subtask(task_list, "2", "low", priority=Priority.LOW)
            add_subtask(task_list, "2", "high", priority=Priority.HIGH)
            save_list(tmp_path, task_list)

        resort_all_lists(tmp_path, sort("priority"))

        for name in ("work", "home"):
            reloaded = load_list(tmp_path, name)
            assert [item.text for item in reloaded.items] == [
                "high",
                "low",
            ]
            assert [item.id for item in reloaded.items] == ["2", "1"]
            children = reloaded.items[0].children
            assert [(child.id, child.text) for child in children] == [
                ("2.1", "high"),
                ("2.2", "low"),
            ]

    def test_skips_corrupted_list(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "low", priority=Priority.LOW)
        add_item(task_list, "high", priority=Priority.HIGH)
        save_list(tmp_path, task_list)
        (tmp_path / "broken.json").write_text("not valid json")

        resort_all_lists(tmp_path, sort("priority"))

        reloaded = load_list(tmp_path, "work")
        assert [item.text for item in reloaded.items] == ["high", "low"]


class TestMigrate:
    def test_migrates_legacy_list_and_config(self, tmp_path):
        (tmp_path / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(tmp_path).write_text(
            resource_text("config_v0_legacy.json")
        )

        results = migrate_all(tmp_path)

        assert results == [("config", "migrated"), ("inbox", "migrated")]

        task_list = load_list(tmp_path, "inbox")
        config = load_config(tmp_path)
        assert task_list.items[0].status == Status.DONE
        assert task_list.items[0].modified_at == task_list.items[0].created_at
        assert task_list.items[2].priority == Priority.HIGH
        assert config.default_priority == Priority.HIGH

    def test_migrates_config_with_large_agenda_window(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps({"agenda_window": "9999999"})
        )

        results = migrate_all(tmp_path)

        assert results == [("config", "migrated")]
        assert load_config(tmp_path).agenda_window == "36500"

    def test_current_file_leaves_counter_alone(self, tmp_path):
        (tmp_path / "inbox.json").write_text(resource_text("list_v2.json"))

        results = migrate_all(tmp_path)

        assert results == [("inbox", "current")]
        assert not (tmp_path / NEXT_ID_FILE_NAME).exists()

    def test_numbers_lists_then_trash_without_collisions(self, tmp_path):
        (tmp_path / "home.json").write_text(resource_text("list_v1.json"))
        (tmp_path / "work.json").write_text(resource_text("list_v1.json"))
        trash_file_path(tmp_path).write_text(resource_text("trash_v1.json"))

        results = migrate_all(tmp_path)

        assert results == [
            ("home", "migrated"),
            ("work", "migrated"),
            ("trash", "migrated"),
        ]

        home_ids = [item.id for item in load_list(tmp_path, "home").items]
        work_ids = [item.id for item in load_list(tmp_path, "work").items]
        entries = load_trash(tmp_path).entries
        assert home_ids == ["1", "2", "3"]
        assert work_ids == ["4", "5", "6"]
        assert [entry.item.id for entry in entries] == ["7", "8"]
        assert (tmp_path / NEXT_ID_FILE_NAME).read_text() == "9"

    def test_resumes_after_interrupted_run(self, tmp_path):
        home_path = tmp_path / "home.json"
        home_path.write_text(resource_text("list_v2.json"))
        (tmp_path / "work.json").write_text(resource_text("list_v1.json"))

        results = migrate_all(tmp_path)

        assert results == [("home", "current"), ("work", "migrated")]
        assert home_path.read_text() == resource_text("list_v2.json")

        work_ids = [item.id for item in load_list(tmp_path, "work").items]
        assert work_ids == ["4", "5", "6"]
        assert load_next_id(tmp_path) == 7

    def test_reports_unreadable_for_corrupt_trash(self, tmp_path):
        trash_file_path(tmp_path).write_text("not valid json")

        results = migrate_all(tmp_path)

        assert results == [("trash", "unreadable")]
        assert trash_file_path(tmp_path).read_text() == "not valid json"

    def test_reports_unreadable_for_corrupt_json(self, tmp_path):
        (tmp_path / "inbox.json").write_text("not valid json")

        results = migrate_all(tmp_path)

        assert results == [("inbox", "unreadable")]

    def test_non_dict_json_reported_without_aborting_walk(self, tmp_path):
        (tmp_path / "aaa.json").write_text("null")
        (tmp_path / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        results = migrate_all(tmp_path)

        assert results == [("aaa", "unreadable"), ("zzz", "migrated")]

    def test_reports_unreadable_when_migrated_form_fails_validation(
        self, tmp_path
    ):
        broken = {"name": "inbox", "items": [{"id": 1, "done": True}]}
        path = tmp_path / "inbox.json"
        path.write_text(json.dumps(broken))

        results = migrate_all(tmp_path)

        assert results == [("inbox", "unreadable")]
        assert json.loads(path.read_text()) == broken

    def test_malformed_item_structure_does_not_crash_walk(self, tmp_path):
        (tmp_path / "aaa.json").write_text('{"name": "aaa", "items": [null]}')
        (tmp_path / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        results = migrate_all(tmp_path)

        assert results == [("aaa", "unreadable"), ("zzz", "migrated")]

    def test_unresolvable_list_name_does_not_crash_walk(self, tmp_path):
        (tmp_path / "a.b.c.d.json").write_text('{"name": "a.b.c.d"}')
        (tmp_path / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        results = migrate_all(tmp_path)

        assert results == [("a.b.c.d", "unreadable"), ("zzz", "migrated")]

    def test_second_run_is_noop(self, tmp_path):
        (tmp_path / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(tmp_path).write_text(
            resource_text("config_v0_legacy.json")
        )
        trash_file_path(tmp_path).write_text(resource_text("trash_v1.json"))
        migrate_all(tmp_path)
        before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

        results = migrate_all(tmp_path)

        assert results == [
            ("config", "current"),
            ("inbox", "current"),
            ("trash", "current"),
        ]

        after = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
        assert after == before
