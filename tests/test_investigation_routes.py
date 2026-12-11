"""The investigation routes, from POST to a saved report, with the fake model on conftest.py's nine weeks."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from review_health.agent.model import FakeModel, Turn
from review_health.api.app import create_app
from review_health.config import Settings

START = "/v1/repos/nordlys-labs/tide/review-health/investigations"
WEEK = {"from": "2026-11-09", "to": "2026-11-16"}
WAIT, OPENED = (
    "median_first_review_wait_hours/all:all/2026-11-09..2026-11-16",
    "prs_opened/all:all/2026-11-09..2026-11-16",
)
REPORT = {
    "summary": f"The median wait for a first review rose to {{{{fact:{WAIT}}}}}. Arrivals held steady.",
    "checks": [{"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Arrivals were usual.",
                "fact_ids": [OPENED]}],
    "likely_cause": "none", "meaning": "Authors wait far longer for a first look.", "actions": [],
}  # fmt: skip
LOOK_EVERYWHERE = Turn(calls=[("breakdown", {"signal": "reviews_done", "split": "reviewer"}),
                              ("breakdown", {"signal": "median_first_review_wait_hours", "split": "author_group"}),
                              ("list_pull_requests", {"order": "longest_wait", "limit": 20})])  # fmt: skip


@asynccontextmanager
async def service(database: Path, model: FakeModel | None) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(replace(Settings.load({}), database_path=database), model=model)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            yield client


async def finished(client: httpx.AsyncClient, investigation_id: str) -> dict[str, Any]:
    task = client._transport.app.state.investigations.task(investigation_id)  # type: ignore[attr-defined]
    if task:
        await asyncio.wait_for(task, timeout=5)
    return (await client.get(f"/v1/investigations/{investigation_id}")).json()  # type: ignore[no-any-return]


async def test_a_post_runs_the_model_and_saves_a_report_with_rendered_numbers(nine_weeks_db: Path) -> None:
    model = FakeModel([LOOK_EVERYWHERE, Turn(calls=[("submit_report", REPORT)])])
    async with service(nine_weeks_db, model) as client:
        started = await client.post(START, params=WEEK)
        assert started.status_code == 202 and started.json()["status"] == "running"
        done = await finished(client, started.json()["id"])
    assert (done["status"], done["model"], done["prompt_version"]) == ("done", "claude-opus-5-5", "3")
    assert done["report"]["rendered"]["summary"] == ("The median wait for a first review rose to 49 hours. Arrivals "
                                                     "held steady.")  # fmt: skip
    assert [(step["kind"], step["tool"]) for step in done["steps"]] == [
        ("model", None), ("tool", "breakdown"), ("tool", "breakdown"), ("tool", "list_pull_requests"),
        ("model", None), ("tool", "submit_report")]  # fmt: skip
    assert done["steps"][0]["input_tokens"] == 2000 and done["cost_usd"] == 0.028


async def test_the_same_post_twice_returns_the_stored_run_without_a_second_model_call(nine_weeks_db: Path) -> None:
    model = FakeModel([Turn(calls=[("submit_report", REPORT)])])  # one turn only: a second run would fail
    async with service(nine_weeks_db, model) as client:
        first = await client.post(START, params=WEEK)
        await finished(client, first.json()["id"])
        again = await client.post(START, params=WEEK)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    assert again.json()["report"]["run"]["kind"] == "model" and len(model.requests) == 1


async def test_no_login_reaches_the_model_or_any_reply(nine_weeks_db: Path) -> None:
    db = sqlite3.connect(nine_weeks_db)
    logins = {login for (login,) in db.execute("SELECT author_login FROM pull_requests UNION "
                                                "SELECT reviewer_login FROM reviews")}  # fmt: skip
    db.close()
    model = FakeModel([LOOK_EVERYWHERE, Turn(calls=[("submit_report", REPORT)])])
    async with service(nine_weeks_db, model) as client:
        started = await client.post(START, params=WEEK)
        done = await finished(client, started.json()["id"])
        again = await client.post(START, params=WEEK)
    sent = json.dumps(model.requests)
    assert logins == {"ana-lima", "ben-osei"} and "reviewer_a" in sent  # the reviewer split was read, by label
    assert [login for login in logins if login in sent or login in json.dumps(done) or login in again.text] == []


async def test_no_model_key_gives_a_template_and_bad_requests_get_errors(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, None) as client:
        started = await client.post(START, params=WEEK)
        done = await finished(client, started.json()["id"])
        unknown = await client.get("/v1/investigations/no-such-run")
        later = await client.post(START, params={"from": "2026-11-16", "to": "2026-11-23"})
        too_short = await client.post(START, params={"from": "2026-11-09", "to": "2026-11-12"})
    assert (done["status"], done["model"], done["report"]["run"]["reason"]) == ("done", "none", "no_model_key")
    assert done["report"]["rendered"]["summary"].startswith("A model did not write this report, because no model key")
    assert [unknown.status_code, later.status_code, too_short.status_code] == [404, 409, 422]
