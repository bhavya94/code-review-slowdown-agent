"""Facts: every number that leaves the service, each with a stable ID that a report can cite."""

from dataclasses import dataclass

from review_health.signals.definitions import Reading
from review_health.signals.periods import Period


@dataclass(frozen=True)
class Fact:
    id: str
    value: float | None
    unit: str
    n: int


def fact_id(signal: str, period: Period, split: str = "all", group: str = "all") -> str:
    """`{signal}/{split}:{group}/{from}..{to}`. The same question always gives the same ID."""
    return f"{signal}/{split}:{group}/{period}"


def fact(signal: str, period: Period, reading: Reading) -> Fact:
    value = None if reading.value is None else round(reading.value, 4)
    return Fact(fact_id(signal, period), value, reading.unit, reading.n)
