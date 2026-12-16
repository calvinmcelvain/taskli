from datetime import date

import pytest

from taskli.cli.modifiers import join_modifiers
from taskli.cli.parser import build_parser
from taskli.cli.view_commands import view_filter
from taskli.models.query import build_filter
from utils import freeze_today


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
