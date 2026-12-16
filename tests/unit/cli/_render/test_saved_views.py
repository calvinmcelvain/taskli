from rich.table import Table
from rich.text import Text

from taskli.cli._render.saved_views import build_views, render_views


class TestBuildViews:
    def test_returns_table_and_prints_nothing(self, capsys):
        result = build_views({"focus": "-p high"})

        assert isinstance(result, Table)
        assert [column.header for column in result.columns] == [
            "Name",
            "Flags",
        ]

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""

    def test_rows_are_sorted_by_name(self):
        result = build_views({"zed": "-p low", "abe": "--find x"})

        assert isinstance(result, Table)
        names = [cell.plain for cell in result.columns[0].cells]
        assert names == ["abe", "zed"]

    def test_empty_is_a_dim_text(self):
        result = build_views({})

        assert isinstance(result, Text)
        assert result.plain == "no saved views."
        assert result.style == "dim"


class TestRenderViews:
    def test_prints_names_and_flags(self, capsys):
        render_views({"focus": "work -p high"})

        out = capsys.readouterr().out
        assert "focus" in out
        assert "work -p high" in out

    def test_empty_message_is_dim(self, recording_console):
        render_views({})

        out = recording_console.export_text(styles=True)
        assert "\x1b[2mno saved views." in out
