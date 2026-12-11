"""Each plant on one small hand-made history, with the numbers worked by hand in the comments."""

from datetime import UTC, date, datetime, timedelta
from random import Random

from review_health.bench.plants import PLANTED_BOT, plant
from review_health.signals.definitions import SIGNALS, Records
from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review

REPO = "nordlys-labs/tide"
PERIOD = Period(date(2026, 11, 9), date(2026, 11, 23))
H = timedelta(hours=1)


def at(day: date, hour: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def pr(number: int, author: str, opened: datetime, lines: int, end: timedelta | None, merged: bool = True,
       tests: bool = False) -> PullRequest:  # fmt: skip
    closed = opened + end if end else None
    return PullRequest(REPO, number, author, True, False, "MERGED" if merged else "CLOSED", opened, opened,
                       closed if merged else None, closed, opened, lines, 0, 2, False, tests)  # fmt: skip


def review(review_id: str, number: int, reviewer: str, submitted: datetime, person: bool = True) -> Review:
    return Review(REPO, review_id, number, reviewer, person, "COMMENTED", submitted)


# Two baseline pull requests: ben reviews both and cy one, so ben has the most review pairs over the baseline.
B1, B2 = at(date(2026, 10, 5), 10), at(date(2026, 10, 12), 10)
# Three in the period. #11 waits 4 hours for ben. #12 waits 10 hours: the bot's review does not count. #13 is ben's
# own, so his self-review does not count and it waits 2 hours for ana. The median wait is 4 hours.
P11, P12, P13 = at(date(2026, 11, 10), 9), at(date(2026, 11, 11), 9), at(date(2026, 11, 12), 9)
PRS = [pr(1, "ana", B1, 30, 4 * H), pr(2, "ana", B2, 30, 6 * H),
       pr(11, "ana", P11, 30, 8 * H), pr(12, "ana", P12, 30, 20 * H, merged=False), pr(13, "ben", P13, 300, 3 * H,
                                                                                         tests=True)]  # fmt: skip
REVIEWS = [review("R1", 1, "ben", B1 + 2 * H), review("R2a", 2, "ben", B2 + 3 * H), review("R2b", 2, "cy", B2 + 5 * H),
           review("R11a", 11, "ben", P11 + 4 * H), review("R11b", 11, "cy", P11 + 6 * H),
           review("R12a", 12, "ci-bot[bot]", P12 + 1 * H, person=False), review("R12b", 12, "ben", P12 + 10 * H),
           review("R13a", 13, "ben", P13 + 1 * H), review("R13b", 13, "ana", P13 + 2 * H)]  # fmt: skip
RECORDS = Records.cut(PRS, REVIEWS, [], at(date(2026, 12, 1), 0), has_issues=True)


def planted(name: str, seed: int = 1, **settings: object) -> Records:
    return plant(name, RECORDS, PERIOD, Random(seed), settings)


def waits(records: Records) -> tuple[float | None, int]:
    reading = SIGNALS["median_first_review_wait_hours"](PERIOD, records)
    return reading.value, reading.n


def times(records: Records) -> dict[str, datetime]:
    return {r.review_id: r.submitted_at for r in records.reviews}


def test_the_hand_made_history_waits_four_hours() -> None:
    assert waits(RECORDS) == (4.0, 3)  # 4, 10 and 2 hours


def test_none_changes_nothing() -> None:
    assert planted("none") == RECORDS


def test_a_slowdown_multiplies_each_wait_and_moves_later_events_by_the_same_shift() -> None:
    out = planted("slowdown", k=3)
    assert waits(out) == (12.0, 3)  # 12, 30 and 6 hours: each wait times 3
    moved = times(out)
    # #11: 4 hours become 12, a shift of 8: cy's review and the merge move 8 hours too.
    assert (moved["R11a"], moved["R11b"], out.pull_requests[11].merged_at) == (P11 + 12 * H, P11 + 14 * H, P11 + 16 * H)
    # #12: 10 hours become 30, a shift of 20. The bot's review came before the first review, so it stays.
    assert (moved["R12a"], moved["R12b"], out.pull_requests[12].closed_at) == (P12 + 1 * H, P12 + 30 * H, P12 + 40 * H)
    # #13: 2 hours become 6, a shift of 4. ben's self-review came first, so it stays; the merge moves to 7 hours.
    assert (moved["R13a"], moved["R13b"], out.pull_requests[13].merged_at) == (P13 + 1 * H, P13 + 6 * H, P13 + 7 * H)
    assert (moved["R1"], moved["R2b"]) == (B1 + 2 * H, B2 + 5 * H)  # the baseline stays


def test_a_group_slowdown_stretches_one_group_only() -> None:
    # Size band s holds #11 and #12 (30 lines each); #13 has 300 lines, band l. Waits 12, 30 and 2: median 12.
    assert waits(planted("group_slowed", split="size_band", group="s", k=3)) == (12.0, 3)
    # Only #13 touches tests. Waits 4, 10 and 6: median 6.
    assert waits(planted("group_slowed", split="kind", group="touches_tests", k=3)) == (6.0, 3)


def test_the_top_reviewer_out_removes_their_reviews_in_the_period() -> None:
    out = planted("reviewer_out")
    # ben has 2 baseline pairs to cy's 1. Without his reviews in the period: #11 waits 6 hours for cy, #12 has no
    # review by a person, and #13 still waits 2 hours for ana. The median of 6 and 2 is 4, over 2 pull requests.
    assert waits(out) == (4.0, 2)
    assert sorted(times(out)) == ["R1", "R11b", "R12a", "R13b", "R2a", "R2b"]  # his baseline reviews stay
    # Review pairs by another person: (ben, 11), (cy, 11), (ben, 12), (ana, 13) before; (cy, 11), (ana, 13) after.
    assert (SIGNALS["reviews_done"](PERIOD, RECORDS).value, SIGNALS["reviews_done"](PERIOD, out).value) == (4, 2)


def test_dropped_reviews_remove_a_share_of_the_reviews_by_people() -> None:
    out = planted("reviews_dropped", share=0.6)
    # The period has 5 reviews by people: R11a, R11b, R12b, R13a and R13b. 60% of 5 is 3, so 2 remain, and the bot's.
    left = [r.review_id for r in out.reviews if PERIOD.contains(r.submitted_at)]
    assert len(left) == 3 and "R12a" in left
    assert planted("reviews_dropped", share=0.6) == out  # the same seed gives the same draw


def test_bots_take_over_a_share_of_the_reviews_by_people() -> None:
    out = planted("bots_took_over", share=0.7)
    # 70% of 5 is 3.5, which rounds to 4. Bots then write 5 of the period's 6 reviews, not 1 of 6.
    share = SIGNALS["bot_review_share"]
    assert (round(share(PERIOD, RECORDS).value or 0, 4), round(share(PERIOD, out).value or 0, 4)) == (0.1667, 0.8333)
    assert sum(r.reviewer_login == PLANTED_BOT for r in out.reviews) == 4


def test_a_shrunk_sample_keeps_only_some_pull_requests_and_their_reviews() -> None:
    out = planted("sample_shrunk", keep=2)
    kept = sorted(out.pull_requests)
    assert len(kept) == 4 and kept[:2] == [1, 2]  # two of #11, #12 and #13, and both baseline pull requests
    assert {r.pr_number for r in out.reviews} == set(kept)  # the dropped one's reviews went with it
    assert waits(out)[1] == 2
    assert planted("sample_shrunk", keep=6) == RECORDS  # 3 pull requests, fewer than 6: nothing to drop
