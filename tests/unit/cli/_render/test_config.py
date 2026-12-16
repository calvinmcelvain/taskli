from rich.table import Table
from rich.text import Text

from taskli.cli._render.config import build_config, build_views
from taskli.models.config import Config


class TestBuildConfig:
    def test_returns_table_and_prints_nothing(self, capsys):
        result = build_config(Config())

        assert isinstance(result, Table)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""

    def test_omits_views(self):
        result = build_config(Config(views={"focus": "work -p high"}))

        keys = [cell.plain for cell in result.columns[0].cells]
        assert "views" not in keys


class TestBuildViews:
    def test_rows_hold_name_and_flags(self):
        result = build_views({"focus": "work -p high"})

        assert isinstance(result, Table)
        assert [c.plain for c in result.columns[0].cells] == ["focus"]
        assert [c.plain for c in result.columns[1].cells] == ["work -p high"]

    def test_rows_sorted_by_name(self):
        result = build_views({"b": "--all", "a": "--agenda"})

        assert isinstance(result, Table)
        assert [c.plain for c in result.columns[0].cells] == ["a", "b"]
        assert [c.plain for c in result.columns[1].cells] == [
            "--agenda",
            "--all",
        ]

    def test_empty_returns_message(self):
        result = build_views({})

        assert isinstance(result, Text)
        assert result.plain == "no saved views."
        assert result.style == "dim"
