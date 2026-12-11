import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from review_health.agent.render import shown
from review_health.api.app import create_app
from review_health.config import Settings
from review_health.store.records import PullRequest
from review_health.store.store import Store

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


async def test_the_api_reference_shows_the_real_error_shape_and_the_finding_fields(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db) as client:
        document = (await client.get("/openapi.json")).json()
        finding = await client.get(FINDING, params=WEEK)
        refused = await client.get(FINDING, params={"from": "2026-11-09", "to": "2026-11-12"})
    schemas = document["components"]["schemas"]

    def fields(schema: dict[str, Any]) -> set[str]:
        return set(schemas[schema["$ref"].rsplit("/", 1)[1]]["properties"])

    replies = document["paths"]["/v1/repos/{owner}/{repo}/review-health"]["get"]["responses"]
    error = replies["422"]["content"]["application/json"]["schema"]
    assert (refused.status_code, fields(error), set(refused.json())) == (422, {"error"}, {"error"})
    assert fields(schemas[error["$ref"].rsplit("/", 1)[1]]["properties"]["error"]) == set(refused.json()["error"])
    assert fields(replies["200"]["content"]["application/json"]["schema"]) == set(finding.json())
    documented = {response["content"]["application/json"]["schema"]["$ref"] for path in document["paths"].values()
                  for operation in path.values() for status, response in operation["responses"].items()
                  if status[0] in "45"}  # fmt: skip
    assert documented == {error["$ref"]} and "HTTPValidationError" not in schemas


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


async def test_a_period_whose_baseline_starts_before_the_store_says_how_much_history_to_sync(
    nine_weeks_db: Path,
) -> None:
    async with service(nine_weeks_db) as client:
        reply = await client.get(FINDING, params={"from": "2026-11-02", "to": "2026-11-16"})  # 14 days
    message = reply.json()["error"]["message"]
    days = int(match[1]) if (match := re.search(r"--history-days (\d+)", message)) else 0
    first = datetime(2026, 7, 13, tzinfo=UTC)  # 8 times 14 days before the period: before the store's 2026-09-14
    assert (reply.status_code, "into a new store" in message) == (409, True)
    assert datetime.now(UTC) - timedelta(days=days) <= first < datetime.now(UTC) - timedelta(days=days - 1)


def strings(fact: dict[str, Any], center: float | None = None, score: float | None = None) -> dict[str, str]:
    """What the renderer writes for a fact: its value and its n, and its center and score when it has them."""
    found = {"fact": shown(fact["value"], fact["unit"]), "n": shown(fact["n"], "count")}
    found |= {"center": shown(center, fact["unit"])} if center is not None else {}
    return found | ({"score": shown(score, "count")} if score is not None else {})


async def test_each_fact_of_the_finding_comes_with_the_renderers_strings(nine_weeks_db: Path) -> None:
    store = await Store.open(nine_weeks_db)  # issues turned off: the two issue signals are not available
    state = await store.read_sync_state("nordlys-labs/tide")
    assert state is not None
    await store.upsert([replace(state, has_issues=False)])
    await store.close()
    async with service(nine_weeks_db) as client:
        finding = (await client.get(FINDING, params=WEEK)).json()
    signals = {entry["signal"]: entry for entry in finding["signals"]}
    assert [entry["signal"] for entry in finding["signals"]
            if entry["shown"] != strings(entry["fact"], entry["center"], entry["score"])] == []  # fmt: skip
    assert [past for entry in finding["signals"] for past in entry["baseline"] if past["shown"] != strings(past)] == []
    assert signals["median_first_review_wait_hours"]["shown"] == {"fact": "49 hours", "n": "12", "center": "5 hours",
                                                                  "score": "44"}  # fmt: skip
    assert signals["median_first_review_wait_hours"]["baseline"][0]["shown"] == {"fact": "5 hours", "n": "12"}
    assert (signals["issues_opened"]["status"], signals["issues_opened"]["shown"]) == (
        "not_available", {"fact": "not available", "n": "0"})  # fmt: skip


async def test_each_pull_request_row_comes_with_its_size_and_its_wait_as_shown(nine_weeks_db: Path) -> None:
    opened = datetime(2026, 11, 13, 9, tzinfo=UTC)  # in the week, with no review by the sync: it still waits
    store = await Store.open(nine_weeks_db)
    await store.upsert([PullRequest("nordlys-labs/tide", 9300, "ana-lima", True, False, "OPEN", opened, opened, None,
                                    None, opened, 0, 0, 1, False, False)])  # fmt: skip
    await store.close()
    async with service(nine_weeks_db) as client:
        rows = (await client.get(ROWS, params=WEEK)).json()
    waits = {row["number"]: row["first_review_wait_hours"] for row in rows}
    expected = [{"size": shown(row["size"], "lines")} | ({"first_review_wait_hours": shown(waits[row["number"]],
                "hours")} if waits[row["number"]] is not None else {}) for row in rows]  # fmt: skip
    assert [row["shown"] for row in rows] == expected
    assert (rows[0]["shown"], rows[-1]["shown"]) == ({"size": "25 lines", "first_review_wait_hours": "48 hours"},
                                                     {"size": "0 lines"})  # fmt: skip
