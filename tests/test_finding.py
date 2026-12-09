from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from review_health.config import Settings
from review_health.finding.detector import judge
from review_health.finding.service import FindingService, NotCovered
from review_health.signals.definitions import Reading
from review_health.signals.periods import Period
from review_health.store.store import Store

# The numbers below are worked at threshold 3.5 and watch 2.0, whatever the TOML file holds.
# Also relative floor 0.10, min_n 10, floor 1 hour for hours.
RULES = replace(Settings.load({}).detector, threshold=3.5, watch=2.0)
REPO = "nordlys-labs/tide"  # the repository in conftest.py's nine_weeks_db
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
    assert judge(hours(35.0), baseline, RULES).status == "borderline"  # 18 / 5.9304 = 3.035


def test_a_score_between_the_watch_level_and_the_threshold_is_borderline() -> None:
    baseline = [hours(value) for value in (10, 12, 14, 16, 18, 20, 22, 24)]  # center 17, spread 5.9304
    # The watch level is 2.0 and the threshold 3.5. Either way counts: the score's size decides.
    statuses = {value: judge(hours(value), baseline, RULES).status for value in (28.0, 29.0, 37.0, 38.0, 5.0)}
    # 11 / 5.9304 = 1.85; 12 / 5.9304 = 2.02; 20 / 5.9304 = 3.37; 21 / 5.9304 = 3.54; -12 / 5.9304 = -2.02.
    assert statuses == {28.0: "usual", 29.0: "borderline", 37.0: "borderline", 38.0: "unusual", 5.0: "borderline"}


def test_the_center_is_rounded_like_a_fact() -> None:
    # The median of eight values of 7/3 is 2.3333333333333335; a fact's value keeps 4 places, so the center does too.
    assert judge(hours(10.0), [hours(7 / 3)] * 8, RULES).center == 2.3333
    assert judge(hours(None, n=0), [hours(7 / 3)] * 8, RULES).center == 2.3333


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


async def test_the_finding_names_the_slower_first_review_as_the_headline(nine_weeks_db: Path) -> None:
    store = await Store.open(nine_weeks_db)
    finding = await FindingService(store, RULES).finding(REPO, PERIOD)
    await store.close()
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


async def test_a_period_outside_the_sync_is_not_covered(store: Store, nine_weeks_db: Path) -> None:
    with pytest.raises(NotCovered):
        await FindingService(store, RULES).finding(REPO, PERIOD)  # an empty store: no sync yet
    synced = await Store.open(nine_weeks_db)
    with pytest.raises(NotCovered) as caught:
        await FindingService(synced, RULES).finding(REPO, Period(date(2026, 11, 16), date(2026, 11, 23)))
    await synced.close()
    assert caught.value.synced_through == SYNCED_THROUGH  # the period ends after the sync
    assert "from 2026-09-14T00:00:00Z to 2026-11-20T00:00:00Z" in str(caught.value)  # the stored form, as in details
