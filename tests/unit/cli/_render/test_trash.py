from datetime import datetime

from rich.table import Table

from taskli.cli._render.trash import build_trash, render_trash
from taskli.models.lists import TaskliList
from taskli.models.trash import TrashEntry
from utils import add_item, add_subtask


class TestBuildTrash:
    def test_returns_table_and_prints_nothing(self, capsys):
        work = TaskliList(name="work")
        ship = add_item(work, "ship")
        entry = TrashEntry.from_item(work, ship, datetime(2026, 12, 12))

        result = build_trash([entry])

        assert isinstance(result, Table)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderTrash:
    def test_empty_prints_dim_message(self, recording_console):
        render_trash([])

        out = recording_console.export_text(styles=True)
        assert "\x1b[2mthe trash is empty.\x1b[0m" in out

    def test_rows_numbered_in_given_order(self, capsys):
        work = TaskliList(name="work")
        ship = add_item(work, "ship")
        home = TaskliList(name="home")
        add_item(home, "shop")
        milk = add_subtask(home, "1", "milk")
        entries = [
            TrashEntry.from_item(work, ship, datetime(2026, 12, 12, 14, 3)),
            TrashEntry.from_item(home, milk, datetime(2026, 12, 11, 9, 40)),
        ]

        render_trash(entries)

        lines = capsys.readouterr().out.splitlines()
        header = next(line for line in lines if "Removed" in line)
        rows = [
            [cell.strip() for cell in line.split("│")[1:-1]]
            for line in lines
            if line.startswith("│")
        ]
        assert header.index("#") < header.index("Task")
        assert header.index("Task") < header.index("From")
        assert header.index("From") < header.index("Removed")
        assert rows == [
            ["1", "☐ ship", "work / 1", "2026-12-12 14:03"],
            ["2", "☐ milk", "home / 1.1", "2026-12-11 09:40"],
        ]

    def test_subtask_rows_only_fill_task(self, capsys):
        work = TaskliList(name="work")
        ship = add_item(work, "ship")
        add_subtask(work, "1", "cut branch")
        add_subtask(work, "1", "tag build")
        entry = TrashEntry.from_item(work, ship, datetime(2026, 12, 12, 14, 3))

        render_trash([entry])

        rows = [
            [cell.strip() for cell in line.split("│")[1:-1]]
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("│")
        ]
        assert rows[1:] == [
            ["", "├── ☐ cut branch", "", ""],
            ["", "└── ☐ tag build", "", ""],
        ]

    def test_from_uses_delimiter(self, capsys):
        work = TaskliList(name="work.meetings")
        sync = add_item(work, "sync")
        entry = TrashEntry.from_item(work, sync, datetime(2026, 12, 12))

        render_trash([entry], delimiter="/")

        assert "work/meetings / 1" in capsys.readouterr().out

    def test_brackets_printed_verbatim(self, capsys):
        work = TaskliList(name="work[red]")
        bug = add_item(work, "fix [bold]bug")
        entry = TrashEntry.from_item(work, bug, datetime(2026, 12, 12))

        render_trash([entry])

        out = capsys.readouterr().out
        assert "fix [bold]bug" in out
        assert "work[red] / 1" in out
