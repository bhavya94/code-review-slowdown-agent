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
