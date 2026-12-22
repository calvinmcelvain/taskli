import re
from typing import get_args

import pytest

from taskli.exceptions import (
    InvalidConfigValueError,
    UnknownConfigKeyError,
)
from taskli.models.attributes import Color, Priority
from taskli.models.config import AfterChange, Config, Delimters
from taskli.models.registry import MANUAL_SORT, sortable


class TestConfigDescriptions:
    def test_every_field_has_one(self):
        missing = [
            key
            for key, field in Config.model_fields.items()
            if not field.description
        ]

        assert missing == []

    @pytest.mark.parametrize(
        ("key", "values"),
        [
            ("after_change", get_args(AfterChange.__value__)),
            ("default_sort", (*sortable(), MANUAL_SORT)),
        ],
        ids=["after-change", "default-sort"],
    )
    def test_names_every_accepted_value(self, key, values):
        description = Config.model_fields[key].description

        words = re.findall(r"[\w-]+", str(description))

        assert set(values) <= set(words)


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

    def test_set_value_sort_by_manual(self):
        config = Config()

        config.set_value("default_sort", "manual")

        assert config.default_sort == "manual"

    def test_manual_sort_survives_a_round_trip(self):
        config = Config(default_sort="manual")

        loaded = Config.model_validate_json(config.model_dump_json())

        assert loaded.default_sort == "manual"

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

    def test_log_window_defaults_week(self):
        config = Config()

        assert config.log_window == "week"

    def test_set_value_log_window(self):
        config = Config()

        config.set_value("log_window", " Month ")

        assert config.log_window == "month"

    def test_set_value_rejects_bad_log_window(self):
        config = Config()

        with pytest.raises(InvalidConfigValueError):
            config.set_value("log_window", "overdue")

        assert config.log_window == "week"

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

    def test_set_value_tui_theme(self):
        config = Config()

        config.set_value("tui_theme", "nord")

        assert config.tui_theme == "nord"

    @pytest.mark.parametrize(
        "raw",
        ["none", "NONE", ""],
        ids=["none", "uppercase", "blank"],
    )
    def test_set_value_clears_tui_theme(self, raw):
        config = Config(tui_theme="nord")

        config.set_value("tui_theme", raw)

        assert config.tui_theme is None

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
