"""The hand-worked case: a tiny repository, two periods, and each of the 13 signals worked out by hand.

The period under test, P, is the week of 9 November 2026: [Nov 9, Nov 16). The week before it is E. The last sync
started on Nov 18 at 00:00, so nothing after that counts. All times are UTC.
"""

from datetime import UTC, date, datetime

import pytest

from review_health.signals.definitions import SIGNALS, Records, caveats
from review_health.signals.periods import Period
from review_health.store.records import Issue, PullRequest, Review

REPO = "nordlys-labs/tide"
P = Period(date(2026, 11, 9), date(2026, 11, 16))
E = Period(date(2026, 11, 2), date(2026, 11, 9))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def pr(
    number: int,
    author: str,
    opened: datetime | None,
    created: datetime | None = None,
    merged: datetime | None = None,
    size: tuple[int, int] = (10, 2),
    draft: bool = False,
    person: bool = True,
) -> PullRequest:
    created = created or opened
    assert created is not None
    state, (additions, deletions) = ("MERGED" if merged else "OPEN"), size
    return PullRequest(
        REPO,
        number,
        author,
        person,
        draft,
        state,
        created,
        opened,
        merged,
        merged,
        created,
        additions,
        deletions,
        1,
        docs_only=False,
        touches_tests=False,
    )


def review(number: int, reviewer: str, submitted: datetime, person: bool = True) -> Review:
    return Review(REPO, f"PRR_{number}_{reviewer}_{submitted:%d%H%M}", number, reviewer, person, "COMMENTED", submitted)


SYNCED_THROUGH = at(18, 0)
PULL_REQUESTS = [
    pr(101, "ana-lima", at(3, 9), merged=at(4, 9)),  # in E: reviewed by ben-osei after 6 h, merged after 24 h
    pr(102, "chen-wu", at(10, 9), merged=at(11, 9), size=(40, 10)),
    pr(103, "ana-lima", at(10, 8), created=at(9, 8), size=(120, 30)),  # opened as a draft; ready on Nov 10 at 08:00
    pr(104, "renovate", at(10, 6), merged=at(10, 7), person=False),  # a bot's pull request: never eligible
    pr(105, "ben-osei", at(11, 10), merged=at(11, 12), size=(3, 1)),  # merged with only its author's own review
    pr(106, "chen-wu", None, created=at(12, 9), draft=True),  # a draft now: never eligible
    pr(107, "ana-lima", at(13, 9), size=(8, 2)),  # its first review comes after P ends
    pr(108, "chen-wu", at(14, 10), size=(25, 5)),  # its only review comes after the sync: it still waits
]
REVIEWS = [
    review(101, "ben-osei", at(3, 15)),
    review(102, "ben-osei", at(10, 13)),
    review(102, "ben-osei", at(10, 14)),  # same reviewer, same pull request: one pair
    review(102, "ana-lima", at(10, 15)),
    review(103, "chen-wu", at(12, 8)),
    review(104, "chen-wu", at(10, 6, 30)),  # on a bot's pull request: still a pair
    review(105, "ben-osei", at(11, 11)),  # a self-review: not another person's
    review(107, "coderabbitai", at(13, 9, 5), person=False),  # a bot's review
    review(107, "ben-osei", at(16, 9)),  # after P ends, before the sync
    review(108, "ana-lima", at(18, 10)),  # after the sync: left out
]
ISSUES = [
    Issue(REPO, 201, True, at(10, 8), None, at(10, 8), None),
    Issue(REPO, 202, False, at(11, 8), None, at(11, 8), None),  # by a bot
    Issue(REPO, 203, True, at(3, 8), at(12, 8), at(12, 8), "COMPLETED"),
    Issue(REPO, 204, True, at(14, 8), at(17, 8), at(17, 8), "COMPLETED"),  # closed after P
]


def readings(period: Period, has_issues: bool = True) -> dict[str, tuple[float | None, int]]:
    records = Records.cut(PULL_REQUESTS, REVIEWS, ISSUES, SYNCED_THROUGH, has_issues)
    return {
        name: (reading.value, reading.n) for name, signal in SIGNALS.items() for reading in [signal(period, records)]
    }


def test_the_hand_worked_period() -> None:
    assert readings(P) == {
        # Eligible and opened in P: 102, 103, 105, 107, 108. Not 104 (a bot) or 106 (a draft).
        "prs_opened": (5, 5),
        # Eligible and merged in P: 102 and 105. 104 merged too, but a bot wrote it.
        "prs_merged": (2, 2),
        # 102: Nov 10 09:00 to Nov 11 09:00 is 24 h. 105: 10:00 to 12:00 is 2 h. Median of 2 and 24.
        "median_time_to_merge_hours": (13.0, 2),
        # 102: 4 h (ben-osei at 13:00). 103: 48 h (chen-wu on Nov 12). 107: 72 h (ben-osei on Nov 16, after P).
        # 105 has only a self-review; 108's review comes after the sync; the bot's review never counts.
        "median_first_review_wait_hours": (48.0, 3),
        # Only 102 is reviewed and merged: from Nov 10 13:00 to Nov 11 09:00.
        "median_review_to_merge_hours": (20.0, 1),
        # Pairs in P: (ben-osei, 102), (ana-lima, 102), (chen-wu, 103), (chen-wu, 104).
        "reviews_done": (4, 4),
        "active_reviewers": (3, 3),
        # chen-wu has 2 pairs, then ben-osei and ana-lima 1 each: the busiest two have 3 of the 4 pairs.
        "top_two_review_share": (0.75, 4),
        # Of 102 and 105, only 105 merged with no other person's review.
        "unreviewed_merge_share": (0.5, 2),
        # Review events in P: three on 102, one each on 103, 104, 105 and 107. One of the 7 is a bot's.
        "bot_review_share": (pytest.approx(1 / 7), 7),
        # Sizes of 102, 103, 105, 107, 108: 50, 150, 4, 10, 30. The middle one is 30.
        "median_change_size_lines": (30.0, 5),
        # 201 and 204. 202 is a bot's.
        "issues_opened": (2, 2),
        # 203 closed in P. 204 closed on Nov 17, after P.
        "issues_closed": (1, 1),
    }


def test_the_week_before() -> None:
    assert readings(E) == {
        "prs_opened": (1, 1),  # 101
        "prs_merged": (1, 1),
        "median_time_to_merge_hours": (24.0, 1),
        "median_first_review_wait_hours": (6.0, 1),
        "median_review_to_merge_hours": (18.0, 1),  # Nov 3 15:00 to Nov 4 09:00
        "reviews_done": (1, 1),
        "active_reviewers": (1, 1),
        "top_two_review_share": (1.0, 1),
        "unreviewed_merge_share": (0.0, 1),
        "bot_review_share": (0.0, 1),
        "median_change_size_lines": (12.0, 1),
        "issues_opened": (1, 1),  # 203
        "issues_closed": (0, 0),
    }


def test_caveats_count_what_still_waits() -> None:
    records = Records.cut(PULL_REQUESTS, REVIEWS, ISSUES, SYNCED_THROUGH, has_issues=True)
    # Still open: 103, 107 and 108. Of those, only 108 has no first review yet.
    assert caveats(P, records) == {"still_waiting_for_first_review": 1, "still_open": 3}


def test_issue_signals_are_not_available_when_issues_are_off() -> None:
    records = Records.cut(PULL_REQUESTS, REVIEWS, ISSUES, SYNCED_THROUGH, has_issues=False)
    assert [SIGNALS[name](P, records).status for name in ("issues_opened", "issues_closed")] == ["not_available"] * 2


def test_an_empty_period_has_no_medians_and_no_shares() -> None:
    values = readings(Period(date(2026, 10, 5), date(2026, 10, 12)))
    assert values["median_first_review_wait_hours"] == (None, 0)
    assert values["unreviewed_merge_share"] == (None, 0)
    assert values["prs_opened"] == (0, 0)
