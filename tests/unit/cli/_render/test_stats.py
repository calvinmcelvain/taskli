from dataclasses import replace
from datetime import date, timedelta

from rich.console import Group

from taskli.cli._render.stats import build_stats, render_stats
from taskli.models.stats import Stats

EMPTY = Stats(
    total=0,
    per_list=[],
    per_tag=[],
    current_streak=0,
    longest_streak=0,
    velocity=0.0,
    late=0,
    overdue=0,
    trend=[],
)


class TestBuildStats:
    def test_returns_group_and_prints_nothing(self, capsys):
        result = build_stats(EMPTY)

        assert isinstance(result, Group)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderStats:
    def test_empty_stats_omit_tables_and_trend(self, capsys):
        render_stats(EMPTY)

        out = capsys.readouterr().out
        assert "completed" in out
        assert "0.0" in out
        assert "List" not in out
        assert "Tag" not in out
        assert "trend" not in out

    def test_summary_pairs_each_label_with_its_value(self, capsys):
        stats = replace(
            EMPTY,
            total=9,
            late=2,
            overdue=3,
            current_streak=1,
            longest_streak=5,
        )

        render_stats(stats)

        out = capsys.readouterr().out
        lines = [" ".join(line.split()) for line in out.splitlines()]
        assert "completed 9" in lines
        assert "completed late 2" in lines
        assert "overdue now 3" in lines
        assert "current streak (days) 1" in lines
        assert "longest streak (days) 5" in lines

    def test_counts_and_trend(self, capsys):
        stats = replace(
            EMPTY,
            total=3,
            per_list=[("work.meetings", 3)],
            per_tag=[("[red]x", 2)],
            velocity=1.25,
            trend=[(date(2026, 3, 10), 0, 9), (date(2026, 3, 11), 4, 9)],
        )

        render_stats(stats, delimiter="/")

        out = capsys.readouterr().out
        assert "1.2" in out
        assert "work/meetings" in out
        assert "[red]x" in out
        assert "trend since 03-10-2026" in out
        assert "▁█" in out

    def test_trend_keeps_the_last_60_days(self, capsys):
        first = date(2026, 1, 1)
        trend = [(first + timedelta(days=n), 1, 1) for n in range(70)]

        render_stats(replace(EMPTY, trend=trend))

        out = capsys.readouterr().out
        assert "trend since 01-11-2026" in out
        assert "█" * 60 in out
        assert "█" * 61 not in out
