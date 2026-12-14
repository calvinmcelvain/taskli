from datetime import date, datetime

from taskli import clock


class TestToday:
    def test_follows_now(self, monkeypatch):
        frozen = datetime(2026, 3, 10, 23, 59)
        monkeypatch.setattr("taskli.clock.now", lambda: frozen)

        assert clock.today() == date(2026, 3, 10)
