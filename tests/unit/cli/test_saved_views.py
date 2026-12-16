import pytest

from taskli.cli.parser import build_parser, expand_view
from taskli.cli.saved_views import strip_save_view
from taskli.models.saved_views import SavedViews
from taskli.storage.saved_views import save_saved_views


def store_views(taskli_env, views):
    save_saved_views(taskli_env, SavedViews(views=views))


class TestStripSaveView:
    def test_drops_the_flag_and_its_name(self):
        flags = strip_save_view(
            ["work", "-p", "high", "--save-view", "focus"], build_parser()
        )

        assert flags == "work -p high"

    def test_drops_the_equals_form(self):
        flags = strip_save_view(
            ["--save-view=focus", "-p", "high"], build_parser()
        )

        assert flags == "-p high"

    def test_drops_the_name_when_the_flag_is_first(self):
        flags = strip_save_view(
            ["--save-view", "focus", "--agenda", "week"], build_parser()
        )

        assert flags == "--agenda week"

    def test_keeps_a_value_that_starts_like_the_flag(self):
        flags = strip_save_view(
            ["--find=--save-me", "--save-view", "f"], build_parser()
        )

        assert flags == "--find=--save-me"

    @pytest.mark.parametrize(
        ("argv", "head", "full"),
        [
            (["--save-v", "focus"], "--save-v", "--save-view"),
            (["--ag", "week", "--save-view", "v"], "--ag", "--agenda"),
            (["--ag=3", "--save-view", "v"], "--ag", "--agenda"),
        ],
        ids=["save-view", "agenda", "equals-form"],
    )
    def test_rejects_an_abbreviated_flag(self, capsys, argv, head, full):
        with pytest.raises(SystemExit) as raised:
            strip_save_view(argv, build_parser())

        assert raised.value.code == 2
        assert f"spell out '{head}' as '{full}' to save a view." in (
            capsys.readouterr().err
        )

    def test_passes_through_a_name_that_is_no_option_prefix(self):
        flags = strip_save_view(["--nope", "--save-view", "v"], build_parser())

        assert flags == "--nope"


class TestExpandView:
    def test_returns_the_args_when_no_view_is_named(self, taskli_env):
        parser = build_parser()
        args = parser.parse_args(["work", "-p", "high"])

        assert expand_view(parser, args) is args

    def test_marks_the_result_as_viewed(self, taskli_env):
        store_views(taskli_env, {"a": "-p high"})
        parser = build_parser()

        merged = expand_view(parser, parser.parse_args(["@a"]))

        assert merged.viewed is True
        assert merged.priority == parser.parse_args(["-p", "high"]).priority

    def test_typed_value_replaces_the_stored_one(self, taskli_env):
        store_views(taskli_env, {"a": "-p high"})
        parser = build_parser()

        merged = expand_view(parser, parser.parse_args(["@a", "-p", "low"]))

        assert merged.priority == parser.parse_args(["-p", "low"]).priority

    def test_typed_agenda_replaces_the_stored_one(self, taskli_env):
        store_views(taskli_env, {"a": "--agenda week"})
        parser = build_parser()

        merged = expand_view(
            parser, parser.parse_args(["@a", "--agenda", "3"])
        )

        assert merged.agenda == parser.parse_args(["--agenda", "3"]).agenda

    def test_repeatable_flag_appends(self, taskli_env):
        store_views(taskli_env, {"a": "--due today"})
        parser = build_parser()

        merged = expand_view(
            parser, parser.parse_args(["@a", "--due", "tomorrow"])
        )

        assert len(merged.due) == 2

    def test_stored_list_is_kept(self, taskli_env):
        store_views(taskli_env, {"a": "work -p high"})
        parser = build_parser()

        merged = expand_view(parser, parser.parse_args(["@a"]))

        assert merged.list == "work"

    def test_view_flag_takes_a_typed_list(self, taskli_env):
        store_views(taskli_env, {"a": "work -p high"})
        parser = build_parser()

        merged = expand_view(
            parser, parser.parse_args(["--view", "a", "home"])
        )

        assert merged.list == "home"

    def test_scope_flag_merges(self, taskli_env):
        store_views(taskli_env, {"a": "-p high"})
        parser = build_parser()

        merged = expand_view(parser, parser.parse_args(["@a", "--all"]))

        assert merged.all is True

    def test_leaves_a_save_untouched(self, taskli_env):
        parser = build_parser()
        args = parser.parse_args(["@a", "--save-view", "b"])

        assert expand_view(parser, args) is args

    def test_stored_view_naming_another_view_errors(self, taskli_env, capsys):
        store_views(taskli_env, {"a": "@b", "b": "-p high"})
        parser = build_parser()

        with pytest.raises(SystemExit) as raised:
            expand_view(parser, parser.parse_args(["@a"]))

        assert raised.value.code == 2
        assert "can't use another view" in capsys.readouterr().err
