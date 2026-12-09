"""Plants: each one changes a period's raw records the way one cause would in the world.

A plant is a pure function: records in, records out, with a seeded random source. It changes the period only, never
its baseline. The 13 signals are then computed again by the same code. A plant that removes reviews makes the wait
longer by itself, because the next review becomes the first one, so it does not also stretch the waits.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime, timedelta
from random import Random
from typing import Any

from review_health.signals.definitions import Records, first_review, opened_in
from review_health.signals.periods import Period
from review_health.signals.splits import kind, reviewer_labels, size_band
from review_health.store.records import PullRequest, Review

PLANTED_BOT = "planted-bot[bot]"
GROUP_OF: dict[str, Callable[[PullRequest], str]] = {"size_band": size_band, "kind": kind}


def none(records: Records, period: Period, rng: Random) -> Records:
    """Nothing changes."""
    return records


def slowdown(records: Records, period: Period, rng: Random, k: float) -> Records:
    """Every first-review wait of the period is multiplied by `k`."""
    return _stretch(records, opened_in(period, records), k)


def group_slowed(records: Records, period: Period, rng: Random, split: str, group: str, k: float) -> Records:
    """The waits of one group only, a size band or a kind, are multiplied by `k`."""
    group_of = GROUP_OF[split]
    return _stretch(records, [pr for pr in opened_in(period, records) if group_of(pr) == group], k)


def reviewer_out(records: Records, period: Period, rng: Random) -> Records:
    """Every review in the period by the reviewer with the most review pairs over the baseline is removed."""
    labels = reviewer_labels([*period.baseline(), period], records)
    top = next((login for login, label in labels.items() if label == "reviewer_a"), None)
    if top is None:
        return records  # nobody reviewed in the window
    kept = [r for r in records.reviews if not (r.reviewer_login == top and period.contains(r.submitted_at))]
    return _with(records, records.pull_requests.values(), kept)


def reviews_dropped(records: Records, period: Period, rng: Random, share: float) -> Records:
    """A random `share` of the period's reviews by people is removed."""
    dropped = set(_drawn(records, period, rng, share))
    return _with(records, records.pull_requests.values(), [r for r in records.reviews if r.review_id not in dropped])


def bots_took_over(records: Records, period: Period, rng: Random, share: float) -> Records:
    """A random `share` of the period's reviews by people becomes reviews by a bot."""
    taken = set(_drawn(records, period, rng, share))
    reviews = [replace(r, reviewer_login=PLANTED_BOT, reviewer_is_person=False) if r.review_id in taken else r
               for r in records.reviews]  # fmt: skip
    return _with(records, records.pull_requests.values(), reviews)


def sample_shrunk(records: Records, period: Period, rng: Random, keep: int) -> Records:
    """Only `keep` of the pull requests that the period's wait counts are kept. The rest go, with their reviews."""
    counted = sorted(pr.number for pr in opened_in(period, records))
    gone = set(counted) - set(rng.sample(counted, min(keep, len(counted))))
    prs = [pr for number, pr in records.pull_requests.items() if number not in gone]
    return _with(records, prs, [r for r in records.reviews if r.pr_number not in gone])


PLANTS: dict[str, Callable[..., Records]] = {plant.__name__: plant for plant in (
    slowdown, reviewer_out, reviews_dropped, bots_took_over, group_slowed, sample_shrunk, none)}  # fmt: skip
CAUSES = {"slowdown": "none", "reviewer_out": "one_reviewer_stepped_back", "reviews_dropped": "less_review_done",
          "bots_took_over": "bots_reviewed_instead", "group_slowed": "one_group_got_slower",
          "sample_shrunk": "sample_too_small", "none": "none"}  # fmt: skip
"""The cause each plant puts into the data. `none` means no cause on the list."""


def plant(name: str, records: Records, period: Period, rng: Random, settings: dict[str, Any]) -> Records:
    return PLANTS[name](records, period, rng, **settings)


def _stretch(records: Records, prs: Iterable[PullRequest], k: float) -> Records:
    """Each pull request's first-review wait times `k`. Its later reviews, merge and close move by the same shift."""
    moved = dict(records.pull_requests)
    shifts: dict[int, tuple[datetime, timedelta]] = {}
    for pr in prs:
        first = first_review(pr, records)
        if first is None or pr.opened_for_review_at is None:
            continue  # no wait to stretch
        shifts[pr.number] = first, (first - pr.opened_for_review_at) * (k - 1)
        moved[pr.number] = replace(pr, merged_at=_later(pr.merged_at, *shifts[pr.number]),
                                   closed_at=_later(pr.closed_at, *shifts[pr.number]))  # fmt: skip
    reviews = []
    for review in records.reviews:
        if review.pr_number in shifts and review.submitted_at >= shifts[review.pr_number][0]:
            review = replace(review, submitted_at=review.submitted_at + shifts[review.pr_number][1])
        reviews.append(review)
    return _with(records, moved.values(), reviews)


def _later(moment: datetime | None, first: datetime, shift: timedelta) -> datetime | None:
    """A merge or close at or after the first review moves by the shift, so the order of events holds."""
    return moment + shift if moment is not None and moment >= first else moment


def _drawn(records: Records, period: Period, rng: Random, share: float) -> list[str]:
    """A seeded draw of `share` of the period's reviews by people, by review ID."""
    people = [r.review_id for r in records.reviews if r.reviewer_is_person and period.contains(r.submitted_at)]
    return rng.sample(people, round(share * len(people)))


def _with(records: Records, prs: Iterable[PullRequest], reviews: Iterable[Review]) -> Records:
    """The records with these pull requests and reviews, in the store's order."""
    kept = sorted(reviews, key=lambda review: (review.submitted_at, review.review_id))
    by_pr: dict[int, list[Review]] = defaultdict(list)
    for review in kept:
        by_pr[review.pr_number].append(review)
    return replace(records, pull_requests={pr.number: pr for pr in prs}, reviews=kept, reviews_by_pr=dict(by_pr))
