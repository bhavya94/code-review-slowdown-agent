"""Confidence: of bench reports with similar evidence, the share that named the right cause.

Code computes a report's evidence key from the typed report and its cited facts, never from the model's words. The
bench fits a table of keys on its tuning runs, and the service looks a report's key up. Planted problems are simpler
than real ones, so the figure says how often the agent was right on the bench, not how often it is right on a real
period.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from review_health.agent.causes import CAUSES
from review_health.agent.render import shown
from review_health.agent.report import Report
from review_health.config import DEFAULT_CONFIG
from review_health.finding.facts import Fact, JudgedFact

TABLE = DEFAULT_CONFIG.with_name("confidence.json")
TEMPLATE = "code wrote this report, so it has no confidence"
NO_TABLE = "no bench table covers this model and prompt version"
NO_BIN = "no bench report had similar evidence"


def uncalibrated(why: str) -> str:
    """The note of a report with no confidence: one sentence that says why."""
    return f"Not calibrated: {why}."


def calibrated(entry: Mapping[str, float]) -> str:
    """The note of a report with a confidence: the figure as a percent, the counts behind it, and its limit."""
    return (f"{shown(entry['confidence'], 'share')}: of {int(entry['runs'])} bench reports with similar evidence, "
            f"{int(entry['right'])} named the planted cause. The bench uses planted problems, which are simpler than "
            "real ones.")  # fmt: skip


def strength(report: Report, facts: Mapping[str, Fact], threshold: float) -> str:
    """Three bins. `no_cause`: the report names none. `weak`: the strongest cited fact that shows the named cause has
    |score| below twice the threshold. `strong`: at or above it."""
    if report.likely_cause == "none":
        return "no_cause"
    cause = CAUSES[report.likely_cause]
    cited = [facts.get(fact_id) for check in report.checks if check.cause == cause.id and check.verdict == "supported"
             for fact_id in check.fact_ids]  # fmt: skip
    shown = [
        fact for fact in cited if isinstance(fact, JudgedFact) and cause.is_about(fact) and cause.shows(fact, facts)
    ]
    strongest = max((abs(fact.score or 0.0) for fact in shown), default=0.0)
    return "strong" if strongest >= 2 * threshold else "weak"


def supported(report: Report, facts: Mapping[str, Fact], threshold: float) -> str:
    """The other key, named before any fit: how many causes the report marks supported. `none`, `one` or `several`."""
    count = len({check.cause for check in report.checks if check.verdict == "supported"})
    return "none" if count == 0 else "one" if count == 1 else "several"


KEYS: dict[str, Callable[[Report, Mapping[str, Fact], float], str]] = {"strength": strength, "supported": supported}


@dataclass(frozen=True)
class ConfidenceTable:
    """The bench's fitted table. Per model and prompt version: the tuning runs' share right, and per bin the runs,
    the right ones, and the confidence (right + 1) / (runs + 2)."""

    key: str
    threshold: float
    tables: dict[str, dict[str, Any]]  # by "model prompt_version": base_rate, and bins by name

    @classmethod
    def load(cls, path: Path = TABLE) -> Self | None:
        """The table, or None when the bench has fitted none."""
        return cls(**json.loads(path.read_text())) if path.exists() else None

    def to_json(self) -> dict[str, Any]:
        return {"key": self.key, "threshold": self.threshold, "tables": self.tables}

    def lookup(
        self, model: str, prompt_version: str, report: Report, facts: Mapping[str, Fact]
    ) -> tuple[float | None, str]:
        """The confidence of a report from this model and prompt version, or None, and the note that code writes."""
        table = self.tables.get(f"{model} {prompt_version}")
        if table is None:
            return None, uncalibrated(NO_TABLE)
        entry = table["bins"].get(KEYS[self.key](report, facts, self.threshold))
        if entry is None:
            return None, uncalibrated(NO_BIN)
        return float(entry["confidence"]), calibrated(entry)
