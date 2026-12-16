import pytest

from taskli.commands.add import add
from taskli.commands.config import (
    drop_view,
    save_view,
    set_config,
    view_flags,
)
from taskli.exceptions import InvalidViewNameError, UnknownViewError
from taskli.storage.config import load_config
from taskli.storage.lists import load_list


class TestSetConfig:
    def test_persists_value(self, taskli_env, config):
        result = set_config("auto_prune", "true")

        assert result.messages == ["set 'auto_prune' to 'true'."]
        assert load_config(taskli_env).auto_prune is True

    def test_persists_inherit_sublist_color(self, taskli_env, config):
        set_config("inherit_sublist_color", "false")

        assert load_config(taskli_env).inherit_sublist_color is False

    def test_default_sort_resorts_every_list(self, taskli_env, config):
        add("work", ["low task"], {"priority": "low"})
        add("work", ["high task"], {"priority": "high"})

        set_config("default_sort", "priority")

        assert [item.text for item in load_list(taskli_env, "work").items] == [
            "high task",
            "low task",
        ]


class TestSaveView:
    def test_persists_view(self, taskli_env, config):
        result = save_view("focus", "-p high")

        assert result.messages == ["saved view 'focus': -p high"]
        assert load_config(taskli_env).views == {"focus": "-p high"}

    def test_overwrites_view(self, taskli_env, config):
        save_view("focus", "-p high")

        save_view("focus", "--agenda")

        assert load_config(taskli_env).views == {"focus": "--agenda"}

    def test_rejects_bad_name(self, taskli_env, config):
        with pytest.raises(InvalidViewNameError):
            save_view("bad name", "-p high")

        assert load_config(taskli_env).views == {}


class TestDropView:
    def test_removes_view(self, taskli_env, config):
        save_view("focus", "-p high")

        result = drop_view("focus")

        assert result.messages == ["dropped view 'focus'."]
        assert load_config(taskli_env).views == {}

    def test_unknown_view_raises(self, taskli_env, config):
        with pytest.raises(UnknownViewError, match="no saved view 'nope'."):
            drop_view("nope")


class TestViewFlags:
    def test_returns_saved_flags(self, taskli_env, config):
        save_view("focus", "-p high")

        assert view_flags("focus") == "-p high"

    def test_unknown_view_raises(self, taskli_env, config):
        with pytest.raises(UnknownViewError, match="no saved view 'nope'."):
            view_flags("nope")
