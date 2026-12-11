import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from review_health.api.app import create_app
from review_health.config import Settings
from review_health.github.names import RepoName
from review_health.store.records import SyncState
from review_health.store.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
PULL_REQUESTS = json.loads((FIXTURES / "pull_request_page.json").read_text())
ISSUES = json.loads((FIXTURES / "issue_page.json").read_text())
LAST_PAGE = {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}
LAST = {"data": {"repository": {"hasIssuesEnabled": True, "pullRequests": LAST_PAGE, "issues": LAST_PAGE}}}
UV = RepoName("astral-sh", "uv")


class FakeGitHub:
    """Serves one page of pull requests and one of issues. Until `gate` is set, the issue page waits."""

    def __init__(self, rate_limit_until: datetime | None = None) -> None:
        self.rate_limit_until = rate_limit_until
        self.requests = 0
        self.gate = asyncio.Event()
        self.waiting = asyncio.Event()  # set when the job waits between pages
        self.gate.set()

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        sent = json.loads(request.content)
        if self.rate_limit_until:
            reset = str(int(self.rate_limit_until.timestamp()))
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset})
        if sent["variables"]["after"]:
            return httpx.Response(200, json=LAST)
        if "issues(" in sent["query"]:
            self.waiting.set()
            await self.gate.wait()
            return httpx.Response(200, json=ISSUES)
        return httpx.Response(200, json=PULL_REQUESTS)


@asynccontextmanager
async def service(tmp_path: Path, github: FakeGitHub, token: bool = True) -> AsyncIterator[httpx.AsyncClient]:
    environ = {"GITHUB_TOKEN": "fake-token-for-tests"} if token else {}
    settings = replace(Settings.load(environ), database_path=tmp_path / "review_health.db")
    app = create_app(settings, transport=httpx.MockTransport(github.handle))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            client.app = app  # type: ignore[attr-defined]
            yield client


async def test_healthz_answers_while_a_sync_waits_between_pages(tmp_path: Path) -> None:
    github = FakeGitHub()
    github.gate.clear()
    async with service(tmp_path, github) as client:
        started = await client.post("/v1/repos/astral-sh/uv/sync")
        assert (started.status_code, started.json()["status"]) == (202, "running")
        await asyncio.wait_for(github.waiting.wait(), timeout=5)

        before = time.perf_counter()
        health = await client.get("/healthz")
        assert health.status_code == 200 and time.perf_counter() - before < 0.5
        joined = await client.post("/v1/repos/astral-sh/uv/sync")  # a second request joins the running job
        assert joined.json()["started_at"] == started.json()["started_at"]

        github.gate.set()
        task = client.app.state.registry.task(UV)  # type: ignore[attr-defined]
        await asyncio.wait_for(task, timeout=5)
        state = (await client.get("/v1/repos/astral-sh/uv/sync")).json()
        assert (state["status"], state["has_issues"], state["synced_through"]) == ("done", True, state["started_at"])
        assert github.requests == 4  # one job: pull requests, their last page, issues, their last page


async def test_a_bad_name_gets_422_and_no_call(tmp_path: Path) -> None:
    github = FakeGitHub()
    async with service(tmp_path, github) as client:
        for path in ["/v1/repos/astral_sh/uv/sync", "/v1/repos/astral-sh/uv%0A/sync", "/v1/repos/-astral/uv/sync"]:
            reply = await client.post(path)
            assert (reply.status_code, reply.json()["error"]["code"]) == (422, "invalid_repo_name")
    assert github.requests == 0


async def test_a_post_from_a_page_on_another_site_gets_403_and_starts_no_sync(tmp_path: Path) -> None:
    github, path = FakeGitHub(), "/v1/repos/astral-sh/uv/sync"
    async with service(tmp_path, github) as client:
        foreign = [await client.post(path, headers={"Origin": origin}) for origin in ("https://example.org", "null")]
        never = await client.get(path)
        bare = await client.post(path)  # curl or a script sends no Origin
        own = await client.post(path, headers={"Origin": "http://service"})  # the service's own page
    assert [(reply.status_code, reply.json()["error"]["code"]) for reply in foreign] == [(403, "foreign_origin")] * 2
    assert (never.status_code, bare.status_code, own.status_code) == (404, 202, 202)


async def test_a_missing_token_gets_503_for_a_repository_that_is_not_bundled(tmp_path: Path) -> None:
    async with service(tmp_path, FakeGitHub(), token=False) as client:
        reply = await client.post("/v1/repos/pallets/flask/sync")
        assert (reply.status_code, reply.json()["error"]["code"]) == (503, "token_missing")


async def test_a_rate_limit_from_the_last_attempt_gets_503_with_retry_after(tmp_path: Path) -> None:
    github = FakeGitHub(rate_limit_until=datetime.now(UTC) + timedelta(minutes=10))
    async with service(tmp_path, github) as client:
        await client.post("/v1/repos/astral-sh/uv/sync")
        await asyncio.wait_for(client.app.state.registry.task(UV), timeout=5)  # type: ignore[attr-defined]
        assert (await client.get("/v1/repos/astral-sh/uv/sync")).json()["error_code"] == "rate_limited"

        reply = await client.post("/v1/repos/astral-sh/uv/sync")
        assert (reply.status_code, reply.json()["error"]["code"]) == (503, "rate_limited")
        assert 0 < int(reply.headers["retry-after"]) <= 600
    assert github.requests == 1


async def test_never_synced_gets_404_and_a_stopped_sync_becomes_interrupted(tmp_path: Path) -> None:
    store = await Store.open(tmp_path / "review_health.db")
    await store.upsert([SyncState("pallets/flask", "running", started_at=datetime(2026, 12, 8, 9, 0, tzinfo=UTC))])
    await store.close()
    async with service(tmp_path, FakeGitHub()) as client:
        assert (await client.get("/v1/repos/astral-sh/uv/sync")).status_code == 404
        assert (await client.get("/v1/repos/pallets/flask/sync")).json()["status"] == "interrupted"
