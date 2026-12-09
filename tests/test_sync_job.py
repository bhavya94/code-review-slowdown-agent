import copy
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from review_health.config import Settings
from review_health.github.client import GitHubClient
from review_health.github.names import RepoName
from review_health.github.parse import PageParser
from review_health.store.records import SyncState
from review_health.store.store import Store
from review_health.sync.job import SyncJob

FIXTURES = Path(__file__).parent / "fixtures"
PULL_REQUESTS = json.loads((FIXTURES / "pull_request_page.json").read_text())
ISSUES = json.loads((FIXTURES / "issue_page.json").read_text())
NOW = datetime(2026, 12, 8, 19, 25, tzinfo=UTC)  # two minutes after the newest update on the pull request page
CUTOFF = NOW - timedelta(days=8)  # 2026-11-30T19:25: #23472 (updated 12-01) is newer, #23411 (11-29) is older
RESET = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)


def old_issue_page() -> dict[str, Any]:
    """The second issue page. Its issues were last updated in June, before every cutoff here."""
    page: dict[str, Any] = copy.deepcopy(ISSUES)
    for node in page["data"]["repository"]["issues"]["nodes"]:
        node["updatedAt"] = "2026-06-01T10:00:00Z"
    page["data"]["repository"]["issues"]["pageInfo"] = {"hasNextPage": False, "endCursor": None}
    return page


class FakeGitHub:
    """Serves the fixture pages, and keeps a line per request. With `limit_issues`, issues hit the rate limit."""

    def __init__(self, limit_issues: bool = False) -> None:
        self.limit_issues = limit_issues
        self.requests: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        kind, after = ("issues" if "issues(" in sent["query"] else "pulls"), sent["variables"]["after"]
        self.requests.append(f"{kind} after {after}")
        if kind == "pulls":
            return httpx.Response(200, json=PULL_REQUESTS)  # page 2 exists but must never be needed
        if self.limit_issues:
            headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(RESET.timestamp()))}
            return httpx.Response(403, headers=headers)
        return httpx.Response(200, json=ISSUES if after is None else old_issue_page())


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    store = await Store.open(tmp_path / "review_health.db")
    yield store
    await store.close()


async def sync(store: Store, github: FakeGitHub, now: datetime) -> tuple[SyncJob, SyncState]:
    client = GitHubClient(SecretStr("fake-token-for-tests"), transport=httpx.MockTransport(github.handle))
    job = SyncJob(RepoName("astral-sh", "uv"), store, client, PageParser(Settings.load({})), 8, now=lambda: now)
    return job, await job.run()


async def test_first_sync_reaches_back_history_days_and_stops_at_the_first_older_item(store: Store) -> None:
    github = FakeGitHub()
    job, state = await sync(store, github, NOW)
    assert state == SyncState("astral-sh/uv", "done", started_at=NOW, finished_at=NOW, synced_through=NOW,
                              covered_from=CUTOFF, has_issues=True)  # fmt: skip
    assert job.saved == {"pull_requests": 4, "reviews": 3, "issues": 3}
    issue_cursor = ISSUES["data"]["repository"]["issues"]["pageInfo"]["endCursor"]
    assert github.requests == ["pulls after None", "issues after None", f"issues after {issue_cursor}"]
    stored = await store.read_pull_requests("astral-sh/uv", CUTOFF - timedelta(days=30), NOW)
    assert [pr.number for pr in stored] == [23472, 23490, 23535, 23558]


async def test_a_later_sync_reaches_back_five_minutes_before_the_last(store: Store) -> None:
    await sync(store, FakeGitHub(), NOW)
    github = FakeGitHub()
    job, state = await sync(store, github, NOW + timedelta(hours=12))
    # The cutoff is 19:20. #23558 was updated at 19:23, inside the five minutes, so it is saved again.
    assert job.saved == {"pull_requests": 1, "reviews": 3, "issues": 0}
    assert github.requests == ["pulls after None", "issues after None"]
    assert (state.synced_through, state.covered_from) == (NOW + timedelta(hours=12), CUTOFF)


async def test_a_failed_sync_keeps_its_error_and_its_last_synced_through(store: Store) -> None:
    await sync(store, FakeGitHub(), NOW)
    _, state = await sync(store, FakeGitHub(limit_issues=True), NOW + timedelta(hours=12))
    assert (state.status, state.error_code, state.retry_at) == ("failed", "rate_limited", RESET)
    assert (state.synced_through, state.covered_from) == (NOW, CUTOFF)
    assert await store.read_sync_state("astral-sh/uv") == state


async def test_the_state_in_memory_equals_the_stored_state(store: Store) -> None:
    _, state = await sync(store, FakeGitHub(), NOW.replace(microsecond=481325))  # the store keeps seconds
    assert state.started_at == NOW
    assert await store.read_sync_state("astral-sh/uv") == state
