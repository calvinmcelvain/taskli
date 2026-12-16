import json
import os

import pytest

from taskli.env import LAST_VIEW_FILE_NAME, LOCK_FILE_NAME
from taskli.models.config import Config
from taskli.storage.config import config_file_path, save_config
from taskli.storage.files import change_signature
from taskli.storage.lists import list_file_path, load_list, save_list
from utils import add_item, create_list


class TestChangeSignature:
    def test_lists_each_file_by_name_with_its_size(self, tmp_path):
        create_list(tmp_path, "work")
        size = list_file_path(tmp_path, "work").stat().st_size

        state = change_signature(tmp_path)

        assert state["work.json"][1] == size

    def test_changes_when_a_list_is_saved(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        before = change_signature(tmp_path)

        add_item(task_list, "task")
        save_list(tmp_path, task_list)

        assert change_signature(tmp_path) != before

    def test_skips_files_that_change_without_the_lists(self, tmp_path):
        (tmp_path / LOCK_FILE_NAME).write_text("")
        (tmp_path / LAST_VIEW_FILE_NAME).write_text("{}")
        (tmp_path / ".taskli-abc.tmp").write_text("")

        assert change_signature(tmp_path) == {}

    def test_skips_folders(self, tmp_path):
        (tmp_path / ".undo").mkdir()

        assert change_signature(tmp_path) == {}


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
