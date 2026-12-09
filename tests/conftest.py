"""Shared test data: a store with nine weeks of pull requests, where the last week's first reviews are slow."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review, SyncState
from review_health.store.store import Store

REPO = "nordlys-labs/tide"
PERIOD = Period(date(2026, 11, 9), date(2026, 11, 16))
SYNCED_THROUGH = datetime(2026, 11, 20, tzinfo=UTC)


@pytest.fixture
async def nine_weeks_db(tmp_path: Path) -> Path:
    """A database file: 12 pull requests a week for the 8 baseline weeks of PERIOD and PERIOD itself.

    ben-osei reviews each one. In the baseline the waits are 4, 5 and 6 hours, so each week's median is 5. In the
    period they are 48, 49 and 50 hours, so the median is 49. The last sync covers all nine weeks.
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
    path = tmp_path / "nine_weeks.db"
    store = await Store.open(path)
    await store.upsert(prs, reviews)
    covered = PERIOD.baseline()[0].start_at
    await store.upsert([SyncState(REPO, "done", synced_through=SYNCED_THROUGH, covered_from=covered, has_issues=True)])
    await store.close()
    return path


FLAT_END = date(2026, 11, 16)
FLAT_WEEKS = [Period(FLAT_END - timedelta(weeks=k), FLAT_END - timedelta(weeks=k - 1)) for k in range(12, 0, -1)]


@pytest.fixture
async def flat_weeks_db(tmp_path: Path) -> Path:
    """A database file: 12 weeks to 2026-11-16 in which every week looks the same, so no signal is ever unusual.

    Each week, 24 pull requests open 6 hours apart: 12 of 25 lines and 12 of 300, half of each touching tests.
    ben-osei and cara-diaz take turns to review, after 4, 5 or 6 hours, and each merges a day after it opened.
    """
    prs: list[PullRequest] = []
    reviews: list[Review] = []
    for week in FLAT_WEEKS:
        for i in range(24):
            number = 5000 + len(prs)
            opened = week.start_at + timedelta(hours=10 + 6 * i)
            merged = opened + timedelta(days=1)
            prs.append(PullRequest(REPO, number, "ana-lima", True, False, "MERGED", opened, opened, merged, merged,
                                   merged, 25 if i < 12 else 300, 0, 2, False, i % 2 == 0))  # fmt: skip
            reviews.append(Review(REPO, f"PRR_{number}", number, ("ben-osei", "cara-diaz")[i % 2], True, "APPROVED",
                                  opened + timedelta(hours=4 + i % 3)))  # fmt: skip
    path = tmp_path / "flat_weeks.db"
    store = await Store.open(path)
    await store.upsert(prs, reviews)
    covered = FLAT_WEEKS[0].start_at
    await store.upsert([SyncState(REPO, "done", synced_through=SYNCED_THROUGH, covered_from=covered, has_issues=True)])
    await store.close()
    return path
