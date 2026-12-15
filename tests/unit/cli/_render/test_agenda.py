from datetime import date, datetime

from rich.console import Group

from taskli.cli._render.agenda import build_agenda, render_agenda
from taskli.models.attributes import Priority
from taskli.models.lists import TaskliList
from utils import add_item, add_subtask, freeze_today


class TestBuildAgenda:
    def test_returns_group_and_prints_nothing(self, capsys):
        work = TaskliList(name="work")
        item = add_item(work, "ship", due_date=datetime(2026, 9, 10))

        result = build_agenda([("work", item)], [])

        assert isinstance(result, Group)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderAgenda:
    def test_empty_rows_prints_dim_message(self, capsys):
        render_agenda([], [])

        out = capsys.readouterr().out
        assert "nothing on the agenda." in out

    def test_row_content(self, capsys):
        work = TaskliList(name="work")
        add_item(work, "chores")
        item = add_subtask(work, "1", "ship", due_date=datetime(2026, 9, 10))

        render_agenda([("work", item)], [])

        out = capsys.readouterr().out
        assert "work" in out
        assert "1.1" in out
        assert "ship" in out
        assert "2026-09-10" in out

    def test_display_name_uses_delimiter(self, capsys):
        work = TaskliList(name="work.meetings")
        item = add_item(work, "sync", due_date=datetime(2026, 9, 10))

        render_agenda([("work.meetings", item)], [], delimiter="/")

        out = capsys.readouterr().out
        assert "work/meetings" in out

    def test_description_shows_pilcrow(self, capsys):
        work = TaskliList(name="work")
        item = add_item(
            work,
            "sync",
            due_date=datetime(2026, 9, 10),
            description="agenda notes",
        )

        render_agenda([("work", item)], [])

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "sync" in line)
        assert "¶" in row

    def test_overdue_and_due_today_styled_differently(
        self, recording_console, monkeypatch
    ):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        overdue = add_item(work, "late", due_date=datetime(2026, 9, 6))
        due_today = add_item(work, "today", due_date=datetime(2026, 9, 7))

        render_agenda([("work", overdue), ("work", due_today)], [])

        lines = recording_console.export_text(styles=True).splitlines()
        overdue_line = next(line for line in lines if "2026-09-06" in line)
        due_today_line = next(line for line in lines if "2026-09-07" in line)
        assert "\x1b[31m" in overdue_line
        assert "\x1b[33m" in due_today_line

    def test_priority_column_between_task_and_due(self, capsys):
        work = TaskliList(name="work")
        item = add_item(work, "sync", due_date=datetime(2026, 9, 10))

        render_agenda([("work", item)], [])

        header = next(
            line
            for line in capsys.readouterr().out.splitlines()
            if "Priority" in line
        )
        assert header.index("Task") < header.index("Priority")
        assert header.index("Priority") < header.index("Due")

    def test_rows_show_priority_labels(self, capsys):
        work = TaskliList(name="work")
        urgent = add_item(
            work,
            "urgent",
            priority=Priority.HIGH,
            due_date=datetime(2026, 9, 10),
        )
        chill = add_item(
            work,
            "chill",
            priority=Priority.LOW,
            due_date=datetime(2026, 9, 11),
        )

        render_agenda([("work", urgent), ("work", chill)], [])

        lines = capsys.readouterr().out.splitlines()
        assert "high" in next(line for line in lines if "urgent" in line)
        assert "low" in next(line for line in lines if "chill" in line)

    def test_priority_styled_by_registry_color(self, recording_console):
        work = TaskliList(name="work")
        urgent = add_item(
            work,
            "urgent",
            priority=Priority.HIGH,
            due_date=datetime(2026, 9, 10),
        )
        chill = add_item(
            work,
            "chill",
            priority=Priority.LOW,
            due_date=datetime(2026, 9, 11),
        )

        render_agenda([("work", urgent), ("work", chill)], [])

        lines = recording_console.export_text(styles=True).splitlines()
        urgent_line = next(line for line in lines if "urgent" in line)
        chill_line = next(line for line in lines if "chill" in line)
        assert "\x1b[31mhigh\x1b[0m" in urgent_line
        assert "\x1b[32mlow\x1b[0m" in chill_line

    def test_due_only_prints_bare_table(self, capsys):
        work = TaskliList(name="work")
        item = add_item(
            work,
            "ship",
            priority=Priority.HIGH,
            due_date=datetime(2026, 9, 10),
        )

        render_agenda([("work", item)], [])

        assert capsys.readouterr().out.splitlines() == [
            "┏━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━┓",
            "┃ List ┃ Task      ┃ Priority ┃ Due        ┃",
            "┡━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━┩",
            "│ work │ ☐ 1. ship │ high     │ 2026-09-10 │",
            "└──────┴───────────┴──────────┴────────────┘",
        ]

    def test_planned_only_prints_one_section(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        item = add_item(
            work,
            "ship",
            priority=Priority.HIGH,
            start_date=datetime(2026, 9, 10),
        )

        render_agenda([], [("work", item)])

        assert capsys.readouterr().out.splitlines() == [
            "planned",
            "┏━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━┓",
            "┃ List ┃ Task      ┃ Priority ┃ Start      ┃ Due ┃",
            "┡━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━┩",
            "│ work │ ☐ 1. ship │ high     │ 2026-09-10 │     │",
            "└──────┴───────────┴──────────┴────────────┴─────┘",
        ]

    def test_both_sections_labeled_bold(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        due = add_item(work, "ship", due_date=datetime(2026, 9, 8))
        planned = add_item(work, "later", start_date=datetime(2026, 9, 9))

        render_agenda([("work", due)], [("work", planned)])

        lines = recording_console.export_text(styles=True).splitlines()
        ship = next(i for i, line in enumerate(lines) if "ship" in line)
        later = next(i for i, line in enumerate(lines) if "later" in line)
        assert lines.index("\x1b[1mdue\x1b[0m") < ship
        assert ship < lines.index("\x1b[1mplanned\x1b[0m") < later

    def test_planned_due_date_keeps_style(
        self, recording_console, monkeypatch
    ):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        item = add_item(
            work,
            "ship",
            start_date=datetime(2026, 9, 8),
            due_date=datetime(2026, 9, 7),
        )

        render_agenda([], [("work", item)])

        out = recording_console.export_text(styles=True)
        assert "\x1b[33m2026-09-07\x1b[0m" in out
