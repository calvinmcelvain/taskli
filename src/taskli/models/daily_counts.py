"""The open and overdue counts recorded for each day."""

from datetime import date, timedelta

from pydantic import BaseModel, Field

__all__ = ["DailyCounts", "DayCount"]


class DayCount(BaseModel):
    overdue: int
    open_count: int


class DailyCounts(BaseModel):
    days: dict[date, DayCount] = Field(default_factory=dict)

    def record(self, day: date, overdue: int, open_count: int) -> None:
        """Set a day's counts and drop entries 365 or more days before it."""

        cutoff = day - timedelta(days=365)
        kept = {d: count for d, count in self.days.items() if d > cutoff}
        kept[day] = DayCount(overdue=overdue, open_count=open_count)
        self.days = kept

        return None
