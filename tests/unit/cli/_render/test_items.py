from datetime import date, datetime

from rich.console import Group

from taskli.cli._render.items import build_items, render_items
from taskli.models.attributes import Priority
from taskli.models.lists import TaskliList
from utils import add_item, add_subtask, freeze_today


class TestBuildItems:
    def test_returns_group_and_prints_nothing(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")

        result = build_items("chores", todo.items)

        assert isinstance(result, Group)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderItems:
    def test_child_renders_as_own_row(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")
        add_subtask(todo, "1", "beta")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        lines = out.splitlines()
        child_line = next(line for line in lines if "beta" in line)
        assert "1.1" in child_line

    def test_child_row_indented_past_parent(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")
        add_subtask(todo, "1", "beta")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        lines = out.splitlines()
        parent_line = next(line for line in lines if "alpha" in line)
        child_line = next(line for line in lines if "beta" in line)
        assert child_line.index("beta") > parent_line.index("alpha")

    def test_grandchild_indented_past_child(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")
        add_subtask(todo, "1", "beta")
        add_subtask(todo, "1.1", "gamma")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        lines = out.splitlines()
        child_line = next(line for line in lines if "beta" in line)
        grandchild_line = next(line for line in lines if "gamma" in line)
        assert "1.1.1" in grandchild_line
        assert grandchild_line.index("gamma") > child_line.index("beta")

    def test_row_shows_the_priority_value(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", priority=Priority.HIGH)

        render_items("chores", todo.items)

        lines = capsys.readouterr().out.splitlines()
        assert "high" in next(line for line in lines if "wash up" in line)

    def test_brackets_printed_verbatim(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", tags=["[/x]", "[red]"])

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        assert "[/x]" in out
        assert "[red]" in out

    def test_description_shows_pilcrow(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", description="scrub the tub")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "wash up" in line)
        assert "¶" in row

    def test_no_description_omits_pilcrow(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "wash up" in line)
        assert "¶" not in row

    def test_recurring_item_shows_repeat_marker(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", recurrence="week")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "wash up" in line)
        assert "wash up ↻" in row

    def test_item_without_rule_omits_repeat_marker(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "wash up" in line)
        assert "↻" not in row

    def test_repeat_marker_between_pilcrow_and_start(
        self, capsys, monkeypatch
    ):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(
            todo,
            "wash up",
            description="scrub the tub",
            recurrence="week",
            start_date=datetime(2026, 12, 20),
        )

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        assert "wash up ¶ ↻ (starts 2026-12-20)" in out

    def test_planned_item_shows_start_after_pilcrow(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(
            todo,
            "wash up",
            description="scrub the tub",
            start_date=datetime(2026, 12, 20),
        )

        render_items("chores", todo.items)

        assert "wash up ¶ (starts 2026-12-20)" in capsys.readouterr().out

    def test_started_item_omits_start(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", start_date=datetime(2026, 12, 13))

        render_items("chores", todo.items)

        assert "starts" not in capsys.readouterr().out

    def test_done_item_omits_start(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", start_date=datetime(2026, 12, 20))
        todo.get_item("1").mark_done()

        render_items("chores", todo.items)

        assert "starts" not in capsys.readouterr().out
