"""What the model is told, and the template report that code writes without it."""

import hashlib
from datetime import date
from pathlib import Path

from review_health.agent.causes import CAUSES
from review_health.agent.prompt import PROMPT, PROMPT_VERSION, first_facts, first_message
from review_health.agent.template import template_report
from review_health.agent.tools import SPECS
from review_health.config import Settings
from review_health.finding.service import Finding, FindingService
from review_health.signals.definitions import SIGNALS
from review_health.signals.periods import Period
from review_health.store.store import Store

REPO, PERIOD = "nordlys-labs/tide", Period(date(2026, 11, 9), date(2026, 11, 16))


async def nine_weeks_finding(db: Path) -> Finding:
    store = await Store.open(db)
    try:
        return await FindingService(store, Settings.load({}).detector).finding(REPO, PERIOD)
    finally:
        await store.close()


def test_the_prompt_version_changes_with_the_prompt() -> None:
    # An investigation is unique on its prompt version. A new prompt with an old version would return old reports.
    digest = hashlib.sha256(PROMPT.encode()).hexdigest()[:12]
    assert (PROMPT_VERSION, digest) == ("4", "586ede6f5e50"), "Change PROMPT_VERSION, then pin the new digest here."


def test_the_prompt_names_every_cause_every_tool_and_every_signal_that_code_knows() -> None:
    assert [cause for cause in CAUSES if f"`{cause}`" not in PROMPT] == []
    assert [spec.name for spec in SPECS if f"`{spec.name}`" not in PROMPT] == []
    signals = PROMPT.split("## Signals")[1].split("## Tools")[0]  # version 4: what each signal counts
    assert [signal for signal in SIGNALS if f"`{signal}`" not in signals] == []


async def test_the_first_message_gives_the_finding_as_judged_facts(nine_weeks_db: Path) -> None:
    finding = await nine_weeks_finding(nine_weeks_db)
    message = first_message(finding, first_facts(finding, PERIOD)).splitlines()
    facts = [line for line in message if line.count(" | ") >= 3 and not line.startswith("The finding")]
    assert len(facts) == 15  # 13 signals, then the two caveats
    assert "median_first_review_wait_hours/all:all/2026-11-09..2026-11-16 | 49.0 | hours | 12 | 5.0 | 44.0 | unusual " \
           "| up" in facts  # fmt: skip
    assert facts[-2:] == ["still_waiting_for_first_review/all:all/2026-11-09..2026-11-16 | 0 | count | 0",
                          "still_open/all:all/2026-11-09..2026-11-16 | 12 | count | 12"]  # fmt: skip
    text = "\n".join(message)
    assert "2026-09-14" not in text and "ana-lima" not in text and "ben-osei" not in text  # no baseline, no login


async def test_the_template_report_comes_from_the_finding_alone(nine_weeks_db: Path) -> None:
    report, cited = template_report(await nine_weeks_finding(nine_weeks_db), PERIOD, "max_turns")
    assert report == {
        "summary": "A model did not write this report, because the run hit its cap on model turns. The service marks "
        "these signals unusual: median_first_review_wait_hours is 49 hours against a usual 5 hours, a score of 44. "
        "0 pull requests still wait for a first review, and 12 are still open.",
        "checks": [], "likely_cause": "none", "actions": [],
        "meaning": "No cause was checked. The facts below are the service's own.",
    }  # fmt: skip
    assert [fact_id.split("/")[0] for fact_id in cited] == [
        "median_first_review_wait_hours", "still_waiting_for_first_review", "still_open"]  # fmt: skip
