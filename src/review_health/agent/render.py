"""The renderer: code puts each number into the report's text, in place of its placeholder."""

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


def thousands(count: int) -> str:
    """A count of records or tokens as a reader sees it: 5,187."""
    return f"{count:,}"


def shown_strings(fact: Fact) -> dict[str, str]:
    """What each placeholder kind of `fact` becomes: `fact` and `n` always, `center` and `score` when it has them."""
    strings = {"fact": shown(fact.value, fact.unit), "n": shown(fact.n, "count")}
    if isinstance(fact, JudgedFact) and fact.center is not None:
        strings["center"] = shown(fact.center, fact.unit)
    if isinstance(fact, JudgedFact) and fact.score is not None:
        strings["score"] = shown(fact.score, "count")
    return strings


def shown_in_evidence(item: Mapping[str, Any]) -> dict[str, str]:
    """`shown_strings` for one evidence item of a saved report, which holds a fact's fields and its judgment."""
    plain, judgment = Fact(item["id"], item["value"], item["unit"], item["n"]), item["judgment"]
    return shown_strings(plain if judgment is None else JudgedFact(**vars(plain), **judgment))


def render_text(text: str, facts: Mapping[str, Fact]) -> str:
    """Fill each placeholder. Run it only on a report that passed the checker: it knows every ID, and it refuses a
    center or a score that a fact does not have."""
    return PLACEHOLDER.sub(lambda match: shown_strings(facts[match[2]])[match[1]], text)


def render(report: Report, facts: Mapping[str, Fact]) -> dict[str, Any]:
    """The report with every placeholder filled, in the same shape."""
    body = report.model_dump()
    body["summary"], body["meaning"] = render_text(report.summary, facts), render_text(report.meaning, facts)
    body["actions"] = [render_text(action, facts) for action in report.actions]
    for entry, check in zip(body["checks"], report.checks, strict=True):
        entry["reason"] = render_text(check.reason, facts)
    return body
