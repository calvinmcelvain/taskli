from pathlib import Path

from taskli.env import (
    DAILY_COUNTS_FILE_NAME,
    NEXT_ID_FILE_NAME,
    SAVED_VIEWS_FILE_NAME,
    UNDO_DIR_NAME,
    resolve_storage_dir,
    scan_list_names,
)


class TestResolveStorageDir:
    def test_uses_env_var_override(self, taskli_env):
        result = resolve_storage_dir()

        assert result == taskli_env

    def test_defaults_to_home_dotfolder(self, monkeypatch, tmp_path):
        monkeypatch.delenv("TASKLI_PATH", raising=False)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        result = resolve_storage_dir()

        assert result == tmp_path / ".taskli"

    def test_creates_dir_when_missing(self, monkeypatch, tmp_path):
        target = tmp_path / "nested" / "store"
        monkeypatch.setenv("TASKLI_PATH", str(target))

        result = resolve_storage_dir()

        assert result == target
        assert target.is_dir()


class TestScanListNames:
    def test_returns_sorted_stems(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / "abc.json").write_text("{}")

        assert scan_list_names(tmp_path) == ["abc", "work"]

    def test_excludes_config_file(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / ".taskli.json").write_text("{}")

        assert scan_list_names(tmp_path) == ["work"]

    def test_excludes_daily_counts_file(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / DAILY_COUNTS_FILE_NAME).write_text("{}")

        assert scan_list_names(tmp_path) == ["work"]

    def test_excludes_last_view_file(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / ".taskli-last-view.json").write_text("{}")

        assert scan_list_names(tmp_path) == ["work"]

    def test_excludes_saved_views_file(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / SAVED_VIEWS_FILE_NAME).write_text("{}")

        assert scan_list_names(tmp_path) == ["work"]

    def test_excludes_trash_file(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / ".trash.json").write_text("{}")

        assert scan_list_names(tmp_path) == ["work"]

    def test_excludes_next_id_file(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / NEXT_ID_FILE_NAME).write_text("5")

        assert scan_list_names(tmp_path) == ["work"]

    def test_excludes_undo_entries(self, tmp_path):
        (tmp_path / "work.json").write_text("{}")
        (tmp_path / UNDO_DIR_NAME).mkdir()
        (tmp_path / UNDO_DIR_NAME / "00000001.json").write_text("{}")

        assert scan_list_names(tmp_path) == ["work"]

    def test_empty_dir_returns_empty(self, tmp_path):
        assert scan_list_names(tmp_path) == []
