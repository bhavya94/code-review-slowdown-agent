"""The four tools and the ledger, on conftest.py's nine weeks: the last week's first reviews take 48 to 50 hours."""

import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import get_args

import pytest

from review_health.agent.tools import Ledger, SignalName, SplitSignal, Tools
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.signals.definitions import SIGNALS
from review_health.signals.periods import Period
from review_health.signals.splits import SPLITS
from review_health.store.store import Store

REPO = "nordlys-labs/tide"
PERIOD = Period(date(2026, 11, 9), date(2026, 11, 16))
WEEK = "2026-11-09..2026-11-16"


@pytest.fixture
async def tools(nine_weeks_db: Path) -> AsyncIterator[Tools]:
    store = await Store.open(nine_weeks_db)
    findings = FindingService(store, Settings.load({}).detector)
    yield Tools(findings, await findings.finding(REPO, PERIOD), PERIOD, Ledger())
    await store.close()


def test_the_typed_inputs_name_every_signal_and_every_split_signal() -> None:
    assert set(get_args(SignalName)) == set(SIGNALS)
    assert set(get_args(SplitSignal)) == {signal for signals in SPLITS.values() for signal in signals}


async def test_signal_history_returns_the_judged_period_and_its_baseline(tools: Tools) -> None:
    result = await tools.call("signal_history", {"signal": "median_first_review_wait_hours"}, step=2)
    facts = json.loads(result.content)
    assert len(facts) == 9 and result.error is None
    assert facts[0] == {"id": f"median_first_review_wait_hours/all:all/{WEEK}", "value": 49.0, "unit": "hours", "n": 12,
                        "center": 5.0, "score": 44.0, "status": "unusual", "direction": "up"}  # fmt: skip
    assert (
        facts[1]["id"] == "median_first_review_wait_hours/all:all/2026-09-14..2026-09-21" and "status" not in facts[1]
    )
    assert tools.ledger.sources[facts[1]["id"]] == (2, "signal_history")


async def test_list_pull_requests_gives_each_number_as_a_fact(tools: Tools) -> None:
    result = await tools.call("list_pull_requests", {"order": "longest_wait", "limit": 2}, step=1)
    rows = json.loads(result.content)
    # The 3rd and 6th pull requests of the week wait 50 hours, the longest; a tie goes to the lower number.
    assert [row["facts"][0]["id"] for row in rows] == [f"first_review_wait_hours/pr:{n}/{WEEK}" for n in (9098, 9101)]
    assert rows[0] == {
        "facts": [{"id": f"first_review_wait_hours/pr:9098/{WEEK}", "value": 50.0, "unit": "hours", "n": 1},
                  {"id": f"time_to_merge_hours/pr:9098/{WEEK}", "value": None, "unit": "hours", "n": 1},
                  {"id": f"size_lines/pr:9098/{WEEK}", "value": 25, "unit": "lines", "n": 1}],
        "state": "OPEN", "docs_only": False, "touches_tests": False, "still_waits": False,
    }  # fmt: skip
    assert len(tools.ledger.facts) == 6 and "ana-lima" not in result.content


async def test_an_unknown_tool_and_bad_inputs_come_back_as_errors(tools: Tools) -> None:
    unknown = await tools.call("run_sql", {"query": "SELECT 1"}, step=1)
    too_many = await tools.call("list_pull_requests", {"order": "newest", "limit": 50}, step=2)
    wrong_pair = await tools.call("breakdown", {"signal": "median_first_review_wait_hours", "split": "reviewer"}, 3)
    extra = await tools.call("signal_history", {"signal": "prs_opened", "periods": 20}, step=4)
    assert unknown.error == "There is no tool 'run_sql'. The tools are signal_history, breakdown, " \
        "list_pull_requests, submit_report."  # fmt: skip
    assert too_many.error is not None and "limit: Input should be less than or equal to 20" in too_many.error
    assert wrong_pair.error is not None and "the split reviewer applies to reviews_done only" in wrong_pair.error
    assert extra.error is not None and "periods: Extra inputs are not permitted" in extra.error
    assert tools.ledger.facts == {}


async def test_breakdown_labels_reviewers_and_submit_report_carries_the_report(tools: Tools) -> None:
    result = await tools.call("breakdown", {"signal": "reviews_done", "split": "reviewer"}, step=1)
    assert result.fact_ids == (
        f"reviews_done/reviewer:reviewer_a/{WEEK}",
        f"share_of_reviews/reviewer:reviewer_a/{WEEK}",
    )
    assert "ben-osei" not in result.content
    report = {"summary": "S. T.", "checks": [], "likely_cause": "none", "meaning": "M.", "actions": []}
    submitted = await tools.call("submit_report", report, step=2)
    assert submitted.report is not None and submitted.report.likely_cause == "none"
