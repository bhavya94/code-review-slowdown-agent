from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from review_health.config import Settings
from review_health.finding.detector import judge
from review_health.finding.service import FindingService, NotCovered
from review_health.signals.definitions import Reading
from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review, SyncState
from review_health.store.store import Store

RULES = Settings.load({}).detector  # threshold 3.5, relative floor 0.10, min_n 10, floor 1 hour for hours
REPO = "nordlys-labs/tide"
PERIOD = Period(date(2026, 11, 9), date(2026, 11, 16))
SYNCED_THROUGH = datetime(2026, 11, 20, tzinfo=UTC)


def hours(value: float | None, n: int = 12) -> Reading:
    return Reading(value, n, "hours")


def test_a_baseline_with_no_spread_uses_the_floor() -> None:
    verdict = judge(hours(49.0), [hours(5.0)] * 8, RULES)
    # The spread is 0. The floor is the larger of 0.10 x 5 and 1 hour, so the score is (49 - 5) / 1.
    assert (verdict.center, verdict.score, verdict.status, verdict.direction) == (5.0, 44.0, "unusual", "up")


def test_a_wide_baseline_uses_its_spread() -> None:
    baseline = [hours(value) for value in (10, 12, 14, 16, 18, 20, 22, 24)]
    # Center 17. Deviations 7, 5, 3, 1, 1, 3, 5, 7 have median 4, so the spread is 1.4826 x 4 = 5.9304.
    assert judge(hours(40.0), baseline, RULES).score == pytest.approx(23 / 5.9304, abs=1e-4)  # 3.878: unusual
    assert judge(hours(35.0), baseline, RULES).status == "usual"  # 18 / 5.9304 = 3.035


def test_too_few_items_or_too_few_baseline_values_give_too_few() -> None:
    assert judge(hours(49.0, n=4), [hours(5.0)] * 8, RULES).status == "too_few"  # a median of 4 items
    assert judge(hours(49.0), [hours(5.0)] * 5 + [hours(None)] * 3, RULES).status == "too_few"  # 5 of 6 needed
    assert judge(Reading(30, 2, "count"), [Reading(10, 10, "count")] * 8, RULES).status == "unusual"  # counts: no n


def test_a_signal_that_is_not_available_stays_so() -> None:
    off = Reading(None, 0, "count", "not_available")
    assert judge(off, [off] * 8, RULES).status == "not_available"


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    store = await Store.open(tmp_path / "review_health.db")
    yield store
    await store.close()


async def nine_weeks(store: Store) -> None:
    """12 pull requests a week for the 8 baseline weeks and the period. ben-osei reviews each one.

    In the baseline the waits are 4, 5 and 6 hours, so each week's median is 5. In the period they are 48, 49 and
    50 hours, so the median is 49.
    """
    prs: list[PullRequest] = []
    reviews: list[Review] = []
    for week in [*PERIOD.baseline(), PERIOD]:
        for i in range(12):
            number = 9000 + len(prs)
            opened = week.start_at + timedelta(hours=10 + 12 * i)
            wait = (48 if week == PERIOD else 4) + i % 3
            prs.append(PullRequest(REPO, number, "ana-lima", True, False, "OPEN", opened, opened, None, None, opened,
                                   20, 5, 2, False, False))  # fmt: skip
            reviews.append(Review(REPO, f"PRR_{number}", number, "ben-osei", True, "APPROVED",
                                  opened + timedelta(hours=wait)))  # fmt: skip
    await store.upsert(prs, reviews)
    covered = PERIOD.baseline()[0].start_at
    await store.upsert([SyncState(REPO, "done", synced_through=SYNCED_THROUGH, covered_from=covered, has_issues=True)])


async def test_the_finding_names_the_slower_first_review_as_the_headline(store: Store) -> None:
    await nine_weeks(store)
    finding = await FindingService(store, RULES).finding(REPO, PERIOD)
    entries = {entry.signal: entry for entry in finding.signals}
    wait = entries["median_first_review_wait_hours"]

    assert finding.headline == "median_first_review_wait_hours"
    assert wait.fact.id == "median_first_review_wait_hours/all:all/2026-11-09..2026-11-16"
    assert (wait.fact.value, wait.fact.n, wait.center, wait.score, wait.status) == (49.0, 12, 5.0, 44.0, "unusual")
    assert [fact.value for fact in wait.baseline] == [5.0] * 8
    assert wait.baseline[0].id == "median_first_review_wait_hours/all:all/2026-09-14..2026-09-21"
    assert (entries["prs_opened"].status, entries["prs_opened"].score) == ("usual", 0.0)
    assert entries["median_time_to_merge_hours"].status == "too_few"  # nothing merged
    assert finding.caveats == {"still_waiting_for_first_review": 0, "still_open": 12}


async def test_a_period_outside_the_sync_is_not_covered(store: Store) -> None:
    with pytest.raises(NotCovered):
        await FindingService(store, RULES).finding(REPO, PERIOD)  # no sync yet
    await nine_weeks(store)
    with pytest.raises(NotCovered) as caught:
        await FindingService(store, RULES).finding(REPO, Period(date(2026, 11, 16), date(2026, 11, 23)))
    assert caught.value.synced_through == SYNCED_THROUGH  # the period ends after the sync
