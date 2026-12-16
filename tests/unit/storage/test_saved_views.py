import json

import pytest

from taskli.exceptions import CorruptedSavedViewsFileError
from taskli.models.saved_views import SavedViews
from taskli.storage.saved_views import (
    load_saved_views,
    save_saved_views,
    saved_views_file_path,
)


class TestSavedViewsFilePath:
    def test_is_the_hidden_json_file(self, tmp_path):
        path = saved_views_file_path(tmp_path)

        assert path == tmp_path / ".saved-views.json"


class TestLoadSavedViews:
    def test_missing_file_gives_empty_and_writes_nothing(self, tmp_path):
        saved = load_saved_views(tmp_path)

        assert saved.views == {}
        assert not saved_views_file_path(tmp_path).exists()

    def test_round_trip(self, tmp_path):
        save_saved_views(tmp_path, SavedViews(views={"focus": "work -p high"}))

        assert load_saved_views(tmp_path).views == {"focus": "work -p high"}

    def test_save_stamps_the_version(self, tmp_path):
        save_saved_views(tmp_path, SavedViews())

        raw = json.loads(saved_views_file_path(tmp_path).read_text())
        assert raw == {"views": {}, "version": 1}

    @pytest.mark.parametrize(
        "text",
        [
            "not valid json",
            "null",
            "[]",
            '{"version": 1, "views": []}',
            '{"version": 1, "views": {"a": 1}}',
            '{"version": 1, "views": {"bad name": "-p high"}}',
        ],
        ids=["corrupt", "null", "list", "views-list", "value", "bad-name"],
    )
    def test_corrupt_raises(self, tmp_path, text):
        saved_views_file_path(tmp_path).write_text(text)

        with pytest.raises(CorruptedSavedViewsFileError):
            load_saved_views(tmp_path)

    def test_unversioned_file_is_current(self, tmp_path):
        # with no migration steps, version 1 is also the oldest version.
        path = saved_views_file_path(tmp_path)
        path.write_text('{"views": {"a": "-p low"}}')

        assert load_saved_views(tmp_path).views == {"a": "-p low"}
