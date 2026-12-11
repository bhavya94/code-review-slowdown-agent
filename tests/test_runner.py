"""The paid runner with the fake model, on conftest.py's flat twelve weeks: it stores, skips and keeps its budget."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModel, Turn

from review_health.agent.model import ModelError
from review_health.bench.config import Case
from review_health.bench.history import History
from review_health.bench.runner import Runner, agreement, draw, read_runs
from review_health.config import Settings
from review_health.signals.periods import Period
from review_health.store.store import Store

SETTINGS = Settings.load({})
REPO = "nordlys-labs/tide"
WEEKS = [Period(date(2026, 10, 26), date(2026, 11, 2)), Period(date(2026, 11, 2), date(2026, 11, 9)),
         Period(date(2026, 11, 9), date(2026, 11, 16))]  # fmt: skip
CASES = [Case(REPO, week, "slowdown", {"k": 10.0}, 1) for week in WEEKS]


def report(period: Period) -> dict[str, Any]:
    wait, opened = f"median_first_review_wait_hours/all:all/{period}", f"prs_opened/all:all/{period}"
    return {"summary": f"The median wait rose to {{{{fact:{wait}}}}}.", "likely_cause": "none", "actions": [],
            "meaning": "Authors wait far longer.",
            "checks": [{"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Arrivals were usual.",
                        "fact_ids": [opened]}]}  # fmt: skip


def turns(*periods: Period, look: bool = True) -> list[Turn]:
    """Per run: one look at the reviewer split, then a report. Each turn costs $0.014: 2,000 tokens in, 300 out."""
    split = Turn(calls=[("breakdown", {"signal": "reviews_done", "split": "reviewer"})])
    scripted = []
    for period in periods:
        scripted += [split] if look else []
        scripted.append(Turn(calls=[("submit_report", report(period))]))
    return scripted


@pytest.fixture
async def history(flat_weeks_db: Path) -> AsyncIterator[History]:
    history = History(await Store.open(flat_weeks_db), SETTINGS.detector)
    yield history
    await history.close()


async def test_the_runner_stores_each_run_and_skips_a_stored_one(history: History, tmp_path: Path) -> None:
    runs = tmp_path / "runs.jsonl"
    first = Runner(history, FakeModel(turns(*WEEKS[:2])), SETTINGS.agent, runs, budget=10.0)
    assert [outcome.saved is not None for outcome in await first.run(CASES[:2])] == [True, True]
    stored = read_runs(runs)
    assert [(run["case"], run["model"], run["prompt_version"], run["repeat"]) for run in stored] == [
        (CASES[0].id, "claude-opus-5-5", "4", 1), (CASES[1].id, "claude-opus-5-5", "4", 1)]  # fmt: skip
    assert stored[0]["report"]["likely_cause"] == "none" and stored[0]["run"]["cost_usd"] == 0.028  # two turns
    model = FakeModel(turns(WEEKS[2]))
    again = await Runner(history, model, SETTINGS.agent, runs, budget=10.0).run(CASES)
    assert [outcome.saved is not None for outcome in again] == [False, False, True]  # only the third runs
    assert len(model.requests) == 2 and len(read_runs(runs)) == 3


async def test_a_stored_run_holds_labels_and_never_a_login(history: History, tmp_path: Path) -> None:
    runs, cited = tmp_path / "runs.jsonl", report(WEEKS[0])
    reviewer = f"reviews_done/reviewer:reviewer_a/{WEEKS[0]}"
    cited["checks"].append({"cause": "one_reviewer_stepped_back", "verdict": "still_possible",
                            "reason": "One reviewer is steady.", "fact_ids": [reviewer]})  # fmt: skip
    look = Turn(calls=[("breakdown", {"signal": "reviews_done", "split": "reviewer"})])
    model = FakeModel([look, Turn(calls=[("submit_report", cited)])])
    await Runner(history, model, SETTINGS.agent, runs, budget=10.0).run(CASES[:1])
    text = runs.read_text()
    assert "ana-lima" not in text and "ben-osei" not in text and "cara-diaz" not in text
    assert [fact["id"] for fact in read_runs(runs)[0]["evidence"]][-1] == reviewer  # the label, not the login


async def test_the_runner_stops_before_a_run_that_could_pass_the_budget(history: History, tmp_path: Path) -> None:
    rules = replace(SETTINGS.agent, max_dollars_per_run=0.01)  # so the most one run could cost is $0.02
    runner = Runner(history, FakeModel(turns(*WEEKS, look=False)), rules, tmp_path / "runs.jsonl", budget=0.035)
    outcomes = await runner.run(CASES)
    # Each run is one turn, $0.014. Before the first: $0 + $0.02 fits $0.035. Before the second: $0.014 + $0.02 fits.
    # Before the third: $0.028 + $0.02 = $0.048 could pass $0.035, so it does not start.
    assert (len(outcomes), runner.stopped_at) == (2, CASES[2])
    assert runner.spent == pytest.approx(0.028)


async def test_a_run_that_ended_on_a_model_error_runs_again(history: History, tmp_path: Path) -> None:
    runs = tmp_path / "runs.jsonl"
    await Runner(history, FakeModel([Turn(error=ModelError("overloaded", "busy"))]), SETTINGS.agent, runs, 10.0).run(
        CASES[:1]
    )
    assert read_runs(runs)[0]["run"]["reason"] == "model_error:overloaded"
    again = await Runner(history, FakeModel(turns(WEEKS[0])), SETTINGS.agent, runs, 10.0).run(CASES[:1])
    assert again[0].saved is not None and again[0].saved["run"]["kind"] == "model"


def test_a_paid_set_draws_flagged_cases_and_all_restraint_cases() -> None:
    week = WEEKS[0]
    cases = [Case(REPO, week, "slowdown", {"k": k}, 1) for k in (1.5, 3.0)] + [
        Case(REPO, replace(week), plant, {}, 1) for plant in ("reviewer_out", "none", "sample_shrunk")]  # fmt: skip
    flagged = {cases[0].id, cases[1].id}  # both slowdowns; reviewer_out is not flagged
    chosen = draw(cases, flagged, seed=1)
    # The slowdown at 3x only; no reviewer_out, since it is not flagged; none and sample_shrunk whether flagged or not.
    assert [case.id for case in chosen] == [cases[1].id, cases[3].id, cases[4].id]
    assert draw(cases, flagged, seed=1) == chosen and agreement(chosen, seed=1) == agreement(chosen, seed=1)
