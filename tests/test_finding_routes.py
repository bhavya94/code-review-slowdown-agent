from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx

from review_health.api.app import create_app
from review_health.config import Settings

FINDING = "/v1/repos/nordlys-labs/tide/review-health"
ROWS = "/v1/repos/nordlys-labs/tide/pull-requests"
WEEK = {"from": "2026-11-09", "to": "2026-11-16"}


@asynccontextmanager
async def service(database: Path, watch: float | None = None) -> AsyncIterator[httpx.AsyncClient]:
    """The app on `database`. `watch` replaces the TOML file's watch level."""
    settings = Settings.load({})
    detector = replace(settings.detector, watch=settings.detector.watch if watch is None else watch)
    app = create_app(replace(settings, database_path=database, detector=detector))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            yield client


async def test_the_finding_route_returns_facts_and_the_headline(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db) as client:
        reply = await client.get(FINDING, params=WEEK)
    finding = reply.json()
    assert reply.status_code == 200
    assert (finding["headline"], finding["baseline"][0]) == ("median_first_review_wait_hours", "2026-09-14..2026-09-21")
    wait = next(entry for entry in finding["signals"] if entry["signal"] == "median_first_review_wait_hours")
    assert wait["fact"] == {"id": "median_first_review_wait_hours/all:all/2026-11-09..2026-11-16", "value": 49.0,
                            "unit": "hours", "n": 12}  # fmt: skip
    assert len(finding["signals"]) == 13 and "members" not in reply.text


async def test_a_score_past_the_watch_level_comes_back_borderline(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db) as client:
        usual = {
            entry["signal"]: entry["status"] for entry in (await client.get(FINDING, params=WEEK)).json()["signals"]
        }
    async with service(nine_weeks_db, watch=0.5) as client:
        watched = (await client.get(FINDING, params=WEEK)).json()
    # Review pairs fell from 12 to 10: (10 - 12) / 3 = -0.67, short of 2.0 but past a watch level of 0.5.
    statuses = {entry["signal"]: entry["status"] for entry in watched["signals"]}
    assert (usual["reviews_done"], statuses["reviews_done"]) == ("usual", "borderline")
    assert watched["headline"] == "median_first_review_wait_hours"  # a borderline signal is never the headline


async def test_the_pull_request_rows_hold_the_waits_and_no_login(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db) as client:
        rows = (await client.get(ROWS, params=WEEK)).json()
    assert len(rows) == 12
    assert [row["first_review_wait_hours"] for row in rows[:3]] == [48.0, 49.0, 50.0]
    assert rows[0]["opened_for_review_at"] == "2026-11-09T10:00:00Z"
    assert not any("login" in key or "author" in key or "reviewer" in key for row in rows for key in row)


async def test_bad_dates_get_422_and_an_uncovered_period_gets_409(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db) as client:
        too_short = await client.get(FINDING, params={"from": "2026-11-09", "to": "2026-11-12"})
        no_such_day = await client.get(FINDING, params={"from": "2026-11-31", "to": "2026-12-07"})
        later = await client.get(FINDING, params={"from": "2026-11-16", "to": "2026-11-23"})
        never_synced = await client.get("/v1/repos/pallets/flask/pull-requests", params=WEEK)
    assert (too_short.status_code, too_short.json()["error"]["code"]) == (422, "invalid_period")
    assert (no_such_day.status_code, no_such_day.json()["error"]["code"]) == (422, "invalid_request")
    assert (later.status_code, later.json()["error"]["code"]) == (409, "not_covered")
    assert later.json()["error"]["details"]["synced_through"] == "2026-11-20T00:00:00Z"
    assert never_synced.status_code == 409
    assert never_synced.json()["error"]["details"] == {"covered_from": None, "synced_through": None}
