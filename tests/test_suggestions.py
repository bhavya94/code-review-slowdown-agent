"""Periods to offer: the last 2 weeks and 30 days, and up to two 14-day periods whose wait is unusual."""

from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from review_health.api.app import create_app
from review_health.cli import main
from review_health.config import Settings
from review_health.finding.suggestions import candidates, label
from review_health.signals.periods import Period

UV = Path(__file__).resolve().parents[1] / "bench" / "snapshots" / "astral-sh__uv.jsonl.gz"


@pytest.fixture
def uv_db(tmp_path: Path) -> Path:
    path = tmp_path / "uv.db"
    with pytest.raises(SystemExit) as exit_code:
        main(["--database", str(path), "snapshot", "load", str(UV)])
    assert exit_code.value.code == 0
    return path


async def suggestions(database: Path, repo: str) -> httpx.Response:
    app = create_app(replace(Settings.load({}), database_path=database))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            return await client.get(f"/v1/repos/{repo}/suggestions")


async def test_the_demo_store_suggests_the_demo_period_among_two_newest_first(uv_db: Path) -> None:
    reply = await suggestions(uv_db, "astral-sh/uv")
    slower = "first reviews far slower than usual"
    assert reply.status_code == 200 and reply.json()["repo"] == "astral-sh/uv"
    assert reply.json()["periods"] == [
        {"from": "2026-11-24", "to": "2026-12-08", "label": "Nov 24 to Dec 8", "why": slower, "suggested": True},
        {"from": "2026-11-10", "to": "2026-11-24", "label": "Nov 10 to Nov 24", "why": slower, "suggested": True},
        {"from": "2026-11-25", "to": "2026-12-09", "label": "Last 2 weeks", "why": None, "suggested": False},
        {"from": "2026-11-09", "to": "2026-12-09", "label": "Last 30 days", "why": None, "suggested": False},
    ]


async def test_a_repository_that_is_not_stored_gets_not_covered(uv_db: Path) -> None:
    reply = await suggestions(uv_db, "pallets/flask")
    assert (reply.status_code, reply.json()["error"]["code"]) == (409, "not_covered")
    assert reply.json()["error"]["details"] == {"covered_from": None, "synced_through": None}


async def test_a_store_too_short_for_any_baseline_offers_nothing(nine_weeks_db: Path) -> None:
    reply = await suggestions(nine_weeks_db, "nordlys-labs/tide")  # 9 weeks: less than the 18 that 14 days need
    assert reply.json() == {"repo": "nordlys-labs/tide", "periods": []}


def test_the_candidates_end_by_the_sync_and_the_oldest_baseline_starts_on_the_first_whole_day() -> None:
    found = candidates(datetime(2026, 1, 1, 9, 30, tzinfo=UTC), datetime(2026, 6, 1, 12, 0, tzinfo=UTC))
    assert found[0] == Period(date(2026, 5, 18), date(2026, 6, 1))  # the sync's own day ends the newest
    assert found[-1].baseline()[0].start == date(2026, 1, 2)  # 9:30 on Jan 1 leaves Jan 1 short
    assert all((newer.end - older.end).days == 1 for newer, older in zip(found, found[1:], strict=False))
    assert label(Period(date(2026, 9, 18), date(2026, 10, 2))) == "Sep 18 to Oct 2"
