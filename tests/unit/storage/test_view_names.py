import json

import pytest

from taskli.storage.saved_views import saved_views_file_path
from taskli.storage.view_names import read_view_names


class TestReadViewNames:
    def test_missing_file(self, tmp_path):
        assert read_view_names(tmp_path) == []

    @pytest.mark.parametrize(
        "text",
        ["not valid json", "null", "[]", '{"views": []}', '{"views": null}'],
        ids=["corrupt", "null", "list", "views-list", "views-null"],
    )
    def test_wrong_shape(self, tmp_path, text):
        saved_views_file_path(tmp_path).write_text(text)

        assert read_view_names(tmp_path) == []

    def test_file_without_views(self, tmp_path):
        saved_views_file_path(tmp_path).write_text(json.dumps({"version": 1}))

        assert read_view_names(tmp_path) == []

    def test_sorted_names(self, tmp_path):
        saved_views_file_path(tmp_path).write_text(
            json.dumps({"views": {"work": "-p high", "focus": "--agenda"}})
        )

        assert read_view_names(tmp_path) == ["focus", "work"]
