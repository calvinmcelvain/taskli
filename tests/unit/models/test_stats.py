from datetime import date, datetime

import pytest

from taskli.models.attributes import Status
from taskli.models.daily_counts import DailyCounts
from taskli.models.items import TaskliItem
from taskli.models.stats import (
    build_stats,
    by_day,
    count_open_overdue,
    done_between,
    sparkline,
)
from utils import freeze_today


def build_item(text="a", done_on=None, **attrs):
    if done_on is not None:
        attrs = {"status": Status.DONE, "completed_at": done_on, **attrs}

    return TaskliItem(
        id="1", text=text, created_at=datetime(2026, 1, 1), **attrs
    )


def build_rows(*days):
    return [
        ("work", build_item(done_on=datetime(2026, 3, day, 12)), False)
        for day in days
    ]


class TestDoneBetween:
    def test_keeps_the_window_newest_first(self):
        rows = build_rows(3, 4, 10, 7, 11)

        result = done_between(rows, date(2026, 3, 4), date(2026, 3, 10))

        assert [row[1].completed_at.day for row in result] == [10, 7, 4]

    def test_skips_items_without_a_completion_time(self):
        rows = [
            ("work", build_item(status=Status.DONE), False),
            ("work", build_item(), True),
        ]

        result = done_between(rows, date(2026, 3, 4), date(2026, 3, 10))

        assert result == []


class TestByDay:
    def test_groups_by_day_in_order(self):
        rows = build_rows(10, 10, 7)

        result = by_day(rows)

        assert result == [
            (date(2026, 3, 10), rows[:2]),
            (date(2026, 3, 7), rows[2:]),
        ]


class TestCountOpenOverdue:
    def test_counts_overdue_only_among_started(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        late = build_item(due_date=datetime(2026, 3, 9))
        due_today = build_item(due_date=datetime(2026, 3, 10))
        done = build_item(
            done_on=datetime(2026, 3, 9), due_date=datetime(2026, 3, 1)
        )
        unstarted = build_item(due_date=datetime(2026, 3, 1))

        result = count_open_overdue(
            [late, due_today, done, unstarted], [late, due_today, done]
        )

        assert result == (1, 3)


class TestBuildStats:
    def build(self, rows, history=None):
        return build_stats(
            rows,
            history or DailyCounts(),
            start=date(2026, 3, 4),
            today=date(2026, 3, 10),
            overdue=2,
        )

    def test_counts_the_window(self):
        done_on = datetime(2026, 3, 9, 12)
        rows = [
            (
                "work",
                build_item(
                    done_on=done_on,
                    tags=["b", "c"],
                    due_date=datetime(2026, 3, 8),
                ),
                False,
            ),
            (
                "home",
                build_item(
                    done_on=done_on,
                    tags=["c"],
                    due_date=datetime(2026, 3, 9),
                ),
                True,
            ),
            ("home", build_item(done_on=done_on, tags=["a"]), False),
            ("old", build_item(done_on=datetime(2026, 3, 1)), False),
        ]

        stats = self.build(rows)

        assert stats.total == 3
        assert stats.per_list == [("home", 2), ("work", 1)]
        assert stats.per_tag == [("c", 2), ("a", 1), ("b", 1)]
        assert stats.velocity == 3.0
        assert stats.late == 1
        assert stats.overdue == 2

    @pytest.mark.parametrize(
        ("days", "current", "longest"),
        [
            ((8, 9, 10), 3, 3),
            ((1, 2, 3, 4, 9), 1, 4),
            ((7, 8), 0, 2),
            ((), 0, 0),
        ],
        ids=["through-today", "through-yesterday", "broken", "nothing-done"],
    )
    def test_streaks_use_every_row(self, days, current, longest):
        stats = self.build(build_rows(*days))

        assert stats.current_streak == current
        assert stats.longest_streak == longest

    def test_trend_carries_an_earlier_entry_forward(self):
        history = DailyCounts()
        history.record(date(2026, 3, 1), 1, 5)
        history.record(date(2026, 3, 9), 2, 6)

        stats = self.build([], history)

        assert len(stats.trend) == 7
        assert stats.trend[0] == (date(2026, 3, 4), 1, 5)
        assert stats.trend[-2:] == [
            (date(2026, 3, 9), 2, 6),
            (date(2026, 3, 10), 2, 6),
        ]

    def test_trend_omits_days_before_the_first_entry(self):
        history = DailyCounts()
        history.record(date(2026, 3, 9), 2, 6)

        stats = self.build([], history)

        assert [day for day, _, _ in stats.trend] == [
            date(2026, 3, 9),
            date(2026, 3, 10),
        ]


class TestSparkline:
    @pytest.mark.parametrize(
        ("values", "expected"),
        [([], ""), ([0, 0], "▁▁"), ([0, 7, 3], "▁█▄")],
        ids=["empty", "all-zero", "scaled"],
    )
    def test_draws(self, values, expected):
        assert sparkline(values) == expected
