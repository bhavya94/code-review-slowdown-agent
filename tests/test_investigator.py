"""The harness with the fake model, on conftest.py's nine weeks: the last week's median wait is 49 hours, against 5."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fake_model import FakeModel, Turn

from review_health.agent.investigator import Investigator
from review_health.agent.meter import CostMeter
from review_health.agent.model import ModelError
from review_health.agent.tools import Ledger, Tools
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.signals.periods import Period
from review_health.store.store import Store

SETTINGS = Settings.load({})
REPO, PERIOD = "nordlys-labs/tide", Period(date(2026, 11, 9), date(2026, 11, 16))
WAIT, OPENED = f"median_first_review_wait_hours/all:all/{PERIOD}", f"prs_opened/all:all/{PERIOD}"
GOOD = {
    "summary": f"The median wait for a first review rose to {{{{fact:{WAIT}}}}} against a usual {{{{center:{WAIT}}}}}. "
    "Arrivals held steady.",
    "checks": [{"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Arrivals were usual.",
                "fact_ids": [OPENED]}],
    "likely_cause": "none",
    "meaning": "Authors wait far longer for a first look.",
    "actions": [],
}  # fmt: skip
DIGIT = GOOD | {"meaning": "Authors wait ten times longer, about 44 hours more."}
SUBMIT, LOOK = Turn(calls=[("submit_report", GOOD)]), Turn(calls=[("signal_history", {"signal": "prs_opened"})])


async def investigate(db: Path, turns: list[Turn] | None, spent_before: float = 0.0,
                      **caps: Any) -> tuple[dict[str, Any], FakeModel | None]:  # fmt: skip
    """One run with a fake model, or with none: no key. `caps` override the TOML file's."""
    store = await Store.open(db)
    try:
        findings = FindingService(store, SETTINGS.detector)
        finding = await findings.finding(REPO, PERIOD)
        rules = replace(SETTINGS.agent, **caps)
        meter = CostMeter(rules.prices[rules.model], rules.max_dollars_per_run, rules.max_dollars_total, spent_before)
        model = None if turns is None else FakeModel(turns)
        tools = Tools(findings, finding, PERIOD, Ledger())
        return await Investigator(model, tools, rules, meter).run(finding, PERIOD), model
    finally:
        await store.close()


async def test_a_report_that_passes_is_saved_with_numbers_from_code(nine_weeks_db: Path) -> None:
    look = Turn(calls=[("signal_history", {"signal": "median_first_review_wait_hours"}),
                       ("breakdown", {"signal": "reviews_done", "split": "reviewer"})])  # fmt: skip
    saved, _ = await investigate(nine_weeks_db, [look, SUBMIT])
    assert saved["rendered"]["summary"] == ("The median wait for a first review rose to 49 hours against a usual 5 "
                                            "hours. Arrivals held steady.")  # fmt: skip
    assert saved["report"]["summary"] == GOOD["summary"]  # the model's text keeps its placeholders
    assert (saved["confidence"], saved["confidence_status"]) == (None, "not_calibrated")
    judgment = {"center": 5.0, "score": 44.0, "status": "unusual", "direction": "up"}
    assert saved["evidence"][0] == {"id": WAIT, "value": 49.0, "unit": "hours", "n": 12, "judgment": judgment,
                                    "step": 0, "tool": "first_message"}  # fmt: skip
    run = saved["run"]
    assert (run["kind"], run["reason"], run["model_turns"], run["repairs"]) == ("model", None, 2, 0)
    assert (run["read_tool_calls"], run["submissions"]) == (2, 1)  # the look's two calls, then the one report
    # Two turns of 2,000 input and 300 output tokens: 2 x (2,000 x $4 + 300 x $20) / 1,000,000.
    assert (run["input_tokens"], run["output_tokens"], run["cost_usd"]) == (4000, 600, 0.028)


async def test_an_unknown_tool_and_a_bad_input_come_back_to_the_model(nine_weeks_db: Path) -> None:
    wrong = Turn(calls=[("run_sql", {"query": "SELECT login FROM reviews"}),
                        ("list_pull_requests", {"order": "newest", "limit": 50})])  # fmt: skip
    saved, model = await investigate(nine_weeks_db, [wrong, SUBMIT])
    assert model is not None and saved["run"]["kind"] == "model"
    results = model.requests[1]["messages"][-1]["content"]
    assert [(result["is_error"], result["content"].split(".")[0]) for result in results] == [
        (True, "There is no tool 'run_sql'"), (True, "The input of list_pull_requests is not valid")]  # fmt: skip


@pytest.mark.parametrize(
    ("turns", "spent_before", "caps", "cap"),
    [
        ([LOOK, LOOK, LOOK], 0.0, {"max_turns": 2}, "max_turns"),
        ([Turn(calls=LOOK.calls, seconds=5)], 0.0, {"max_seconds": 0.05}, "max_seconds"),
        ([LOOK, SUBMIT], 0.0, {"max_dollars_per_run": 0.01}, "max_dollars_per_run"),  # the first turn costs $0.014
        ([SUBMIT], 5.0, {}, "max_dollars_total"),  # the store has spent its $5 already
    ],
)
async def test_each_cap_ends_the_run_with_a_template_that_names_it(
    nine_weeks_db: Path, turns: list[Turn], spent_before: float, caps: dict[str, Any], cap: str
) -> None:
    saved, _ = await investigate(nine_weeks_db, turns, spent_before, **caps)
    assert (saved["run"]["kind"], saved["run"]["reason"], saved["report"]["likely_cause"]) == ("template", cap, "none")
    assert saved["report"]["summary"].startswith("A model did not write this report, because the ")


async def test_a_tool_call_past_the_cap_gets_an_error_and_the_run_goes_on(nine_weeks_db: Path) -> None:
    three = Turn(calls=[("signal_history", {"signal": "prs_opened"})] * 3)
    saved, model = await investigate(nine_weeks_db, [three, SUBMIT], max_tool_calls=2)
    assert model is not None and (saved["run"]["kind"], saved["run"]["model_turns"]) == ("model", 2)
    results = model.requests[1]["messages"][-1]["content"]
    assert [result.get("is_error", False) for result in results] == [False, False, True]
    assert results[2]["content"] == "No tool calls are left: the cap is 2. Call submit_report now."
    # The record counts the two calls that ran and the one report, not the call refused at the cap.
    assert (saved["run"]["read_tool_calls"], saved["run"]["submissions"]) == (2, 1)
    # A model that never stops calling tools still meets the cap on turns.
    endless, _ = await investigate(nine_weeks_db, [three, three, three], max_tool_calls=2, max_turns=2)
    assert endless["run"]["reason"] == "max_turns"


async def test_one_failed_check_gets_exactly_one_repair_turn(nine_weeks_db: Path) -> None:
    saved, model = await investigate(nine_weeks_db, [Turn(calls=[("submit_report", DIGIT)]), SUBMIT])
    run = saved["run"]
    assert model is not None and (run["kind"], run["repairs"], run["submissions"]) == ("model", 1, 2)
    repair = model.requests[1]["messages"][-1]["content"][0]
    assert repair["is_error"] and "- meaning has a digit outside a placeholder." in repair["content"]
    assert saved["run"]["checker_errors"][1] == []


async def test_two_failed_checks_give_the_template(nine_weeks_db: Path) -> None:
    saved, _ = await investigate(nine_weeks_db, [Turn(calls=[("submit_report", DIGIT)])] * 2)
    assert (saved["run"]["kind"], saved["run"]["reason"], saved["run"]["repairs"]) == (
        "template",
        "checker_failed_twice",
        2,
    )
    assert "44 hours" not in json.dumps(saved["rendered"])  # the model's failed text never reaches the report


async def test_no_model_key_gives_a_template_from_the_finding_alone(nine_weeks_db: Path) -> None:
    saved, _ = await investigate(nine_weeks_db, None)
    assert saved["report"]["summary"] == (
        "A model did not write this report, because no model key is set. The service marks these signals unusual: "
        "median_first_review_wait_hours is 49 hours against a usual 5 hours, a score of 44. 0 pull requests still "
        "wait for a first review, and 12 are still open.")  # fmt: skip
    assert [fact["id"].split("/")[0] for fact in saved["evidence"]] == [
        "median_first_review_wait_hours", "still_waiting_for_first_review", "still_open"]  # fmt: skip
    assert (saved["run"]["reason"], saved["run"]["model"], saved["run"]["cost_usd"]) == ("no_model_key", None, 0.0)


async def test_a_model_error_or_two_silent_turns_give_a_template(nine_weeks_db: Path) -> None:
    overloaded, _ = await investigate(nine_weeks_db, [Turn(error=ModelError("overloaded", "The API is busy."))])
    silent, model = await investigate(nine_weeks_db, [Turn(text="I think it is reviews."), Turn(text="Done.")])
    assert overloaded["run"]["reason"] == "model_error:overloaded"
    assert "the model call failed (overloaded)" in overloaded["report"]["summary"]
    assert silent["run"]["reason"] == "no_report" and model is not None
    assert model.requests[1]["messages"][-1]["content"].startswith("Call submit_report")  # the one reminder


async def test_the_transcript_holds_what_the_model_wrote_and_exactly_what_it_saw(nine_weeks_db: Path) -> None:
    store = await Store.open(nine_weeks_db)
    try:
        findings = FindingService(store, SETTINGS.detector)
        finding = await findings.finding(REPO, PERIOD)
        rules = SETTINGS.agent
        model = FakeModel([Turn(calls=[("breakdown", {"signal": "reviews_done", "split": "reviewer"}),
                                       ("signal_history", {"signal": "prs_opened"})], text="Reviewers first."),
                           Turn(calls=[("submit_report", DIGIT)]), SUBMIT])  # fmt: skip
        meter = CostMeter(rules.prices[rules.model], rules.max_dollars_per_run, rules.max_dollars_total, 0.0)
        investigator = Investigator(model, Tools(findings, finding, PERIOD, Ledger()), rules, meter)
        await investigator.run(finding, PERIOD)
    finally:
        await store.close()
    said = {step.number: step.transcript for step in investigator.steps}
    looked, repaired = model.requests[1]["messages"][-1]["content"], model.requests[2]["messages"][-1]["content"]
    assert [(step.kind, step.tool) for step in investigator.steps] == [
        ("model", None), ("tool", "breakdown"), ("tool", "signal_history"), ("model", None), ("tool", "submit_report"),
        ("model", None), ("tool", "submit_report")]  # fmt: skip
    assert said[1] == {"text": "Reviewers first.", "calls": [
        {"tool": "breakdown", "input": {"signal": "reviews_done", "split": "reviewer"}},
        {"tool": "signal_history", "input": {"signal": "prs_opened"}}]}  # fmt: skip
    assert [said[2], said[3]] == [{"content": sent["content"], "is_error": False} for sent in looked]
    assert said[4] == {"text": "", "calls": [{"tool": "submit_report", "input": DIGIT}]}
    problem = "meaning has a digit outside a placeholder. Write each number as {{fact:ID}}."
    assert said[5] == {"content": repaired[0]["content"], "is_error": True, "checker_errors": [problem]}
    assert repaired[0]["content"].startswith("The report did not pass the checker.")  # the repair message
    assert said[7] == {"content": None, "is_error": False, "checker_errors": []}  # it passed: nothing went back
