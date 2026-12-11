"""Periods: half-open ranges of UTC dates, and the baseline of earlier periods to compare a period with."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from functools import cached_property

BASELINE_PERIODS = 8
SHORTEST_DAYS, LONGEST_DAYS = 7, 31


@dataclass(frozen=True)
class Period:
    """The days from `start` up to, not including, `end`. Its length is 7 to 31 days."""

    start: date
    end: date

    def __post_init__(self) -> None:
        days = (self.end - self.start).days
        if not SHORTEST_DAYS <= days <= LONGEST_DAYS:
            raise ValueError(f"A period is {SHORTEST_DAYS} to {LONGEST_DAYS} days long; {self} is {days}.")

    def __str__(self) -> str:
        return f"{self.start.isoformat()}..{self.end.isoformat()}"

    @cached_property
    def start_at(self) -> datetime:
        return datetime.combine(self.start, time(), UTC)

    @cached_property
    def end_at(self) -> datetime:
        return datetime.combine(self.end, time(), UTC)

    def contains(self, moment: datetime | None) -> bool:
        return moment is not None and self.start_at <= moment < self.end_at

    def baseline(self) -> list["Period"]:
        """The 8 periods of the same length that end where this one starts, oldest first."""
        length = self.end - self.start
        return [Period(self.start - k * length, self.start - (k - 1) * length) for k in range(BASELINE_PERIODS, 0, -1)]
