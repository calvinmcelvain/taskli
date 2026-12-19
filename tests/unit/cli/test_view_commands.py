from datetime import date

import pytest

from taskli.cli import main
from taskli.cli.modifiers import join_modifiers
from taskli.cli.parser import build_parser
from taskli.cli.view_commands import view_filter
from taskli.commands.session import last_view
from taskli.models.query import build_filter
from utils import freeze_today


class TestLog:
    def test_shows_done_items_from_every_list(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "beta"])
        main(["-d", "1", "2"])
        main(["-rm", "2"])
        capsys.readouterr()

        exit_code = main(["home", "--log"])

        out = capsys.readouterr().out
        assert exit_code == 0
        assert "alpha" in out
        assert "beta" in out
        assert "(trash)" in out

    def test_empty_window(self, taskli_env, capsys):
        exit_code = main(["--log", "today"])

        out = capsys.readouterr().out
        assert exit_code == 0
        assert "nothing completed in this window." in out


class TestStats:
    def test_summarizes_completions(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--tag", "urgent"])
        main(["-d", "1"])
        capsys.readouterr()

        exit_code = main(["--stats", "month"])

        out = capsys.readouterr().out
        assert exit_code == 0
        assert "completed" in out
        assert "work" in out
        assert "urgent" in out


class TestCrossListViewFlags:
    @pytest.mark.parametrize("flag", ["--log", "--stats"])
    def test_bad_window_is_an_error(self, taskli_env, capsys, flag):
        exit_code = main([flag, "someday"])

        assert exit_code == 1
        assert "log window must be" in capsys.readouterr().err

    @pytest.mark.parametrize("flag", ["--log", "--stats"])
    def test_rejects_modifiers(self, taskli_env, capsys, flag):
        exit_code = main([flag, "--priority", "high"])

        assert exit_code == 2
        assert f"--priority is not valid with {flag}." in (
            capsys.readouterr().err
        )

    @pytest.mark.parametrize("flag", ["--log", "--stats"])
    def test_is_not_saved_or_recorded(self, taskli_env, capsys, flag):
        main([flag])
        exit_code = main([flag, "--save-view", "v"])

        assert exit_code == 2
        assert not last_view()


class TestBuildFilterParity:
    @pytest.mark.parametrize(
        ("argv", "values"),
        [
            ([], {}),
            (["--priority", "high"], {"priority": ["high"]}),
            (["--tag", "x"], {"tags": ["x"]}),
            (
                ["--priority", "low", "--tag", "x"],
                {"priority": ["low"], "tags": ["x"]},
            ),
            (["--due", "overdue"], {"due_date": ["overdue"]}),
            (["--due", "none"], {"due_date": ["none"]}),
            (
                ["--due", "tomorrow", "--due", "12-20-2030"],
                {"due_date": ["tomorrow", "12-20-2030"]},
            ),
            (["--today"], {"due_date": ["today"]}),
            (["--undated"], {"due_date": ["none"]}),
            (
                ["--due", "overdue", "--today", "--undated"],
                {"due_date": ["overdue", "today", "none"]},
            ),
        ],
    )
    def test_cli_and_build_filter_agree(self, monkeypatch, argv, values):
        freeze_today(monkeypatch, date(2026, 3, 10))
        parser = build_parser()
        args = parser.parse_args(argv)
        join_modifiers(parser, args)

        assert view_filter(args) == build_filter(values)
