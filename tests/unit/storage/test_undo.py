import json
import sys
from pathlib import Path

import pytest

from taskli.env import UNDO_DIR_NAME
from taskli.exceptions import CorruptedUndoFileError
from taskli.migrations import CURRENT_UNDO_VERSION
from taskli.models.config import Config
from taskli.models.daily_counts import DailyCounts
from taskli.models.trash import Trash
from taskli.storage.config import save_config
from taskli.storage.daily_counts import (
    daily_counts_file_path,
    save_daily_counts,
)
from taskli.storage.last_view import save_last_view
from taskli.storage.trash import save_trash
from taskli.storage.undo import (
    apply_undo,
    clear_undo,
    extend_undo,
    load_undo,
    read_file_states,
    record_undo,
)
from utils import create_list, save_items


def record_write(
    storage_dir: Path, name: str, content: bytes, *, depth: int = 10
) -> bool:
    before = read_file_states(storage_dir)
    (storage_dir / name).write_bytes(content)

    return record_undo(storage_dir, before, [f"wrote {name}"], depth)


def undo_file_names(storage_dir: Path) -> list[str]:
    return sorted(
        path.name for path in (storage_dir / UNDO_DIR_NAME).glob("*")
    )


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

    def test_leaves_out_daily_counts(self, tmp_path):
        save_daily_counts(tmp_path, DailyCounts())

        states = read_file_states(tmp_path)

        assert daily_counts_file_path(tmp_path).name not in states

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
