from datetime import date, datetime, timedelta

import pytest
from rich.panel import Panel

from taskli.cli._render.details import build_item_details, render_item_details
from taskli.models.attributes import Priority
from taskli.models.lists import TaskliList
from utils import add_item, add_subtask, freeze_today


class TestBuildItemDetails:
    def test_returns_panel_and_prints_nothing(self, capsys):
        work = TaskliList(name="work")
        add_item(work, "ship")

        result = build_item_details(work, work.items[0])

        assert isinstance(result, Panel)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderItemDetails:
    def test_panel_shows_text_title_and_tags(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship the release", tags=["urgent", "api"])

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "ship the release" in out
        assert "work / 1" in out
        assert "urgent, api" in out

    def test_title_uses_delimiter(self, recording_console):
        work = TaskliList(name="work.releases")
        add_item(work, "ship")

        render_item_details(work, work.items[0], delimiter="/")

        assert "work/releases / 1" in recording_console.export_text()

    def test_description_block_rendered(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship", description="line one\nline two")

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "description" in out
        assert "line one" in out
        assert "line two" in out

    def test_description_absent_without_description(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship")

        render_item_details(work, work.items[0])

        assert "description" not in recording_console.export_text()

    def test_subtask_block_lists_children(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "first child")
        add_subtask(work, "1", "second child")

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "subtasks" in out
        assert "first child" in out
        assert "1.1." in out
        assert "☐" in out

    def test_subtask_block_absent_without_children(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "lonely")

        render_item_details(work, work.items[0])

        assert "subtasks" not in recording_console.export_text()

    def test_priority_value_carries_color_span(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship", priority=Priority.HIGH)

        render_item_details(work, work.items[0])

        lines = recording_console.export_text(styles=True).splitlines()
        row = next(line for line in lines if "high" in line)
        assert "\x1b[31mhigh\x1b[0m" in row

    @pytest.mark.parametrize(
        ("offset", "hint"),
        [
            (0, "today"),
            (1, "tomorrow"),
            (-1, "yesterday"),
            (3, "in 3 days"),
            (-3, "3 days ago"),
        ],
        ids=["today", "tomorrow", "yesterday", "future", "past"],
    )
    def test_due_row_relative_hint(
        self, recording_console, monkeypatch, offset, hint
    ):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        due = datetime(2026, 9, 7) + timedelta(days=offset)
        add_item(work, "ship", due_date=due)

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert due.date().isoformat() in out
        assert hint in out

    def test_start_row_before_due(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        work = TaskliList(name="work")
        add_item(
            work,
            "ship",
            start_date=datetime(2026, 12, 20),
            due_date=datetime(2026, 12, 23),
        )

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "2026-12-20 (in 7 days)" in out
        assert out.index("start ") < out.index("due ")

    def test_start_row_shown_when_done(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        work = TaskliList(name="work")
        add_item(work, "ship", start_date=datetime(2026, 12, 12))
        work.get_item("1").mark_done()

        render_item_details(work, work.items[0])

        assert "2026-12-12 (yesterday)" in recording_console.export_text()

    def test_start_row_absent_without_start_date(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship")

        render_item_details(work, work.items[0])

        assert "start" not in recording_console.export_text()

    def test_repeats_row_after_due(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        work = TaskliList(name="work")
        add_item(
            work,
            "ship",
            due_date=datetime(2026, 12, 23),
            recurrence="week",
        )

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "every week" in out
        assert out.index("due ") < out.index("repeats ")

    def test_repeats_row_absent_without_rule(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship")

        render_item_details(work, work.items[0])

        assert "repeats" not in recording_console.export_text()

    def test_done_item_header_struck(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "done deal")
        work.get_item("1").mark_done()

        render_item_details(work, work.items[0])

        lines = recording_console.export_text(styles=True).splitlines()
        header_line = next(line for line in lines if "done deal" in line)
        assert "\x1b[1;9m" in header_line
