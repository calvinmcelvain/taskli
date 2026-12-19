import json
from datetime import date

import pytest

from taskli.exceptions import CorruptedDailyCountsFileError
from taskli.models.daily_counts import DailyCounts, DayCount
from taskli.storage.daily_counts import (
    daily_counts_file_path,
    load_daily_counts,
    save_daily_counts,
)


class TestDailyCountsFilePath:
    def test_is_the_hidden_json_file(self, taskli_env):
        path = daily_counts_file_path(taskli_env)

        assert path == taskli_env / ".daily-counts.json"


class TestLoadDailyCounts:
    def test_missing_file_gives_empty_and_writes_nothing(self, taskli_env):
        counts = load_daily_counts(taskli_env)

        assert counts.days == {}
        assert not daily_counts_file_path(taskli_env).exists()

    def test_round_trip(self, taskli_env):
        day = date(2026, 3, 1)
        counts = DailyCounts(days={day: DayCount(overdue=2, open_count=5)})
        save_daily_counts(taskli_env, counts)

        loaded = load_daily_counts(taskli_env)

        assert loaded.days[day].overdue == 2
        assert loaded.days[day].open_count == 5

    def test_save_stamps_the_version(self, taskli_env):
        save_daily_counts(taskli_env, DailyCounts())

        raw = json.loads(daily_counts_file_path(taskli_env).read_text())
        assert raw == {"days": {}, "version": 1}

    @pytest.mark.parametrize(
        "text",
        [
            "not valid json",
            "[]",
            '{"version": 1, "days": []}',
            '{"version": 1, "days": {"today": {}}}',
            '{"version": 1, "days": {"2026-03-01": {"overdue": 1}}}',
        ],
        ids=["corrupt", "list", "days-list", "bad-day", "missing-count"],
    )
    def test_corrupt_raises(self, taskli_env, text):
        daily_counts_file_path(taskli_env).write_text(text)

        with pytest.raises(CorruptedDailyCountsFileError):
            load_daily_counts(taskli_env)
