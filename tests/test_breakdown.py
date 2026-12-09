"""The breakdown: each group of a split judged against its own baseline, and its share judged the same way."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from review_health.config import Settings
from review_health.finding.breakdown import breakdown
from review_health.finding.facts import JudgedFact
from review_health.finding.service import FindingService
from review_health.signals.definitions import Records
from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review
from review_health.store.store import Store

REPO = "nordlys-labs/tide"  # the repository in conftest.py's nine_weeks_db
PERIOD = Period(date(2026, 11, 9), date(2026, 11, 16))
SYNCED_THROUGH = datetime(2026, 11, 20, tzinfo=UTC)
# The numbers below are worked at threshold 3.5 and watch 2.0, whatever the TOML file holds.
# Also relative floor 0.10, min_n 10; floors 1 hour and 0.05 share.
RULES = replace(Settings.load({}).detector, threshold=3.5, watch=2.0)


def mix_shift() -> Records:
    """Each baseline week: 10 small pull requests (25 lines) and 2 large ones (300 lines), all waiting 5 hours.

    The period: the same 10 small ones, and 12 large ones that wait 30 hours.
    """
    prs: list[PullRequest] = []
    reviews: list[Review] = []
    for week in [*PERIOD.baseline(), PERIOD]:
        large, wait = (12, 30) if week == PERIOD else (2, 5)
        for i, lines in enumerate([25] * 10 + [300] * large):
            number, opened = 7000 + len(prs), week.start_at + timedelta(hours=6 * i)
            prs.append(PullRequest(REPO, number, "ana-lima", True, False, "OPEN", opened, opened, None, None, opened,
                                   lines, 0, 1, False, False))  # fmt: skip
            submitted = opened + timedelta(hours=wait if lines == 300 else 5)
            reviews.append(Review(REPO, f"PRR_{number}", number, "ben-osei", True, "APPROVED", submitted))
    return Records.cut(prs, reviews, [], SYNCED_THROUGH, has_issues=True)


def by_id(facts: list[JudgedFact]) -> dict[str, tuple[object, ...]]:
    """Each fact by `split:group signal`, as (value, n, center, score, status, direction)."""
    table: dict[str, tuple[object, ...]] = {}
    for fact in facts:
        signal, group, _ = fact.id.split("/")
        table[f"{group} {signal}"] = (fact.value, fact.n, fact.center, fact.score, fact.status, fact.direction)
    return table


def test_each_group_is_judged_against_its_own_baseline() -> None:
    facts = by_id(breakdown("median_first_review_wait_hours", "size_band", PERIOD, mix_shift(), RULES))
    assert len(facts) == 10  # 5 bands, two facts each
    # Large: 30 h against its own 5 h. The spread is 0, so the floor of 1 hour sets the score: (30 - 5) / 1.
    assert facts["size_band:l median_first_review_wait_hours"] == (30.0, 12, 5.0, 25.0, "unusual", "up")
    # Large rose from 2 of 12 to 12 of 22. The floor is the larger of 0.10 x 0.1667 and 0.05: (0.5455 - 0.1667) / 0.05.
    assert facts["size_band:l share_of_opened"] == (0.5455, 22, 0.1667, pytest.approx(7.5758), "unusual", "up")
    # Small kept its wait, and its share fell from 10 of 12 to 10 of 22: (0.4545 - 0.8333) / (0.10 x 0.8333).
    assert facts["size_band:s median_first_review_wait_hours"] == (5.0, 10, 5.0, 0.0, "usual", None)
    assert facts["size_band:s share_of_opened"] == (0.4545, 22, 0.8333, pytest.approx(-4.5455), "unusual", "down")
    # No pull request is extra small: no wait to judge, and a share of 0 like every baseline week.
    assert facts["size_band:xs median_first_review_wait_hours"] == (None, 0, None, None, "too_few", None)
    assert facts["size_band:xs share_of_opened"] == (0.0, 22, 0.0, 0.0, "usual", None)


def test_a_split_that_does_not_apply_is_refused() -> None:
    with pytest.raises(ValueError, match="does not apply"):
        breakdown("median_first_review_wait_hours", "reviewer", PERIOD, mix_shift(), RULES)


async def test_the_service_labels_reviewers_and_never_shows_a_login(nine_weeks_db: Path) -> None:
    store = await Store.open(nine_weeks_db)
    facts = await FindingService(store, RULES).breakdown(REPO, PERIOD, "reviews_done", "reviewer")
    await store.close()
    # ben-osei reviews all 12 pull requests every week. In the period, 2 of those reviews land after the period ends.
    # The count's floor is 3, so (10 - 12) / 3 is usual.
    wanted = [
        ("reviews_done", 10, "count", 10, 12, -0.6667, "down"),
        ("share_of_reviews", 1.0, "share", 10, 1.0, 0, None),
    ]
    assert facts == [
        JudgedFact(f"{name}/reviewer:reviewer_a/2026-11-09..2026-11-16", value, unit, n, center, score, "usual", way)
        for name, value, unit, n, center, score, way in wanted
    ]
    assert "ben-osei" not in repr(facts)
