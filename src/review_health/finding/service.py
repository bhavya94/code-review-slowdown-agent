"""The finding service: the 13 signals for a period, each judged against its 8 baseline periods."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from review_health.config import DetectorRules
from review_health.finding.detector import judge
from review_health.finding.facts import Fact, fact
from review_health.signals.definitions import SIGNALS, Records, caveats
from review_health.signals.periods import Period
from review_health.store.store import Store

ONE_SECOND = timedelta(seconds=1)  # times are kept to the second; reads end before their end time


class NotCovered(Exception):
    """The store cannot answer: no sync has finished, or the sync does not cover the dates asked for."""

    def __init__(self, message: str, covered_from: datetime | None, synced_through: datetime | None) -> None:
        super().__init__(message)
        self.covered_from = covered_from
        self.synced_through = synced_through


@dataclass(frozen=True)
class SignalFinding:
    signal: str
    fact: Fact
    baseline: list[Fact]
    center: float | None
    score: float | None
    status: str
    direction: str | None


@dataclass(frozen=True)
class Finding:
    repo: str
    period: str
    baseline: list[str]
    synced_through: str
    signals: list[SignalFinding]
    caveats: dict[str, int]
    headline: str | None
    """The unusual signal with the largest |score|, or None."""


class FindingService:
    def __init__(self, store: Store, rules: DetectorRules) -> None:
        self._store = store
        self._rules = rules

    async def finding(self, repo: str, period: Period) -> Finding:
        baseline = period.baseline()
        records, synced_through = await self.records(repo, baseline[0], period)
        entries = []
        for name, signal in SIGNALS.items():
            reading, past = signal(period, records), [signal(earlier, records) for earlier in baseline]
            verdict = judge(reading, past, self._rules)
            facts = [fact(name, earlier, value) for earlier, value in zip(baseline, past, strict=True)]
            entries.append(SignalFinding(name, fact(name, period, reading), facts, verdict.center, verdict.score,
                                         verdict.status, verdict.direction))  # fmt: skip
        unusual = [entry for entry in entries if entry.status == "unusual"]
        headline = max(unusual, key=lambda entry: abs(entry.score or 0)).signal if unusual else None
        return Finding(repo, str(period), [str(earlier) for earlier in baseline], synced_through.isoformat(), entries,
                       caveats(period, records), headline)  # fmt: skip

    async def records(self, repo: str, first: Period, last: Period) -> tuple[Records, datetime]:
        """The records from the start of `first` to the end of `last`, cut at `synced_through`."""
        state = await self._store.read_sync_state(repo)
        if state is None or state.synced_through is None or state.covered_from is None:
            raise NotCovered(f"{repo} has no finished sync. POST to its sync path first.", None, None)
        if state.covered_from > first.start_at or last.end_at > state.synced_through:
            message = f"The store covers {repo} from {state.covered_from} to {state.synced_through}; the request "
            raise NotCovered(message + f"needs {first.start} to {last.end}.", state.covered_from, state.synced_through)
        prs = await self._store.read_pull_requests(repo, first.start_at, last.end_at)
        earliest = min([first.start_at, *(pr.created_at for pr in prs)])
        reviews = await self._store.read_reviews(repo, earliest, state.synced_through + ONE_SECOND)
        # A review in the range may be on a pull request closed before the range: read those too.
        in_range = {review.pr_number for review in reviews if first.start_at <= review.submitted_at < last.end_at}
        prs += await self._store.read_pull_requests_numbered(repo, in_range - {pr.number for pr in prs})
        issues = await self._store.read_issues(repo, first.start_at, last.end_at)
        return Records.cut(prs, reviews, issues, state.synced_through, bool(state.has_issues)), state.synced_through
