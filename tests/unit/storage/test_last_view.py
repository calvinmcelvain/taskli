from taskli.storage.last_view import (
    last_view_file_path,
    load_last_view,
    save_last_view,
)
from taskli.storage.lists import list_all_lists
from utils import create_list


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
