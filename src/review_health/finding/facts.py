"""Facts: every number that leaves the service, each with a stable ID that a report can cite."""

from dataclasses import dataclass

from review_health.finding.detector import Verdict
from review_health.signals.definitions import Reading
from review_health.signals.periods import Period


@dataclass(frozen=True)
class Fact:
    id: str
    value: float | None
    unit: str
    n: int


@dataclass(frozen=True)
class JudgedFact(Fact):
    """A fact with the detector's view of it: its baseline's center, its score, its status and its direction.

    A fact for one pull request has no baseline, so it stays a plain `Fact`.
    """

    center: float | None
    score: float | None
    status: str
    direction: str | None


def fact_id(signal: str, period: Period, split: str = "all", group: str = "all") -> str:
    """`{signal}/{split}:{group}/{from}..{to}`. The same question always gives the same ID."""
    return f"{signal}/{split}:{group}/{period}"


def fact(signal: str, period: Period, reading: Reading, split: str = "all", group: str = "all") -> Fact:
    value = None if reading.value is None else round(reading.value, 4)
    return Fact(fact_id(signal, period, split, group), value, reading.unit, reading.n)


def judged(plain: Fact, verdict: Verdict) -> JudgedFact:
    return JudgedFact(plain.id, plain.value, plain.unit, plain.n, verdict.center, verdict.score, verdict.status,
                      verdict.direction)  # fmt: skip
