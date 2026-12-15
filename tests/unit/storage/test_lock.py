import errno
import threading
import time

import pytest

from taskli.env import LOCK_FILE_NAME
from taskli.exceptions import StorageLockedError
from taskli.storage.lists import list_all_lists
from taskli.storage.lock import storage_lock
from utils import create_list


class TestStorageLock:
    def test_held_lock_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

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
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)
        entered = []

        with storage_lock(tmp_path):
            entered.append("first")
        with storage_lock(tmp_path):
            entered.append("second")

        assert entered == ["first", "second"]

    def test_free_after_body_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)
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
