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

    def test_empty_message_is_dim(self, recording_console):
        render_find([], "ship")

        out = recording_console.export_text(styles=True)
        assert '\x1b[2mno items match "ship".' in out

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

    def test_done_item_text_dim_and_strike(self, recording_console):
        work = TaskliList(name="work")
        item = add_item(work, "wash up")
        item.mark_done()

        render_find([("work", item)], "wash")

        lines = recording_console.export_text(styles=True).splitlines()
        row = next(line for line in lines if "wash up" in line)
        assert "\x1b[2;9mwash up" in row
