from datetime import date, datetime

from taskli.commands.config import set_config
from taskli.commands.stats import done_log, done_report, stats
from taskli.commands.status import batch_actions
from taskli.models.daily_counts import DailyCounts
from taskli.storage.daily_counts import (
    daily_counts_file_path,
    save_daily_counts,
)
from taskli.storage.lists import save_list
from utils import add_item, add_subtask, create_list, freeze_today


def texts(rows):
    return [(name, item.text, trashed) for name, item, trashed in rows]


class TestDoneLog:
    def test_collects_lists_and_trash(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 11))
        work = create_list(taskli_env, "work")
        add_item(work, "later", start_date=datetime(2026, 4, 1))
        add_item(work, "parent", item_id="2")
        add_subtask(work, "2", "child")
        save_list(taskli_env, work)
        batch_actions("work", done=["1", "2.1"])
        batch_actions("work", remove=["2"])

        rows = done_log(None)

        assert texts(rows) == [
            ("work", "later", False),
            ("work", "child", True),
        ]

    def test_window_defaults_to_config(self, taskli_env, monkeypatch):
        work = create_list(taskli_env, "work")
        add_item(work, "old")
        add_item(work, "new")
        save_list(taskli_env, work)
        freeze_today(monkeypatch, date(2026, 3, 1))
        batch_actions("work", done=["1"])
        freeze_today(monkeypatch, date(2026, 3, 11))
        batch_actions("work", done=["2"])

        by_week = done_log(None)
        set_config("log_window", "month")
        by_month = done_log(None)

        assert [item.text for _, item, _ in by_week] == ["new"]
        assert [item.text for _, item, _ in by_month] == ["new", "old"]
        assert [item.text for _, item, _ in done_log("today")] == ["new"]

    def test_keeps_expired_trash(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 1))
        set_config("trash_retention_days", "1")
        work = create_list(taskli_env, "work")
        add_item(work, "gone")
        save_list(taskli_env, work)
        batch_actions("work", done=["1"])
        batch_actions("work", remove=["1"])
        freeze_today(monkeypatch, date(2026, 3, 11))
        before = (taskli_env / ".trash.json").read_bytes()

        rows = done_log("month")

        assert texts(rows) == [("work", "gone", True)]
        assert (taskli_env / ".trash.json").read_bytes() == before


class TestStats:
    def test_summarizes_lists_and_history(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 11))
        work = create_list(taskli_env, "work")
        add_item(work, "done")
        add_item(work, "late", due_date=datetime(2026, 3, 9))
        save_list(taskli_env, work)
        batch_actions("work", done=["1"])
        history = DailyCounts()
        history.record(date(2026, 3, 10), 4, 5)
        history.record(date(2026, 3, 11), 7, 8)
        save_daily_counts(taskli_env, history)

        result = stats("2")

        assert result.total == 1
        assert result.per_list == [("work", 1)]
        assert result.overdue == 1
        assert result.trend == [
            (date(2026, 3, 10), 4, 5),
            (date(2026, 3, 11), 1, 1),
        ]

    def test_counts_today_without_an_entry(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 11))
        work = create_list(taskli_env, "work")
        add_item(work, "late", due_date=datetime(2026, 3, 9))
        save_list(taskli_env, work)
        history = DailyCounts()
        history.record(date(2026, 3, 10), 4, 5)
        save_daily_counts(taskli_env, history)
        before = daily_counts_file_path(taskli_env).read_bytes()

        result = stats("2")

        assert result.trend[-1] == (date(2026, 3, 11), 1, 1)
        assert daily_counts_file_path(taskli_env).read_bytes() == before

    def test_unloadable_list_keeps_recorded_counts(
        self, taskli_env, monkeypatch
    ):
        freeze_today(monkeypatch, date(2026, 3, 11))
        create_list(taskli_env, "work")
        (taskli_env / "broken.json").write_text("not json")
        history = DailyCounts()
        history.record(date(2026, 3, 11), 4, 5)
        save_daily_counts(taskli_env, history)

        result = stats("1")

        assert result.trend == [(date(2026, 3, 11), 4, 5)]

    def test_writes_nothing(self, taskli_env):
        create_list(taskli_env, "work")
        before = sorted(path.name for path in taskli_env.iterdir())

        stats(None)

        assert not daily_counts_file_path(taskli_env).exists()
        assert sorted(path.name for path in taskli_env.iterdir()) == sorted(
            [*before, ".taskli.json"]
        )


class TestDoneReport:
    def test_matches_the_log_and_stats(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 11))
        set_config("sublist_delimiter", "/")
        work = create_list(taskli_env, "work")
        add_item(work, "done")
        save_list(taskli_env, work)
        batch_actions("work", done=["1"])

        report = done_report(None)

        assert texts(report.rows) == texts(done_log(None))
        assert report.stats == stats(None)
        assert report.delimiter == "/"
