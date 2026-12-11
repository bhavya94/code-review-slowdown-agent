"""The three-way test's arms, with the fake model, on conftest.py's flat twelve weeks."""

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from review_health.agent.model import FakeModel, Turn
from review_health.agent.prompt import PROMPT, first_facts, first_message
from review_health.agent.tools import SPECS
from review_health.bench.config import Case
from review_health.bench.history import History
from review_health.bench.runner import Runner, read_runs
from review_health.bench.three_way import NEW_ARMS, all_facts, prompt, run_case
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.signals.periods import Period
from review_health.store.store import Store

SETTINGS = Settings.load({})
REPO, PERIOD = "nordlys-labs/tide", Period(date(2026, 10, 26), date(2026, 11, 2))
CASE = Case(REPO, PERIOD, "slowdown", {"k": 10.0}, 1)
REVIEWER = f"reviews_done/reviewer:reviewer_a/{PERIOD}"  # a breakdown fact: no first message holds it
TIMING = ("seconds", "wall_seconds")


def report(period: Period) -> dict[str, Any]:
    wait, opened = f"median_first_review_wait_hours/all:all/{period}", f"prs_opened/all:all/{period}"
    return {"summary": f"The median wait rose to {{{{fact:{wait}}}}}.", "likely_cause": "none", "actions": [],
            "meaning": "Authors wait far longer.",
            "checks": [{"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Arrivals were usual.",
                        "fact_ids": [opened]}]}  # fmt: skip


def untimed(node: Any) -> Any:
    """The record without its timings, which differ from one run to the next."""
    if isinstance(node, dict):
        return {key: untimed(value) for key, value in node.items() if key not in TIMING}
    return [untimed(value) for value in node] if isinstance(node, list) else node


def with_reviewer() -> dict[str, Any]:
    cited = report(PERIOD)
    cited["checks"].append({"cause": "one_reviewer_stepped_back", "verdict": "still_possible",
                            "reason": "One reviewer is steady.", "fact_ids": [REVIEWER]})  # fmt: skip
    return cited


@pytest.fixture
async def history(flat_weeks_db: Path) -> AsyncIterator[History]:
    history = History(await Store.open(flat_weeks_db), SETTINGS.detector)
    yield history
    await history.close()


async def test_the_loop_arm_is_the_runners_own_run(history: History, tmp_path: Path) -> None:
    look = Turn(calls=[("breakdown", {"signal": "reviews_done", "split": "reviewer"})])
    script = [look, Turn(calls=[("submit_report", report(PERIOD) | {"meaning": "Authors wait 44 hours more."})]),
              Turn(calls=[("submit_report", with_reviewer())])]  # a look, a failed report, its repair  # fmt: skip
    today, arm = FakeModel(script), FakeModel(script)
    await Runner(history, today, SETTINGS.agent, tmp_path / "runs.jsonl", budget=10.0).run([CASE])
    saved = await run_case(history, arm, SETTINGS.agent, CASE, "loop")
    assert arm.requests == today.requests  # the same system prompt, tools and messages, turn by turn
    assert untimed(saved) == untimed(read_runs(tmp_path / "runs.jsonl")[0]) | {"arm": "loop"}
    assert today.requests[0]["system"] == PROMPT.replace("MAX_TOOL_CALLS", str(SETTINGS.agent.max_tool_calls))
    assert today.requests[0]["tools"] == [spec.name for spec in SPECS]
    finding = await history.finding(CASE)
    assert today.requests[0]["messages"][0]["content"] == first_message(finding, first_facts(finding, PERIOD))
    assert (saved["run"]["model_turns"], saved["run"]["repairs"], saved["run"]["kind"]) == (3, 1, "model")


@pytest.mark.parametrize("arm", NEW_ARMS)
async def test_a_new_arm_offers_only_submit_report(history: History, arm: str) -> None:
    look = Turn(calls=[("signal_history", {"signal": "prs_opened"})])
    model = FakeModel([look, Turn(calls=[("submit_report", report(PERIOD))])])
    saved = await run_case(history, model, SETTINGS.agent, CASE, arm)
    assert [request["tools"] for request in model.requests] == [["submit_report"], ["submit_report"]]
    assert model.requests[0]["system"] == prompt(arm)
    refused = model.requests[1]["messages"][-1]["content"][0]  # a read tool is not offered, so the call is refused
    assert (refused["is_error"], refused["content"]) == (True, "There is no tool 'signal_history'. The tools are "
                                                               "submit_report.")  # fmt: skip
    assert (saved["arm"], saved["run"]["kind"], saved["run"]["read_tool_calls"]) == (arm, "model", 1)


@pytest.mark.parametrize("arm", NEW_ARMS)
def test_a_new_arms_prompt_differs_only_in_its_lines_about_tools(arm: str) -> None:
    before, tools, after = PROMPT.partition("## Causes")[0].partition("## Tools")[0], "## Tools", "## Causes"
    swapped = prompt(arm)
    assert swapped.startswith(before + tools) and swapped.endswith(PROMPT[PROMPT.index(after) :])
    assert "signal_history" not in swapped.partition(after)[0] and "MAX_TOOL_CALLS" not in swapped


@pytest.mark.parametrize("arm", NEW_ARMS)
async def test_the_checker_and_its_one_repair_still_apply(history: History, arm: str) -> None:
    digit = Turn(calls=[("submit_report", report(PERIOD) | {"meaning": "Authors wait 44 hours more."})])
    good = Turn(calls=[("submit_report", report(PERIOD))])
    repaired = await run_case(history, FakeModel([digit, good]), SETTINGS.agent, CASE, arm)
    run = repaired["run"]
    assert (run["kind"], run["model_turns"], run["submissions"], run["repairs"]) == ("model", 2, 2, 1)
    failed = await run_case(history, FakeModel([digit, digit]), SETTINGS.agent, CASE, arm)
    assert (failed["run"]["kind"], failed["run"]["reason"]) == ("template", "checker_failed_twice")


async def test_all_facts_holds_every_fact_the_read_tools_could_return(history: History) -> None:
    store = await history.scratch(CASE)
    try:
        findings = FindingService(store, history.rules)
        finding = await findings.finding(REPO, PERIOD)
        facts, message = await all_facts(findings, finding, PERIOD)
        rows = await findings.pull_requests(REPO, PERIOD)
    finally:
        await store.close()
    shown = first_facts(finding, PERIOD)
    assert message.startswith(first_message(finding, shown) + "\n") and facts[: len(shown)] == shown
    ids = [fact.id for fact in facts]
    assert len(ids) == len(set(ids)) and all(f"\n{fact_id} | " in message for fact_id in ids)
    baselines = 13 * 8
    # Breakdowns: 11 pull request groups x 4 signals, 11 shares of opened, and 2 reviewers x 2 facts.
    assert len(facts) == len(shown) + baselines + 11 * 4 + 11 + 2 * 2 + 3 * min(len(rows), 60)
    assert len(rows) == 24 and f"pull request {rows[0].number}: merged; docs_only false" in message


async def test_an_all_facts_report_cites_a_breakdown_with_no_tool_call(history: History) -> None:
    model = FakeModel([Turn(calls=[("submit_report", with_reviewer())])])
    saved = await run_case(history, model, SETTINGS.agent, CASE, "all_facts")
    assert (saved["run"]["kind"], saved["run"]["model_turns"], saved["run"]["read_tool_calls"]) == ("model", 1, 0)
    assert {"id": REVIEWER, "step": 0, "tool": "first_message"}.items() <= saved["evidence"][-1].items()
    only = await run_case(history, FakeModel([Turn(calls=[("submit_report", with_reviewer())])] * 2),
                          SETTINGS.agent, CASE, "finding_only")  # fmt: skip
    assert only["run"]["checker_errors"][0] == [f"checks[1] cites {REVIEWER}, which no tool returned."]
