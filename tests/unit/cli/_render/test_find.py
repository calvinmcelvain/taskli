from rich.table import Table

from taskli.cli._render.find import build_find, render_find
from taskli.models.lists import TaskliList
from utils import add_item, add_subtask


class TestBuildFind:
    def test_returns_table_and_prints_nothing(self, capsys):
        work = TaskliList(name="work")
        item = add_item(work, "ship")

        result = build_find([("work", item)], "shp")

        assert isinstance(result, Table)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderFind:
    def test_empty_rows_prints_dim_message(self, capsys):
        render_find([], "ship")

        out = capsys.readouterr().out
        assert 'no items match "ship".' in out

    def test_empty_message_keeps_brackets_literal(self, capsys):
        render_find([], "[red]x")

        out = capsys.readouterr().out
        assert 'no items match "[red]x".' in out

    def test_row_content(self, capsys):
        work = TaskliList(name="work")
        add_item(work, "chores")
        item = add_subtask(work, "1", "ship")

        render_find([("work", item)], "ship")

        out = capsys.readouterr().out
        assert "work" in out
        assert "1.1" in out
        assert "ship" in out

    def test_display_name_uses_delimiter(self, capsys):
        work = TaskliList(name="work.meetings")
        item = add_item(work, "sync")

        render_find([("work.meetings", item)], "sync", delimiter="/")

        out = capsys.readouterr().out
        assert "work/meetings" in out
