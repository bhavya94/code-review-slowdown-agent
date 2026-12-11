"""The demo: the committed snapshot of astral-sh/uv and its stored real report, loaded as `make demo` loads them."""

import asyncio
import subprocess
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from review_health.api.app import create_app
from review_health.cli import main
from review_health.config import Settings

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT, STORED = ROOT / "bench" / "snapshots" / "astral-sh__uv.jsonl.gz", ROOT / "demo" / "investigation.json"
PERIOD = {"from": "2026-11-10", "to": "2026-11-24"}


@pytest.fixture
def demo_db(tmp_path: Path) -> Path:
    path = tmp_path / "demo.db"
    for command in (["snapshot", "load", str(SNAPSHOT)], ["investigation", "load", str(STORED)]):
        with pytest.raises(SystemExit) as exit_code:
            main(["--database", str(path), *command])
        assert exit_code.value.code == 0
    return path


async def test_the_demo_marks_the_period_and_returns_the_stored_report_with_its_evidence(demo_db: Path) -> None:
    app = create_app(replace(Settings.load({}), database_path=demo_db))  # no token and no model key, as in the demo
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            finding = (await client.get("/v1/repos/astral-sh/uv/review-health", params=PERIOD)).json()
            runs = (await client.get("/v1/repos/astral-sh/uv/review-health/investigations", params=PERIOD)).json()
            stored = (await client.get(runs[0]["link"])).json()
    signals = {entry["signal"]: entry for entry in finding["signals"]}
    assert finding["headline"] == "median_first_review_wait_hours"
    assert [(name, entry["direction"], entry["shown"]["fact"], entry["shown"]["center"])
            for name, entry in signals.items() if entry["status"] == "unusual"] == [
        ("median_first_review_wait_hours", "up", "20.75 hours", "1.76 hours"),
        ("bot_review_share", "up", "84%", "5%")]  # fmt: skip
    assert [(run["model"], run["prompt_version"], run["status"]) for run in runs] == [("claude-opus-5-5", "4", "done")]
    report = stored["report"]
    assert (report["run"]["kind"], report["run"]["submissions"]) == ("model", 1)  # a model wrote it; it passed at once
    assert report["rendered"]["likely_cause"] == "bots_reviewed_instead"
    evidence = {item["id"]: item for item in report["evidence"]}
    cited = {fact for check in report["report"]["checks"] for fact in check["fact_ids"]}
    assert cited and cited <= evidence.keys()
    tools = {step["number"]: step["tool"] for step in stored["steps"]} | {0: "first_message"}
    assert all(tools[item["step"]] == item["tool"] and item["shown"]["fact"] for item in evidence.values())


async def test_the_page_gets_every_figure_of_the_finding_and_the_run_as_text(demo_db: Path) -> None:
    app = create_app(replace(Settings.load({}), database_path=demo_db))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            finding = (await client.get("/v1/repos/astral-sh/uv/review-health", params=PERIOD)).json()
            runs = (await client.get("/v1/repos/astral-sh/uv/review-health/investigations", params=PERIOD)).json()
            stored = (await client.get(runs[0]["link"])).json()
    assert finding["shown"] == {"still_waiting_for_first_review": "13", "still_open": "15", "unusual": "2",
                                "pull_requests": "5,187", "reviews": "8,533"}  # fmt: skip
    report = stored["report"]
    assert report["run"]["shown"] == {"seconds": "29.1 s", "cost": "$0.136", "model_turns": "2",
                                      "read_tool_calls": "5", "submissions": "1", "repairs": "0",
                                      "input_tokens": "12,877", "output_tokens": "3,246"}  # fmt: skip
    assert (report["confidence"], report["shown"]) == (0.4545, {"confidence": "45%"})
    assert [step["shown"] for step in stored["steps"]][:2] == [{"seconds": "7.7 s", "facts": "0"},
                                                               {"seconds": "0.1 s", "facts": "6"}]  # fmt: skip
    assert all(step["shown"]["facts"] == str(len(step["fact_ids"])) for step in stored["steps"])


async def test_after_the_button_with_no_key_the_list_still_marks_the_report_that_a_model_wrote(demo_db: Path) -> None:
    app = create_app(replace(Settings.load({}), database_path=demo_db))
    path = "/v1/repos/astral-sh/uv/review-health/investigations"
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            started = (await client.post(path, params=PERIOD)).json()  # the button, on a server with no key
            task = app.state.investigations.task(started["id"])
            if task:
                await asyncio.wait_for(task, timeout=5)
            runs = (await client.get(path, params=PERIOD)).json()
    # Newest first, so the template comes first. The page opens the first run whose report a model wrote.
    assert [(run["model"], run["status"], run["report_kind"]) for run in runs] == [
        ("none", "done", "template"), ("claude-opus-5-5", "done", "model")]  # fmt: skip


def test_make_demo_serves_on_the_port_that_it_is_given_and_links_to_it() -> None:
    for port, extra in (("8000", []), ("8010", ["PORT=8010"])):  # the default, then a port that the user gives
        dry = subprocess.run(["make", "-n", "demo", *extra], cwd=ROOT, capture_output=True, text=True, check=True)
        assert f"http://127.0.0.1:{port}/?repo=" in dry.stdout and dry.stdout.rstrip().endswith(f"serve --port {port}")
