"""Periods to offer, so nobody types a date: the last 2 weeks, the last 30 days, and up to two 14-day periods whose
headline signal, the median wait for a first review, is unusual.

The candidates are every 14-day period, one day apart, that ends by the sync and whose 8 baseline periods the store
covers. Newest first, a candidate is suggested when its wait is unusual and it does not overlap one suggested already.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from review_health.config import DetectorRules
from review_health.finding.detector import judge
from review_health.signals.definitions import SIGNALS, Reading, Records
from review_health.signals.periods import Period

WAIT = "median_first_review_wait_hours"  # the headline signal
DAYS = 14
MOST = 2  # suggested periods
WHY = {"up": "first reviews far slower than usual", "down": "first reviews far faster than usual"}
FIXED = {"Last 2 weeks": 14, "Last 30 days": 30}


@dataclass(frozen=True)
class Suggestion:
    period: Period
    label: str
    why: str | None
    suggested: bool


def last_day(synced_through: datetime) -> date:
    """The end of the newest period: the sync's own day, so the period holds every whole day before it."""
    return synced_through.date()


def first_day(covered_from: datetime) -> date:
    """The first whole day that the store covers."""
    whole = covered_from.time() == datetime.min.time()
    return covered_from.date() if whole else covered_from.date() + timedelta(days=1)


def candidates(covered_from: datetime, synced_through: datetime) -> list[Period]:
    """Every 14-day period, newest first, one day apart, whose baseline starts on or after `covered_from`."""
    end, first = last_day(synced_through), first_day(covered_from)
    found = []
    while (period := Period(end - timedelta(days=DAYS), end)).baseline()[0].start >= first:
        found.append(period)
        end -= timedelta(days=1)
    return found


def suggest(periods: list[Period], records: Records, rules: DetectorRules) -> list[Suggestion]:
    """Up to two of `periods`, newest first, whose wait is unusual, no two overlapping. `periods` is newest first."""
    readings: dict[Period, Reading] = {}

    def reading(period: Period) -> Reading:
        if period not in readings:
            readings[period] = SIGNALS[WAIT](period, records)
        return readings[period]

    chosen: list[Suggestion] = []
    for period in periods:
        if len(chosen) == MOST:
            break
        if chosen and period.end > chosen[-1].period.start:
            continue  # overlaps the one suggested last, which is newer
        verdict = judge(reading(period), [reading(earlier) for earlier in period.baseline()], rules)
        if verdict.status == "unusual" and verdict.direction:
            chosen.append(Suggestion(period, label(period), WHY[verdict.direction], suggested=True))
    return chosen


def fixed(covered_from: datetime, synced_through: datetime) -> list[Suggestion]:
    """The last 2 weeks and the last 30 days to the sync, each when the store covers its baseline."""
    end, first = last_day(synced_through), first_day(covered_from)
    periods = {name: Period(end - timedelta(days=days), end) for name, days in FIXED.items()}
    return [Suggestion(period, name, None, suggested=False) for name, period in periods.items()
            if period.baseline()[0].start >= first]  # fmt: skip


def label(period: Period) -> str:
    """Such as `Nov 10 to Nov 24`: the first day and the end day, as the period's dates say."""
    return f"{period.start:%b} {period.start.day} to {period.end:%b} {period.end.day}"
