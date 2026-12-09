"""The template report: code writes it from the finding alone when the model cannot be used, or fails twice."""

from typing import Any

from review_health.agent.render import shown
from review_health.finding.facts import fact_id
from review_health.finding.service import Finding
from review_health.signals.periods import Period

WHY = {
    "no_model_key": "no model key is set",
    "max_tool_calls": "the run hit its cap on tool calls",
    "max_turns": "the run hit its cap on model turns",
    "max_seconds": "the run hit its cap on wall time",
    "max_dollars_per_run": "the run hit its dollar cap",
    "max_dollars_total": "the store hit its dollar cap",
    "checker_failed_twice": "the model's report failed the checker twice",
    "no_report": "the model stopped without a report",
    "model_refused": "the model declined the request",
}


def template_report(finding: Finding, period: Period, reason: str) -> tuple[dict[str, Any], list[str]]:
    """The report, already in plain text, and the IDs of the facts it cites. Every number in it comes from code."""
    why = WHY.get(reason) or f"the model call failed ({reason.removeprefix('model_error:')})"
    unusual = [entry for entry in finding.signals if entry.status == "unusual"]
    parts = [f"{entry.signal} is {shown(entry.fact.value, entry.fact.unit)} against a usual "
             f"{shown(entry.center, entry.fact.unit)}, a score of {entry.score}" for entry in unusual]  # fmt: skip
    found = f"The service marks these signals unusual: {'; '.join(parts)}." if unusual else "No signal is unusual."
    waiting, still_open = finding.caveats["still_waiting_for_first_review"], finding.caveats["still_open"]
    summary = (f"A model did not write this report, because {why}. {found} {waiting} pull requests still wait for a "
               f"first review, and {still_open} are still open.")  # fmt: skip
    report = {"summary": summary, "checks": [], "likely_cause": "none",
              "meaning": "No cause was checked. The facts below are the service's own.", "actions": []}  # fmt: skip
    caveat_ids = [fact_id(name, period) for name in finding.caveats]
    return report, [entry.fact.id for entry in unusual] + caveat_ids
