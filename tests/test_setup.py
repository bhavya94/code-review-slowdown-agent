"""What is set up, and the bundled repositories: with no token, a sync of one loads its snapshot."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx

from review_health.api.app import create_app
from review_health.config import Settings
from review_health.store.records import Issue, PullRequest, Review
from review_health.store.store import Store

BUNDLED = ["astral-sh/ruff", "astral-sh/uv", "django/django", "pydantic/pydantic", "pytest-dev/pytest",
           "scikit-learn/scikit-learn"]  # fmt: skip
TOKEN, KEY = "ghp_token-for-this-test-only", "sk-ant-fake-key"  # the README's secret scan matches neither


@asynccontextmanager
async def service(database: Path, environ: Mapping[str, str]) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(replace(Settings.load(environ), database_path=database), transport=httpx.MockTransport(refuse))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            yield client


def refuse(request: httpx.Request) -> httpx.Response:
    raise AssertionError(f"no call may leave the test: {request.url}")


async def counts(database: Path, repo: str) -> list[int]:
    store = await Store.open(database)
    try:
        return [len(await store.read_repo(kind, repo)) for kind in (PullRequest, Review, Issue)]
    finally:
        await store.close()


async def test_setup_says_what_is_set_as_booleans_and_never_a_secret(tmp_path: Path) -> None:
    async with service(tmp_path / "a.db", {}) as client:
        unset = await client.get("/v1/setup")
    async with service(tmp_path / "b.db", {"GITHUB_TOKEN": TOKEN, "ANTHROPIC_API_KEY": KEY}) as client:
        both = await client.get("/v1/setup")
    assert unset.json() == {"github_token": False, "model_key": False, "bundled": BUNDLED, "stored": []}
    assert both.json() == {"github_token": True, "model_key": True, "bundled": BUNDLED, "stored": []}
    assert [secret for secret in (TOKEN, KEY, "ghp_", "sk-ant") if secret in both.text] == []


async def test_with_no_token_a_bundled_repository_loads_its_snapshot_once_and_ends_done(tmp_path: Path) -> None:
    database = tmp_path / "review_health.db"
    async with service(database, {}) as client:
        before = (await client.get("/v1/setup")).json()["stored"]
        first, second = await asyncio.gather(*(client.post("/v1/repos/pydantic/pydantic/sync") for _ in range(2)))
        state = await client.get("/v1/repos/pydantic/pydantic/sync")
        after = (await client.get("/v1/setup")).json()["stored"]
        period = {"from": "2026-11-09", "to": "2026-11-23"}
        finding = await client.get("/v1/repos/pydantic/pydantic/review-health", params=period)
    once = await counts(database, "pydantic/pydantic")
    async with service(database, {}) as client:  # a new server on the same store: the snapshot loads no second time
        third = await client.post("/v1/repos/pydantic/pydantic/sync")
    assert [reply.status_code for reply in (first, second, third)] == [202, 202, 202]
    assert first.json() == second.json() == third.json() == state.json()
    assert (state.json()["status"], state.json()["synced_through"]) == ("done", "2026-12-09T16:00:44Z")
    assert (before, after) == ([], ["pydantic/pydantic"])  # the page reads a stored repository at once
    assert finding.status_code == 200 and len(finding.json()["signals"]) == 13
    assert once == await counts(database, "pydantic/pydantic") and min(once) > 0


async def test_with_no_token_another_repository_keeps_the_clear_error(tmp_path: Path) -> None:
    async with service(tmp_path / "review_health.db", {}) as client:
        reply = await client.post("/v1/repos/pallets/flask/sync")
    assert reply.status_code == 503
    assert reply.json()["error"] == {"code": "token_missing", "details": {},
                                     "message": "Set GITHUB_TOKEN: the sync reads GitHub with it."}  # fmt: skip


async def test_each_bundled_repository_loads_with_its_stored_report(tmp_path: Path) -> None:
    database = tmp_path / "review_health.db"
    async with service(database, {}) as client:
        for repo in BUNDLED:
            assert (await client.post(f"/v1/repos/{repo}/sync")).json()["status"] == "done"
    db = sqlite3.connect(database)
    rows = db.execute("SELECT repo, model, status, report FROM investigations").fetchall()
    db.close()
    runs = sorted((repo, model, status, json.loads(report)["run"]["kind"]) for repo, model, status, report in rows)
    assert runs == [(repo, "claude-opus-5-5", "done", "model") for repo in BUNDLED]  # one real report each
