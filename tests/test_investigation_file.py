"""An investigation file: a finished run leaves one store and comes back unchanged into a store of the same sync."""

import asyncio
import json
import shutil
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from review_health.agent.model import FakeModel, Turn
from review_health.agent.registry import Investigations
from review_health.cli import main
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.signals.periods import Period
from review_health.store.records import Investigation, StepRecord, TranscriptEntry
from review_health.store.store import Store

SETTINGS = Settings.load({})
REPO, PERIOD = "nordlys-labs/tide", Period(date(2026, 11, 9), date(2026, 11, 16))  # conftest.py's nine weeks
WAIT, OPENED = (f"{signal}/all:all/{PERIOD}" for signal in ("median_first_review_wait_hours", "prs_opened"))
REPORT = {
    "summary": f"The median wait for a first review rose to {{{{fact:{WAIT}}}}}. Arrivals held steady.",
    "checks": [{"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Arrivals were usual.",
                "fact_ids": [OPENED]}],
    "likely_cause": "none", "meaning": "Authors wait far longer for a first look.", "actions": [],
}  # fmt: skip


@pytest.fixture
async def finished(nine_weeks_db: Path, tmp_path: Path) -> str:
    """First a copy of the nine weeks, `copy.db`, with no investigation. Then the fake model's run in the original:
    one tool call and a report. Returns the run's ID."""
    shutil.copy(nine_weeks_db, tmp_path / "copy.db")
    model = FakeModel([Turn(calls=[("signal_history", {"signal": "prs_opened"})]),
                       Turn(calls=[("submit_report", REPORT)])])  # fmt: skip
    store = await Store.open(nine_weeks_db)
    try:
        investigations = Investigations(store, FindingService(store, SETTINGS.detector), model, SETTINGS.agent)
        run, _ = await investigations.start(REPO, PERIOD)
        await asyncio.wait_for(investigations.task(run.id) or asyncio.sleep(0), timeout=5)
    finally:
        await store.close()
    return run.id


async def stored(db: Path, investigation_id: str) -> tuple[Investigation | None, list[StepRecord]]:
    store = await Store.open(db)
    try:
        return await store.read_investigation(investigation_id), await store.read_steps(investigation_id)
    finally:
        await store.close()


async def change_sync(db: Path, **changes: Any) -> None:
    store = await Store.open(db)
    try:
        state = await store.read_sync_state(REPO)
        assert state is not None
        await store.upsert([replace(state, **changes)])
    finally:
        await store.close()


def cli(*argv: str) -> int | str | None:
    with pytest.raises(SystemExit) as exit_code:
        main(list(argv))
    return exit_code.value.code


def test_an_exported_investigation_loads_unchanged(
    finished: str, nine_weeks_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file, copy = tmp_path / "investigation.json", tmp_path / "copy.db"
    assert cli("--database", str(nine_weeks_db), "investigation", "export", finished, str(file)) == 0
    assert cli("--database", str(copy), "investigation", "load", str(file)) == 0
    assert cli("--database", str(copy), "investigation", "load", str(file)) == 2  # a second load is refused
    out = capsys.readouterr().out.splitlines()
    assert out == [f"{REPO} {PERIOD}: wrote investigation {finished} by claude-opus-5-5, prompt version 4, 4 steps, "
                   "$0.028", out[0].replace("wrote", "loaded"),
                   "The store holds this investigation already: the same period, sync, model and prompt."]  # fmt: skip
    original, loaded = asyncio.run(stored(nine_weeks_db, finished)), asyncio.run(stored(copy, finished))
    assert loaded == original
    run, steps = loaded
    assert run and run.status == "done" and [(step.kind, step.tool) for step in steps] == [
        ("model", None), ("tool", "signal_history"), ("model", None), ("tool", "submit_report")]  # fmt: skip
    written = json.loads(file.read_text())["investigation"]["report"]  # JSON a reader can read, not escaped text
    assert (written["run"]["kind"], written["rendered"]["likely_cause"]) == ("model", "none")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (None, f"The store does not hold {REPO}. Load its snapshot first."),
        ({"synced_through": datetime(2026, 11, 21, tzinfo=UTC)},
         f"The investigation read {REPO} synced through 2026-11-20T00:00:00Z, but the store holds it synced through "
         "2026-11-21T00:00:00Z."),
        ({"covered_from": PERIOD.start_at},
         f"The store covers {REPO} from 2026-11-09T00:00:00Z to 2026-11-20T00:00:00Z: not the period {PERIOD} and "
         "its 8 baseline periods."),
    ],
    ids=["another repository", "another sync time", "a period not covered"],
)  # fmt: skip
def test_a_file_that_does_not_match_the_store_is_refused(
    finished: str, nine_weeks_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    changes: dict[str, Any] | None, message: str,
) -> None:  # fmt: skip
    file, target = tmp_path / "investigation.json", tmp_path / ("copy.db" if changes else "empty.db")
    assert cli("--database", str(nine_weeks_db), "investigation", "export", finished, str(file)) == 0
    if changes:
        asyncio.run(change_sync(target, **changes))
    assert cli("--database", str(target), "investigation", "load", str(file)) == 2
    assert capsys.readouterr().out.splitlines()[-1] == message
    assert asyncio.run(stored(target, finished)) == (None, [])


def test_the_file_carries_the_transcript_and_a_file_of_format_1_still_loads(
    finished: str, nine_weeks_db: Path, tmp_path: Path
) -> None:
    file, copy, old = tmp_path / "investigation.json", tmp_path / "copy.db", tmp_path / "old.json"
    shutil.copy(copy, tmp_path / "second.db")
    assert cli("--database", str(nine_weeks_db), "investigation", "export", finished, str(file)) == 0
    body = json.loads(file.read_text())
    assert body["format"] == 2 and [entry["number"] for entry in body["transcript"]] == [1, 2, 3, 4]
    assert body["transcript"][1]["content"]["is_error"] is False  # JSON a reader can read, not escaped text
    old.write_text(json.dumps({key: value for key, value in body.items() if key != "transcript"} | {"format": 1}))
    assert cli("--database", str(copy), "investigation", "load", str(old)) == 0
    assert asyncio.run(stored(copy, finished)) == asyncio.run(stored(nine_weeks_db, finished))
    assert asyncio.run(transcript(copy, finished)) == []
    assert cli("--database", str(tmp_path / "second.db"), "investigation", "load", str(file)) == 0
    assert asyncio.run(transcript(tmp_path / "second.db", finished)) == asyncio.run(transcript(nine_weeks_db, finished))


async def transcript(db: Path, investigation_id: str) -> list[TranscriptEntry]:
    store = await Store.open(db)
    try:
        return await store.read_transcript(investigation_id)
    finally:
        await store.close()
