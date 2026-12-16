from typing import get_args

import pytest

from taskli.exceptions import (
    InvalidConfigValueError,
    InvalidViewNameError,
    UnknownConfigKeyError,
    UnknownViewError,
)
from taskli.models.attributes import Color, Priority
from taskli.models.config import AfterChange, Config, Delimters


class TestConfig:
    def test_get_value(self):
        config = Config()

        assert config.get_value("default_list") == "inbox"

    def test_get_value_unknown_key_raises(self):
        config = Config()

        with pytest.raises(UnknownConfigKeyError):
            config.get_value("nope")

    def test_set_value_bool(self):
        config = Config()

        config.set_value("auto_prune", "true")

        assert config.auto_prune is True

    def test_silent_prune_defaults_false(self):
        config = Config()

        assert config.silent_prune is False

    def test_set_value_silent_prune(self):
        config = Config()

        config.set_value("silent_prune", "true")

        assert config.silent_prune is True

    def test_after_change_defaults_line(self):
        config = Config()

        assert config.after_change == "line"

    @pytest.mark.parametrize(
        "mode",
        list(get_args(AfterChange.__value__)),
        ids=["quiet", "line", "list", "last-view"],
    )
    def test_set_value_after_change(self, mode):
        config = Config()

        config.set_value("after_change", mode)

        assert config.after_change == mode

    def test_set_value_rejects_bad_after_change(self):
        config = Config()

        with pytest.raises(
            InvalidConfigValueError,
            match="'loud' is not a valid value for 'after_change'.",
        ):
            config.set_value("after_change", "loud")

    def test_set_value_rejects_bad_bool(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("auto_prune", "sortof")

    def test_set_value_sort_by(self):
        config = Config()

        config.set_value("default_sort", "priority")

        assert config.default_sort == "priority"

    def test_set_value_rejects_bad_sort_by(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_sort", "size")

    def test_set_value_priority(self):
        config = Config()

        config.set_value("default_priority", "high")

        assert config.default_priority == Priority.HIGH

    def test_set_value_rejects_bad_priority(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_priority", "urgent")

    def test_set_value_color(self):
        config = Config()

        config.set_value("default_color", "teal")

        assert config.default_color == Color.TEAL

    def test_set_value_rejects_bad_color(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_color", "notacolor")

    @pytest.mark.parametrize(
        "delimiter",
        list(get_args(Delimters.__value__)),
        ids=["dot", "slash", "dash", "pipe"],
    )
    def test_sets_allowed_delimiters(self, delimiter):
        config = Config()
        config.set_value("sublist_delimiter", delimiter)

        assert config.sublist_delimiter == delimiter

    def test_rejects_disallowed_delimiter(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("sublist_delimiter", ":")

    def test_set_value_rejects_empty_string(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("default_list", "")

    def test_set_value_unknown_key_raises(self):
        config = Config()

        with pytest.raises(UnknownConfigKeyError):
            config.set_value("nope", "x")

    def test_show_reminders_defaults_true(self):
        config = Config()

        assert config.show_reminders is True

    def test_agenda_window_defaults_week(self):
        config = Config()

        assert config.agenda_window == "week"

    def test_set_value_agenda_window(self):
        config = Config()

        config.set_value("agenda_window", "today")

        assert config.agenda_window == "today"

    def test_set_value_rejects_bad_agenda_window(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("agenda_window", "someday")

    def test_set_value_rejects_too_large_agenda_window(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("agenda_window", "9999999")

        assert config.agenda_window == "week"

    def test_inherit_sublist_color_defaults_true(self):
        config = Config()

        assert config.inherit_sublist_color is True

    def test_set_value_inherit_sublist_color(self):
        config = Config()

        config.set_value("inherit_sublist_color", "false")

        assert config.inherit_sublist_color is False

    def test_set_value_rejects_bad_inherit_sublist_color(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("inherit_sublist_color", "maybe")

    def test_trash_defaults(self):
        config = Config()

        assert config.prune_to_trash is False
        assert config.trash_retention_days == 30

    def test_set_value_prune_to_trash(self):
        config = Config()

        config.set_value("prune_to_trash", "true")

        assert config.prune_to_trash is True

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("45", 45), ("0", 0), ("none", 0), ("", 0), ("36500", 36500)],
        ids=["days", "zero", "none", "blank", "cap"],
    )
    def test_set_value_trash_retention_days(self, raw, expected):
        config = Config()

        config.set_value("trash_retention_days", raw)

        assert config.trash_retention_days == expected

    @pytest.mark.parametrize(
        "raw",
        ["-1", "abc", "36501"],
        ids=["negative", "non-numeric", "over-cap"],
    )
    def test_set_value_rejects_bad_trash_retention_days(self, raw):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("trash_retention_days", raw)

    def test_undo_depth_defaults_ten(self):
        config = Config()

        assert config.undo_depth == 10

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("25", 25), ("0", 0), ("100", 100)],
        ids=["depth", "zero", "cap"],
    )
    def test_set_value_undo_depth(self, raw, expected):
        config = Config()

        config.set_value("undo_depth", raw)

        assert config.undo_depth == expected

    @pytest.mark.parametrize(
        "raw",
        ["-1", "abc", "101"],
        ids=["negative", "non-numeric", "over-cap"],
    )
    def test_set_value_rejects_bad_undo_depth(self, raw):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("undo_depth", raw)


class TestViews:
    def test_defaults_empty(self):
        assert Config().views == {}

    def test_save_view(self):
        config = Config()

        config.save_view("focus", "-p high")

        assert config.views == {"focus": "-p high"}

    def test_save_view_overwrites(self):
        config = Config()
        config.save_view("focus", "-p high")

        config.save_view("focus", "--agenda")

        assert config.views == {"focus": "--agenda"}

    @pytest.mark.parametrize(
        "name",
        ["bad name", "", "@focus", "a.b"],
        ids=["space", "empty", "at", "dot"],
    )
    def test_save_view_rejects_bad_name(self, name):
        config = Config()

        with pytest.raises(
            InvalidViewNameError,
            match=f"'{name}' is not a valid view name.",
        ):
            config.save_view(name, "-p high")

        assert config.views == {}

    def test_drop_view(self):
        config = Config()
        config.save_view("focus", "-p high")
        config.save_view("other", "--agenda")

        config.drop_view("focus")

        assert config.views == {"other": "--agenda"}

    def test_drop_view_unknown_raises(self):
        config = Config()

        with pytest.raises(UnknownViewError, match="no saved view 'x'."):
            config.drop_view("x")

    def test_view_flags_returns_the_saved_flags(self):
        config = Config()
        config.save_view("focus", "-p high")

        assert config.view_flags("focus") == "-p high"

    def test_view_flags_unknown_raises(self):
        config = Config()

        with pytest.raises(UnknownViewError, match="no saved view 'x'."):
            config.view_flags("x")

    def test_setting_keys_omit_views_and_methods(self):
        keys = Config().setting_keys()

        assert "default_list" in keys
        assert "views" not in keys
        assert "save_view" not in keys

    def test_save_view_is_not_a_config_key(self):
        config = Config()

        with pytest.raises(
            UnknownConfigKeyError, match="'save_view' is not a config key."
        ):
            config.get_value("save_view")

    @pytest.mark.parametrize("method", ["get_value", "set_value"])
    def test_views_is_not_a_config_key(self, method):
        config = Config()
        args = ("views",) if method == "get_value" else ("views", "x")

        with pytest.raises(
            UnknownConfigKeyError, match="'views' is not a config key."
        ):
            getattr(config, method)(*args)
