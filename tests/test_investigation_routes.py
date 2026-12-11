"""The investigation routes, from POST to a saved report, with the fake model on conftest.py's nine weeks."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fake_model import FakeModel, Turn

from review_health.agent.checker import PLACEHOLDER
from review_health.agent.confidence import calibrated
from review_health.agent.model import ModelError
from review_health.api.app import create_app
from review_health.config import Settings
from review_health.store.records import Investigation, TranscriptEntry
from review_health.store.store import Store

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
    assert (done["status"], done["model"], done["prompt_version"]) == ("done", "claude-opus-5-5", "4")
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


async def test_a_post_while_the_run_goes_on_returns_the_running_run(nine_weeks_db: Path) -> None:
    model = FakeModel([Turn(calls=[("submit_report", REPORT)], seconds=0.3)])
    async with service(nine_weeks_db, model) as client:
        first = await client.post(START, params=WEEK)
        again = await client.post(START, params=WEEK)
        await finished(client, first.json()["id"])
    assert (again.status_code, again.json()["id"], again.json()["status"]) == (200, first.json()["id"], "running")
    assert len(model.requests) == 1


async def test_a_run_that_ended_in_the_template_is_replaced_and_its_cost_still_counts(nine_weeks_db: Path) -> None:
    model = FakeModel([Turn(), Turn(), Turn(calls=[("submit_report", REPORT)])])  # two silent turns end the first run
    async with service(nine_weeks_db, model) as client:
        first = await finished(client, (await client.post(START, params=WEEK)).json()["id"])
        again = await client.post(START, params=WEEK)
        second = await finished(client, again.json()["id"])
        spent = await client._transport.app.state.store.spent_dollars()  # type: ignore[attr-defined]
    assert (first["status"], first["report"]["run"]["reason"], first["cost_usd"]) == ("done", "no_report", 0.028)
    assert (again.status_code, second["id"], second["status"], second["report"]["run"]["kind"]) == (
        202, first["id"], "done", "model")  # fmt: skip
    assert (second["report"]["run"]["cost_usd"], second["cost_usd"], spent) == (0.014, 0.042, 0.042)


async def test_an_interrupted_or_failed_run_starts_again_under_its_id(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, FakeModel([Turn(seconds=30)])) as client:
        cut = (await client.post(START, params=WEEK)).json()["id"]  # the service stops while the model works
    model = FakeModel([Turn(error=ModelError("overloaded", "Busy.")), Turn(calls=[("submit_report", REPORT)])])
    async with service(nine_weeks_db, model) as client:
        interrupted = (await client.get(f"/v1/investigations/{cut}")).json()["status"]
        retried = await client.post(START, params=WEEK)
        failed = await finished(client, retried.json()["id"])
        again = await client.post(START, params=WEEK)
        done = await finished(client, again.json()["id"])
    assert (interrupted, retried.status_code, failed["id"], failed["status"]) == ("interrupted", 202, cut, "failed")
    assert (again.status_code, done["id"], done["status"], done["report"]["run"]["kind"]) == (202, cut, "done", "model")


async def test_a_post_from_a_page_on_another_site_gets_403_and_starts_no_run(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, None) as client:
        foreign = await client.post(START, params=WEEK, headers={"Origin": "https://example.org"})
        listed = (await client.get(START, params=WEEK)).json()
        own = await client.post(START, params=WEEK, headers={"Origin": "http://service"})  # the service's own page
        await finished(client, own.json()["id"])
        bare = await client.post(START, params=WEEK)  # curl or a script sends no Origin
    assert (foreign.status_code, foreign.json()["error"]["code"], listed) == (403, "foreign_origin", [])
    assert (own.status_code, bare.status_code) == (202, 202)  # with no model key, the template starts again


async def test_the_api_reference_names_each_field_of_the_investigation(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, None) as client:
        done = await finished(client, (await client.post(START, params=WEEK)).json()["id"])
        document = (await client.get("/openapi.json")).json()
    reply = document["paths"]["/v1/investigations/{investigation_id}"]["get"]["responses"]["200"]
    name = reply["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
    assert set(document["components"]["schemas"][name]["properties"]) == set(done)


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


async def test_the_list_is_empty_before_a_run_and_holds_the_run_after(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, None) as client:
        before = await client.get(START, params=WEEK)
        started = await client.post(START, params=WEEK)
        run_id = (await finished(client, started.json()["id"]))["id"]
        after = await client.get(START, params=WEEK)
        never_synced = await client.get("/v1/repos/nordlys-labs/ebb/review-health/investigations", params=WEEK)
    assert (before.status_code, before.json(), never_synced.json()) == (200, [], [])
    assert [(run["id"], run["status"], run["model"], run["link"]) for run in after.json()] == [
        (run_id, "done", "none", f"/v1/investigations/{run_id}")
    ]
    assert "report" not in after.json()[0] and "summary" not in after.text


async def test_the_list_holds_only_the_period_newest_first(nine_weeks_db: Path) -> None:
    def run(run_id: str, period: str, model: str, hour: int) -> Investigation:
        synced, started = datetime(2026, 11, 20, tzinfo=UTC), datetime(2026, 11, 21, hour, tzinfo=UTC)
        report = json.dumps({"report": {}, "run": {"kind": "template" if model == "none" else "model"}})
        return Investigation(run_id, "nordlys-labs/tide", period, synced, model, "3", "done", started,
                             started + timedelta(seconds=31), 0.15, report)  # fmt: skip

    store = await Store.open(nine_weeks_db)
    await store.upsert([run("5d0c1e7a9b2f4c3d8e6a1b0c9d8e7f6a", "2026-11-09..2026-11-16", "claude-opus-5-5", 11),
                        run("0b8e2f4a6c1d3e5f7a9b0c2d4e6f8a1b", "2026-11-09..2026-11-16", "none", 9),
                        run("9a7c5e3b1d0f2a4c6e8b0d1f3a5c7e9b", "2026-11-02..2026-11-09", "none", 10)])  # fmt: skip
    await store.close()
    async with service(nine_weeks_db, None) as client:
        listed = (await client.get(START, params=WEEK)).json()
    assert [(item["id"][:4], item["model"]) for item in listed] == [("5d0c", "claude-opus-5-5"), ("0b8e", "none")]
    assert listed[1] == {"id": "0b8e2f4a6c1d3e5f7a9b0c2d4e6f8a1b", "status": "done", "model": "none",
                         "prompt_version": "3", "started_at": "2026-11-21T09:00:00Z",
                         "finished_at": "2026-11-21T09:00:31Z", "cost_usd": 0.15, "report_kind": "template",
                         "link": "/v1/investigations/0b8e2f4a6c1d3e5f7a9b0c2d4e6f8a1b"}  # fmt: skip


async def test_the_list_refuses_bad_dates(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, None) as client:
        too_short = await client.get(START, params={"from": "2026-11-09", "to": "2026-11-12"})
        no_such_day = await client.get(START, params={"from": "2026-11-31", "to": "2026-12-07"})
    assert [(reply.status_code, reply.json()["error"]["code"]) for reply in (too_short, no_such_day)] == [
        (422, "invalid_period"), (422, "invalid_request")]  # fmt: skip


async def test_each_evidence_item_shows_the_text_that_the_renderer_wrote(nine_weeks_db: Path) -> None:
    longest = "first_review_wait_hours/pr:9098/2026-11-09..2026-11-16"
    report = {**REPORT,
              "summary": f"The median wait rose to {{{{fact:{WAIT}}}}} from a usual {{{{center:{WAIT}}}}}, a score of "
                         f"{{{{score:{WAIT}}}}} over {{{{n:{WAIT}}}}} pull requests.",
              "actions": [f"Look first at the pull request that waited {{{{fact:{longest}}}}}."]}  # fmt: skip
    model = FakeModel([Turn(calls=[("list_pull_requests", {"order": "longest_wait", "limit": 1})]),
                       Turn(calls=[("submit_report", report)])])  # fmt: skip
    async with service(nine_weeks_db, model) as client:
        started = await client.post(START, params=WEEK)
        saved = (await finished(client, started.json()["id"]))["report"]
    shown = {item["id"]: item["shown"] for item in saved["evidence"]}

    def texts(body: dict[str, Any]) -> list[str]:
        return [body["summary"], *(check["reason"] for check in body["checks"]), body["meaning"], *body["actions"]]

    # What a page does: each placeholder becomes its fact's shown string for that kind.
    filled = [PLACEHOLDER.sub(lambda match: shown[match[2]][match[1]], text) for text in texts(saved["report"])]
    assert filled == texts(saved["rendered"]) and saved["run"]["kind"] == "model"
    assert shown[WAIT] == {"fact": "49 hours", "n": "12", "center": "5 hours", "score": "44"}
    assert shown[longest] == {"fact": "50 hours", "n": "1"}  # a plain fact has no center and no score


async def test_the_confidence_fields_of_a_stored_report_reach_the_reply_as_written(nine_weeks_db: Path) -> None:
    async with service(nine_weeks_db, None) as client:
        started = await client.post(START, params=WEEK)
        template = (await finished(client, started.json()["id"]))["report"]
        store = client._transport.app.state.store  # type: ignore[attr-defined]
        run = await store.read_investigation(started.json()["id"])
        figure = {"confidence": 0.4545, "confidence_status": "calibrated_on_planted_problems",
                  "confidence_note": calibrated({"confidence": 0.4545, "runs": 9, "right": 4})}  # fmt: skip
        await store.upsert([replace(run, report=json.dumps(json.loads(run.report) | figure))])  # as a calibrated run
        stored = (await client.get(f"/v1/investigations/{run.id}")).json()["report"]
    assert (template["confidence"], template["confidence_status"], type(template["confidence_note"])) == (
        None, "not_calibrated", str)  # fmt: skip
    assert {key: stored[key] for key in figure} == figure and stored["confidence_note"].startswith("45%: of 9 bench")


async def test_the_transcript_comes_in_step_order_and_holds_no_login(nine_weeks_db: Path) -> None:
    db = sqlite3.connect(nine_weeks_db)
    logins = {login for (login,) in db.execute("SELECT author_login FROM pull_requests UNION "
                                                "SELECT reviewer_login FROM reviews")}  # fmt: skip
    db.close()
    model = FakeModel([LOOK_EVERYWHERE, Turn(calls=[("submit_report", REPORT)], text="Done looking.")])
    async with service(nine_weeks_db, model) as client:
        done = await finished(client, (await client.post(START, params=WEEK)).json()["id"])
    transcript, steps = done["transcript"], done["steps"]
    assert [(entry["number"], entry["kind"], entry["tool"]) for entry in transcript] == [
        (step["number"], step["kind"], step["tool"]) for step in steps]  # fmt: skip
    assert [len(entry["calls"]) for entry in transcript if entry["kind"] == "model"] == [3, 1]
    assert transcript[-2]["text"] == "Done looking."
    text = json.dumps(transcript)
    assert logins == {"ana-lima", "ben-osei"} and "reviewer_a" in text  # the reviewer split was read, by label
    assert [login for login in logins if login in text] == []
    assert "signature" not in text and "thinking" not in text


async def test_a_transcript_entry_saved_after_the_steps_were_read_waits_for_the_next_read(nine_weeks_db: Path) -> None:
    model = FakeModel([Turn(calls=[("submit_report", REPORT)])])
    async with service(nine_weeks_db, model) as client:
        done = await finished(client, (await client.post(START, params=WEEK)).json()["id"])
        store = client._transport.app.state.store  # type: ignore[attr-defined]
        await store.upsert([TranscriptEntry(done["id"], 3, '{"text": "", "calls": []}')])  # no step 3 is saved yet
        again = await client.get(f"/v1/investigations/{done['id']}")
    assert again.status_code == 200
    assert [entry["number"] for entry in again.json()["transcript"]] == [step["number"] for step in done["steps"]]
