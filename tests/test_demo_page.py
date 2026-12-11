"""The demo script's store: a full baseline, an unusual period, and the fake model's report, saved as written."""

import importlib.util
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import httpx

from review_health.api.app import create_app
from review_health.config import Settings
from review_health.store.records import Investigation
from review_health.store.store import Store

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_page.py"


def demo_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_page", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_demo_store_holds_an_unusual_period_and_the_fake_model_report(tmp_path: Path) -> None:
    demo = demo_script()
    settings = replace(Settings.load({}), database_path=tmp_path / "demo.db")
    await demo.build(settings.database_path, settings)
    store = await Store.open(settings.database_path)  # a template run that a reader saved with the button
    pressed = datetime(2026, 12, 9, tzinfo=UTC)
    await store.upsert([Investigation("7c1e4a0b9d2f4e6a8b3c5d7e9f1a2b4c", demo.REPO, str(demo.PERIOD),
                                      demo.SYNCED_THROUGH, "none", "3", "done", pressed)])  # fmt: skip
    await store.close()
    await demo.build(settings.database_path, settings)  # a second build starts from scratch: the run is gone
    app, period = create_app(settings), {"from": str(demo.PERIOD.start), "to": str(demo.PERIOD.end)}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            finding = (await client.get(f"/v1/repos/{demo.REPO}/review-health", params=period)).json()
            runs = (await client.get(f"/v1/repos/{demo.REPO}/review-health/investigations", params=period)).json()
            report = (await client.get(runs[0]["link"])).json()["report"]
    statuses = {entry["signal"]: entry["status"] for entry in finding["signals"]}
    assert (finding["headline"], statuses["reviews_done"], statuses["issues_opened"]) == (
        "median_first_review_wait_hours", "usual", "not_available")  # fmt: skip
    assert [(run["model"], run["status"]) for run in runs] == [("fake-model", "done")]
    assert (report["run"]["kind"], report["rendered"]["likely_cause"]) == ("model", "one_reviewer_stepped_back")
