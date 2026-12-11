"""Confidence: the evidence key, the lookup in the service, and the fit and the Brier score, worked by hand."""

from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from review_health.agent.confidence import ConfidenceTable, strength, supported
from review_health.agent.investigator import Investigator
from review_health.agent.meter import CostMeter
from review_health.agent.model import FakeModel, Turn
from review_health.agent.report import Report
from review_health.agent.tools import Ledger, Tools
from review_health.bench.confidence import brier, facts_of, fit
from review_health.config import Settings
from review_health.finding.facts import JudgedFact
from review_health.finding.service import FindingService
from review_health.signals.periods import Period
from review_health.store.store import Store

SETTINGS = Settings.load({})
REPO, PERIOD = "nordlys-labs/tide", Period(date(2026, 11, 9), date(2026, 11, 16))  # conftest.py's nine weeks
OPENED = f"prs_opened/all:all/{PERIOD}"
GOOD = {"summary": "The wait rose.", "likely_cause": "none", "meaning": "Authors wait longer.", "actions": [],
        "checks": [{"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Arrivals were usual.",
                    "fact_ids": [OPENED]}]}  # fmt: skip
BOTS = f"bot_review_share/all:all/{PERIOD}"
TABLE = ConfidenceTable("strength", 3.5, {"claude-opus-5-5 4": {"base_rate": 0.6, "bins": {
    "no_cause": {"runs": 10, "right": 7, "confidence": 0.6667},
    "weak": {"runs": 4, "right": 1, "confidence": 0.3333},
    "strong": {"runs": 8, "right": 7, "confidence": 0.8}}}})  # fmt: skip


def bots_report(score: float) -> tuple[Report, dict[str, JudgedFact]]:
    fact = JudgedFact(BOTS, 0.84, "share", 120, 0.04, score, "unusual", "up")
    report = Report.model_validate(GOOD | {"likely_cause": "bots_reviewed_instead", "checks": [
        {"cause": "bots_reviewed_instead", "verdict": "supported", "reason": "Bots wrote most reviews.",
         "fact_ids": [BOTS]}]})  # fmt: skip
    return report, {BOTS: fact}


def test_the_evidence_key_comes_from_the_report_and_its_facts() -> None:
    # Twice the threshold of 3.5 is 7: a supporting fact at 6.9 is weak, at 7.0 strong.
    assert strength(*bots_report(6.9), 3.5) == "weak" and strength(*bots_report(7.0), 3.5) == "strong"
    assert strength(Report.model_validate(GOOD), {}, 3.5) == "no_cause"
    assert supported(*bots_report(7.0), 3.5) == "one" and supported(Report.model_validate(GOOD), {}, 3.5) == "none"


def test_a_known_table_gives_a_known_figure_and_an_unknown_model_gives_null() -> None:
    assert TABLE.lookup("claude-opus-5-5", "4", *bots_report(16.0)) == (0.8, (
        "80%: of 8 bench reports with similar evidence, 7 named the planted cause. The bench uses planted problems, "
        "which are simpler than real ones."))  # fmt: skip
    assert TABLE.lookup("claude-opus-5-5", "4", Report.model_validate(GOOD), {})[0] == 0.6667
    unknown = (None, "Not calibrated: no bench table covers this model and prompt version.")
    assert TABLE.lookup("claude-sonnet-5-5", "4", *bots_report(16.0)) == unknown
    assert TABLE.lookup("claude-opus-5-5", "3", *bots_report(16.0)) == unknown
    no_bin = replace(TABLE, tables={"claude-opus-5-5 4": {"base_rate": 0.6, "bins": {}}})
    assert no_bin.lookup("claude-opus-5-5", "4", *bots_report(16.0)) == (
        None, "Not calibrated: no bench report had similar evidence.")  # fmt: skip


async def investigate(db: Path, turns: list[Turn] | None) -> dict[str, Any]:
    store = await Store.open(db)
    try:
        findings = FindingService(store, SETTINGS.detector)
        finding = await findings.finding(REPO, PERIOD)
        rules = SETTINGS.agent
        meter = CostMeter(rules.prices[rules.model], rules.max_dollars_per_run, rules.max_dollars_total, 0.0)
        model = None if turns is None else FakeModel(turns)
        tools = Tools(findings, finding, PERIOD, Ledger())
        return await Investigator(model, tools, rules, meter, confidence=TABLE).run(finding, PERIOD)
    finally:
        await store.close()


async def test_a_saved_report_gets_its_confidence_and_a_template_stays_null(nine_weeks_db: Path) -> None:
    saved = await investigate(nine_weeks_db, [Turn(calls=[("submit_report", GOOD)])])
    assert (saved["confidence"], saved["confidence_status"]) == (0.6667, "calibrated_on_planted_problems")
    # The note uses the renderer's own form of a share: 0.6667 is 67%.
    assert saved["confidence_note"].startswith("67%: of 10 bench reports with similar evidence, 7 named the planted")
    template = await investigate(nine_weeks_db, None)  # no model key: the template report
    assert (template["confidence"], template["confidence_status"], template["confidence_note"]) == (
        None, "not_calibrated", "Not calibrated: code wrote this report, so it has no confidence.")  # fmt: skip


def test_the_fit_and_the_brier_score_by_hand() -> None:
    pairs = [("strong", True)] * 3 + [("strong", False), ("no_cause", True), ("no_cause", False)]
    fitted = fit(pairs)
    # strong: 3 right of 4, so (3 + 1) / (4 + 2). no_cause: 1 of 2, so (1 + 1) / (2 + 2). 4 of 6 right in all.
    assert fitted["base_rate"] == 0.6667
    assert fitted["bins"] == {"no_cause": {"runs": 2, "right": 1, "confidence": 0.5},
                              "strong": {"runs": 4, "right": 3, "confidence": 0.6667}}  # fmt: skip
    # Three right at 0.6667: 0.1111 each. One wrong at 0.6667: 0.4444. Two at 0.5: 0.25 each. The mean is 1.2777 / 6.
    assert sum(brier(fitted, pairs)) / len(pairs) == pytest.approx(1.27775 / 6, abs=1e-4)
    assert brier(fitted, [("weak", True)]) == [0.25]  # a bin no tuning run reached states 0.5


def test_a_stored_run_gives_back_its_cited_facts() -> None:
    evidence = [{"id": BOTS, "value": 0.84, "unit": "share", "n": 120, "step": 1, "tool": "signal_history",
                 "judgment": {"center": 0.04, "score": 16.0, "status": "unusual", "direction": "up"}}]  # fmt: skip
    assert facts_of({"evidence": evidence}) == {BOTS: replace(bots_report(16.0)[1][BOTS])}
