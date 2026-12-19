from datetime import date, timedelta

from taskli.models.daily_counts import DailyCounts


class TestDailyCounts:
    def test_record_replaces_the_day(self):
        counts = DailyCounts()
        counts.record(date(2026, 3, 10), 1, 4)

        counts.record(date(2026, 3, 10), 2, 5)

        assert len(counts.days) == 1
        assert counts.days[date(2026, 3, 10)].overdue == 2
        assert counts.days[date(2026, 3, 10)].open_count == 5

    def test_record_drops_entries_a_year_old(self):
        today = date(2026, 3, 10)
        counts = DailyCounts()
        counts.record(today - timedelta(days=365), 0, 1)
        counts.record(today - timedelta(days=364), 0, 2)

        counts.record(today, 0, 3)

        assert list(counts.days) == [today - timedelta(days=364), today]

    def test_survives_a_json_round_trip(self):
        counts = DailyCounts()
        counts.record(date(2026, 3, 10), 1, 4)

        loaded = DailyCounts.model_validate(counts.model_dump(mode="json"))

        assert loaded.days[date(2026, 3, 10)].open_count == 4
