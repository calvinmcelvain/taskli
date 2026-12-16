import pytest

from taskli.commands.saved_views import (
    drop_view,
    list_views,
    save_view,
    view_flags,
)
from taskli.exceptions import (
    CorruptedSavedViewsFileError,
    InvalidViewNameError,
    UnknownViewError,
)
from taskli.storage.config import config_file_path
from taskli.storage.saved_views import (
    load_saved_views,
    saved_views_file_path,
)


class TestSaveView:
    def test_writes_the_saved_views_file(self, taskli_env):
        result = save_view("focus", "work -p high")

        assert result.messages == ["saved view 'focus': work -p high"]
        assert load_saved_views(taskli_env).views == {"focus": "work -p high"}

    def test_keeps_the_config_free_of_views(self, taskli_env):
        save_view("focus", "-p high")

        assert "views" not in config_file_path(taskli_env).read_text()

    def test_overwrites(self, taskli_env):
        save_view("focus", "-p high")

        save_view("focus", "-p low")

        assert load_saved_views(taskli_env).views == {"focus": "-p low"}

    def test_rejects_a_bad_name_and_writes_nothing(self, taskli_env):
        with pytest.raises(InvalidViewNameError):
            save_view("bad name", "-p high")

        assert not saved_views_file_path(taskli_env).exists()

    def test_corrupt_file_raises(self, taskli_env):
        saved_views_file_path(taskli_env).write_text("not valid json")

        with pytest.raises(CorruptedSavedViewsFileError):
            save_view("focus", "-p high")


class TestDropView:
    def test_removes_the_view(self, taskli_env):
        save_view("a", "-p high")
        save_view("b", "--agenda")

        result = drop_view("a")

        assert result.messages == ["dropped view 'a'."]
        assert load_saved_views(taskli_env).views == {"b": "--agenda"}

    def test_unknown_view_raises(self, taskli_env):
        with pytest.raises(UnknownViewError, match="no saved view 'nope'."):
            drop_view("nope")


class TestViewFlags:
    def test_returns_the_flags(self, taskli_env):
        save_view("focus", "work -p high")

        assert view_flags("focus") == "work -p high"

    def test_unknown_view_raises(self, taskli_env):
        with pytest.raises(UnknownViewError, match="no saved view 'nope'."):
            view_flags("nope")

    def test_writes_nothing(self, taskli_env):
        with pytest.raises(UnknownViewError):
            view_flags("nope")

        assert not saved_views_file_path(taskli_env).exists()


class TestListViews:
    def test_empty_without_a_file(self, taskli_env):
        assert list_views() == {}

        assert not saved_views_file_path(taskli_env).exists()

    def test_returns_every_view(self, taskli_env):
        save_view("a", "-p high")
        save_view("b", "--agenda")

        assert list_views() == {"a": "-p high", "b": "--agenda"}
