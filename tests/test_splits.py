"""The hand-worked case for the splits: a window of two weeks, E and then P, and each group worked out by hand.

A real window has 8 baseline periods; the rules do not depend on how many there are, so two keep the case small.
"""

from datetime import UTC, date, datetime

from review_health.signals.definitions import SIGNALS, Records
from review_health.signals.periods import Period
from review_health.signals.splits import author_groups, groups, kind, reviewer_label, reviewer_labels, size_band
from review_health.store.records import PullRequest, Review

REPO = "nordlys-labs/tide"
E, P = Period(date(2026, 11, 2), date(2026, 11, 9)), Period(date(2026, 11, 9), date(2026, 11, 16))
WINDOW = [E, P]


def at(day: int, hour: int) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


def pr(number: int, author: str, opened: datetime, lines: tuple[int, int] = (20, 0), docs: bool = False,
       tests: bool = False, person: bool = True) -> PullRequest:  # fmt: skip
    return PullRequest(REPO, number, author, person, False, "OPEN", opened, opened, None, None, opened, *lines, 1,
                       docs, tests)  # fmt: skip


def review(number: int, reviewer: str, submitted: datetime, person: bool = True) -> Review:
    return Review(REPO, f"PRR_{number}_{reviewer}", number, reviewer, person, "APPROVED", submitted)


PULL_REQUESTS = [
    # In E. eli-novak opens five small ones.
    pr(301, "ana-lima", at(3, 9), (8, 2), docs=True, tests=True),  # 10 lines: xs. Docs only wins over tests.
    pr(302, "ana-lima", at(4, 9), (9, 2), tests=True),  # 11 lines: s
    pr(303, "chen-wu", at(5, 9), (600, 400)),  # 1000 lines: l
    *(pr(number, "eli-novak", at(day, 10)) for number, day in zip(range(304, 309), range(2, 7), strict=True)),
    # In P.
    pr(311, "ana-lima", at(10, 9), (40, 10)),  # 50 lines: s
    pr(312, "ana-lima", at(11, 9), (150, 51)),  # 201 lines: l
    pr(313, "chen-wu", at(10, 10), (40, 11), tests=True),  # 51 lines: m
    pr(314, "dara-okafor", at(12, 9), (150, 50), docs=True),  # 200 lines: m
    pr(315, "eli-novak", at(13, 9), (900, 101)),  # 1001 lines: xl
    pr(316, "renovate", at(10, 6), (1, 0), person=False),  # a bot's: never eligible
]
REVIEWS = [
    review(301, "ben-osei", at(3, 15)),
    review(303, "ben-osei", at(5, 12)),
    review(303, "ana-lima", at(5, 13)),
    review(302, "chen-wu", at(4, 12)),
    review(313, "ana-lima", at(10, 12)),  # 2 h after 313 opened
    review(314, "ana-lima", at(12, 12)),  # 3 h after 314 opened
    review(315, "ana-lima", at(13, 12)),
    review(311, "chen-wu", at(10, 15)),
    review(311, "ana-lima", at(10, 16)),  # a self-review: not a pair
    review(312, "fay-lund", at(11, 12)),
    review(315, "fay-lund", at(13, 13)),
    review(313, "coderabbitai", at(10, 11), person=False),  # a bot's review: not a pair
]
RECORDS = Records.cut(PULL_REQUESTS, REVIEWS, [], at(18, 0), has_issues=True)


def per_group(split: str, signal: str, period: Period) -> dict[str, float | None]:
    return {group: SIGNALS[signal](period, part).value for group, part in groups(split, WINDOW, RECORDS).items()}


def test_size_bands_and_kinds_follow_their_edges_and_precedence() -> None:
    sizes = [(0, 0), (10, 0), (6, 5), (50, 0), (51, 0), (200, 0), (201, 0), (500, 500), (1000, 1)]
    assert [size_band(pr(1, "ana-lima", at(3, 9), lines)) for lines in sizes] == [
        "xs", "xs", "s", "s", "m", "m", "l", "l", "xl"]  # fmt: skip
    flags = [(True, True), (True, False), (False, True), (False, False)]
    assert [kind(pr(1, "ana-lima", at(3, 9), docs=docs, tests=tests)) for docs, tests in flags] == [
        "docs_only", "docs_only", "touches_tests", "other"]  # fmt: skip


def test_the_period_counts_its_size_bands_and_kinds() -> None:
    assert per_group("size_band", "prs_opened", P) == {"xs": 0, "s": 1, "m": 2, "l": 1, "xl": 1}
    assert per_group("size_band", "prs_opened", E) == {"xs": 1, "s": 6, "m": 0, "l": 1, "xl": 0}
    assert per_group("kind", "prs_opened", P) == {"docs_only": 1, "touches_tests": 1, "other": 3}
    # A duration reads a group's part unchanged: 313 waited 2 h and 314 waited 3 h.
    assert per_group("size_band", "median_first_review_wait_hours", P)["m"] == 2.5


def test_an_author_group_counts_the_other_periods_of_the_window() -> None:
    groups_by_number = author_groups(WINDOW, RECORDS)
    # In P: dara-okafor opened nothing in E, so 314 is new. eli-novak opened 5 in E, so 315 is frequent.
    assert {number: groups_by_number[number] for number in (311, 312, 313, 314, 315)} == {
        311: "occasional", 312: "occasional", 313: "occasional", 314: "new", 315: "frequent"}  # fmt: skip
    # In E: eli-novak's five each count only P, where eli-novak opened one, so they are occasional.
    assert {groups_by_number[number] for number in range(301, 309)} == {"occasional"}
    assert 316 not in groups_by_number  # a bot's pull request is never eligible
    assert per_group("author_group", "prs_opened", P) == {"new": 1, "occasional": 3, "frequent": 1}


def test_reviewers_are_ranked_by_baseline_pairs_then_period_pairs() -> None:
    # Pairs in E: ben-osei 2, ana-lima 1, chen-wu 1. In P: ana-lima 3, fay-lund 2, chen-wu 1.
    labels = reviewer_labels(WINDOW, RECORDS)
    assert labels == {"ben-osei": "reviewer_a", "ana-lima": "reviewer_b", "chen-wu": "reviewer_c",
                      "fay-lund": "reviewer_d"}  # fmt: skip
    assert per_group("reviewer", "reviews_done", P) == {"reviewer_a": 0, "reviewer_b": 3, "reviewer_c": 1,
                                                        "reviewer_d": 2}  # fmt: skip
    assert per_group("reviewer", "reviews_done", E) == {"reviewer_a": 2, "reviewer_b": 1, "reviewer_c": 1,
                                                        "reviewer_d": 0}  # fmt: skip


def test_reviewer_labels_use_letters_past_z() -> None:
    assert [reviewer_label(rank) for rank in (1, 2, 26, 27, 28, 52, 53, 702, 703)] == [
        "reviewer_a", "reviewer_b", "reviewer_z", "reviewer_aa", "reviewer_ab", "reviewer_az", "reviewer_ba",
        "reviewer_zz", "reviewer_aaa"]  # fmt: skip
