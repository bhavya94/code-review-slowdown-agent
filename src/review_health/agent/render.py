"""The renderer: code puts each number into the report's text, in place of its placeholder."""

import re
from collections.abc import Mapping
from typing import Any

from review_health.agent.checker import PLACEHOLDER
from review_health.agent.report import Report
from review_health.finding.facts import Fact, JudgedFact

UNITS = {"hours": " hours", "lines": " lines", "count": ""}


def shown(value: float | None, unit: str) -> str:
    """A value as a reader sees it: 20.75 hours, 84%, 57, 120 lines."""
    if value is None:
        return "not available"
    if unit == "share":
        return f"{value:.0%}"
    return f"{value:.2f}".rstrip("0").rstrip(".") + UNITS.get(unit, f" {unit}")


def render_text(text: str, facts: Mapping[str, Fact]) -> str:
    """Fill each placeholder. Run it only on a report that passed the checker, which knows every ID."""

    def fill(match: re.Match[str]) -> str:
        kind, fact = match[1], facts[match[2]]
        if kind == "fact":
            return shown(fact.value, fact.unit)
        if kind == "n":
            return shown(fact.n, "count")
        assert isinstance(fact, JudgedFact)  # the checker refuses a center or a score of a plain fact
        return shown(fact.center, fact.unit) if kind == "center" else shown(fact.score, "count")

    return PLACEHOLDER.sub(fill, text)


def render(report: Report, facts: Mapping[str, Fact]) -> dict[str, Any]:
    """The report with every placeholder filled, in the same shape."""
    body = report.model_dump()
    body["summary"], body["meaning"] = render_text(report.summary, facts), render_text(report.meaning, facts)
    body["actions"] = [render_text(action, facts) for action in report.actions]
    for entry, check in zip(body["checks"], report.checks, strict=True):
        entry["reason"] = render_text(check.reason, facts)
    return body
