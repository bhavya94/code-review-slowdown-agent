"""The finding service: the 13 signals for a period, each judged against its 8 baseline periods."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from review_health.config import DetectorRules
from review_health.finding.breakdown import breakdown
from review_health.finding.detector import judge
from review_health.finding.facts import Fact, JudgedFact, fact
from review_health.finding.suggestions import Suggestion, candidates, fixed, suggest
from review_health.signals.definitions import SIGNALS, Records, caveats, first_review, hours, opened_in
from review_health.signals.periods import Period
from review_health.store.records import to_text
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


@dataclass(frozen=True)
class PullRequestRow:
    """One eligible pull request that opened for review in a period. It holds no login."""

    number: int
    state: str
    created_at: datetime
    opened_for_review_at: datetime | None
    merged_at: datetime | None
    closed_at: datetime | None
    size: int
    changed_files: int
    first_review_wait_hours: float | None
    review_to_merge_hours: float | None
    docs_only: bool
    touches_tests: bool


def _hours(start: datetime | None, end: datetime | None) -> float | None:
    return round(hours(start, end), 2) if start and end else None


def _more_history(repo: str, first: Period) -> str:
    """What to do when the request starts before the store's history: the days that a first sync today needs."""
    days = (datetime.now(UTC) - first.start_at).days + 1
    return (f" A first sync today needs {days} days of history to reach {first.start}, and a later sync keeps the "
            f"start that the first one set. So sync into a new store: `review-health --database <new file> sync "
            f"{repo} --history-days {days}`, or set `history_days` in the TOML file.")  # fmt: skip


def judge_period(
    repo: str, period: Period, records: Records, synced_through: datetime, rules: DetectorRules
) -> Finding:
    """The finding from records already read: each signal judged against its baseline. Pure, so the bench can judge
    planted records with the same code."""
    baseline = period.baseline()
    entries = []
    for name, signal in SIGNALS.items():
        reading, past = signal(period, records), [signal(earlier, records) for earlier in baseline]
        verdict = judge(reading, past, rules)
        facts = [fact(name, earlier, value) for earlier, value in zip(baseline, past, strict=True)]
        entries.append(SignalFinding(name, fact(name, period, reading), facts, verdict.center, verdict.score,
                                     verdict.status, verdict.direction))  # fmt: skip
    unusual = [entry for entry in entries if entry.status == "unusual"]
    headline = max(unusual, key=lambda entry: abs(entry.score or 0)).signal if unusual else None
    return Finding(repo, str(period), [str(earlier) for earlier in baseline], to_text(synced_through), entries,
                   caveats(period, records), headline)  # fmt: skip


class FindingService:
    def __init__(self, store: Store, rules: DetectorRules) -> None:
        self._store = store
        self._rules = rules

    async def finding(self, repo: str, period: Period) -> Finding:
        records, synced_through = await self.records(repo, period.baseline()[0], period)
        return judge_period(repo, period, records, synced_through, self._rules)

    async def breakdown(self, repo: str, period: Period, signal: str, split: str) -> list[JudgedFact]:
        """`signal` cut by `split`: per group, its judged fact and its judged share. See `breakdown.py`."""
        records, _ = await self.records(repo, period.baseline()[0], period)
        return breakdown(signal, split, period, records, self._rules)

    async def pull_requests(self, repo: str, period: Period) -> list[PullRequestRow]:
        records, _ = await self.records(repo, period, period)
        rows = []
        for pr in sorted(opened_in(period, records), key=lambda pr: pr.number):
            first = first_review(pr, records)
            rows.append(PullRequestRow(pr.number, pr.state, pr.created_at, pr.opened_for_review_at, pr.merged_at,
                                       pr.closed_at, pr.additions + pr.deletions, pr.changed_files,
                                       _hours(pr.opened_for_review_at, first), _hours(first, pr.merged_at),
                                       pr.docs_only, pr.touches_tests))  # fmt: skip
        return rows

    async def suggestions(self, repo: str) -> list[Suggestion]:
        """Periods to offer: up to two whose wait is unusual, newest first, then the last 2 weeks and 30 days."""
        covered_from, synced_through, _ = await self._finished(repo)
        periods = candidates(covered_from, synced_through)
        found: list[Suggestion] = []
        if periods:
            records, _ = await self.records(repo, periods[-1].baseline()[0], periods[0])
            found = suggest(periods, records, self._rules)
        taken = {entry.period for entry in found}
        return found + [entry for entry in fixed(covered_from, synced_through) if entry.period not in taken]

    async def _finished(self, repo: str) -> tuple[datetime, datetime, bool]:
        """The finished sync's `covered_from`, `synced_through` and `has_issues`."""
        state = await self._store.read_sync_state(repo)
        if state is None or state.synced_through is None or state.covered_from is None:
            raise NotCovered(f"{repo} has no finished sync. POST to its sync path first.", None, None)
        return state.covered_from, state.synced_through, bool(state.has_issues)

    async def records(self, repo: str, first: Period, last: Period) -> tuple[Records, datetime]:
        """The records from the start of `first` to the end of `last`, cut at `synced_through`."""
        covered_from, synced_through, has_issues = await self._finished(repo)
        if covered_from > first.start_at or last.end_at > synced_through:
            covered = f"from {to_text(covered_from)} to {to_text(synced_through)}"
            message = f"The store covers {repo} {covered}; the request needs {first.start} to {last.end}."
            if covered_from > first.start_at:
                message += _more_history(repo, first)
            raise NotCovered(message, covered_from, synced_through)
        prs = await self._store.read_pull_requests(repo, first.start_at, last.end_at)
        earliest = min([first.start_at, *(pr.created_at for pr in prs)])
        reviews = await self._store.read_reviews(repo, earliest, synced_through + ONE_SECOND)
        # A review in the range may be on a pull request closed before the range: read those too.
        in_range = {review.pr_number for review in reviews if first.start_at <= review.submitted_at < last.end_at}
        prs += await self._store.read_pull_requests_numbered(repo, in_range - {pr.number for pr in prs})
        issues = await self._store.read_issues(repo, first.start_at, last.end_at)
        return Records.cut(prs, reviews, issues, synced_through, has_issues), synced_through
