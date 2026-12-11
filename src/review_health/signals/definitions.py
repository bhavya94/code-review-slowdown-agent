"""The signals. Each one is a pure function of a period and a repository's records. None does I/O.

Counts belong to the period of their own event. This module holds the counts and shares; the durations follow.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Self

from review_health.signals.periods import Period
from review_health.store.records import Issue, PullRequest, Review

Key = int | str | tuple[str, int]  # a pull request or issue number, a reviewer or review id, or a review pair


@dataclass(frozen=True)
class Reading:
    """One signal in one period: a value or None, the sample size `n`, and a unit.

    `members` names what was counted, so the recount can name what differs. It never leaves the service.
    """

    value: float | None
    n: int
    unit: str
    status: str = "ok"  # or "not_available"
    members: frozenset[Key] = frozenset()


@dataclass(frozen=True)
class Records:
    """One repository's records as the signals read them. Every event after `synced_through` is left out."""

    pull_requests: dict[int, PullRequest]
    reviews: list[Review]
    reviews_by_pr: dict[int, list[Review]]
    issues: list[Issue]
    has_issues: bool

    @classmethod
    def cut(
        cls,
        pull_requests: Iterable[PullRequest],
        reviews: Iterable[Review],
        issues: Iterable[Issue],
        synced_through: datetime,
        has_issues: bool,
    ) -> Self:
        def until(moment: datetime | None) -> datetime | None:
            return moment if moment is not None and moment <= synced_through else None

        prs = {
            pr.number: replace(
                pr,
                opened_for_review_at=until(pr.opened_for_review_at),
                merged_at=until(pr.merged_at),
                closed_at=until(pr.closed_at),
            )
            for pr in pull_requests
        }
        kept = sorted((review for review in reviews if review.submitted_at <= synced_through), key=_submitted)
        by_pr: dict[int, list[Review]] = defaultdict(list)
        for review in kept:
            by_pr[review.pr_number].append(review)
        kept_issues = [replace(issue, closed_at=until(issue.closed_at)) for issue in issues]
        kept_issues = [issue for issue in kept_issues if issue.created_at <= synced_through]
        return cls(prs, kept, dict(by_pr), kept_issues, has_issues)


def _submitted(review: Review) -> datetime:
    return review.submitted_at


def eligible(pr: PullRequest) -> bool:
    """By a person, not a draft now, and opened for review."""
    return pr.author_is_person and not pr.is_draft and pr.opened_for_review_at is not None


def by_another_person(review: Review, pr: PullRequest) -> bool:
    return review.reviewer_is_person and review.reviewer_login != pr.author_login


def opened_in(period: Period, records: Records) -> list[PullRequest]:
    return [pr for pr in records.pull_requests.values() if eligible(pr) and period.contains(pr.opened_for_review_at)]


def merged_in(period: Period, records: Records) -> list[PullRequest]:
    return [pr for pr in records.pull_requests.values() if eligible(pr) and period.contains(pr.merged_at)]


def pairs_in(period: Period, records: Records) -> set[tuple[str, int]]:
    """Distinct (reviewer, pull request) pairs among other people's reviews submitted in the period."""
    pairs = set()
    for review in records.reviews:
        pr = records.pull_requests.get(review.pr_number)
        if pr and period.contains(review.submitted_at) and by_another_person(review, pr):
            pairs.add((review.reviewer_login or "", review.pr_number))
    return pairs


def _count(members: set[int] | set[str] | set[tuple[str, int]]) -> Reading:
    return Reading(len(members), len(members), "count", members=frozenset(members))


def _share(part: Iterable[Key], whole: int) -> Reading:
    members = frozenset(part)
    return Reading(len(members) / whole if whole else None, whole, "share", members=members)


def prs_opened(period: Period, records: Records) -> Reading:
    return _count({pr.number for pr in opened_in(period, records)})


def prs_merged(period: Period, records: Records) -> Reading:
    return _count({pr.number for pr in merged_in(period, records)})


def reviews_done(period: Period, records: Records) -> Reading:
    return _count(pairs_in(period, records))


def active_reviewers(period: Period, records: Records) -> Reading:
    return _count({reviewer for reviewer, _ in pairs_in(period, records)})


def top_two_review_share(period: Period, records: Records) -> Reading:
    pairs = pairs_in(period, records)
    busiest = {reviewer for reviewer, _ in Counter(reviewer for reviewer, _ in pairs).most_common(2)}
    return _share({pair for pair in pairs if pair[0] in busiest}, len(pairs))


def bot_review_share(period: Period, records: Records) -> Reading:
    events = [review for review in records.reviews if period.contains(review.submitted_at)]
    return _share({review.review_id for review in events if not review.reviewer_is_person}, len(events))


def issues_opened(period: Period, records: Records) -> Reading:
    if not records.has_issues:
        return Reading(None, 0, "count", "not_available")
    return _count(
        {issue.number for issue in records.issues if issue.author_is_person and period.contains(issue.created_at)}
    )


def issues_closed(period: Period, records: Records) -> Reading:
    if not records.has_issues:
        return Reading(None, 0, "count", "not_available")
    return _count(
        {issue.number for issue in records.issues if issue.author_is_person and period.contains(issue.closed_at)}
    )


SIGNALS: dict[str, Callable[[Period, Records], Reading]] = {
    signal.__name__: signal
    for signal in (
        prs_opened,
        prs_merged,
        reviews_done,
        active_reviewers,
        top_two_review_share,
        bot_review_share,
        issues_opened,
        issues_closed,
    )
}
