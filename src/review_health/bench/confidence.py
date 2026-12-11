"""The confidence table: fitted on the tuning runs, then checked on the held-out runs. Neither needs a model.

Only model reports count. A template report has no confidence: the service always leaves it null.
"""

from dataclasses import dataclass
from typing import Any

from review_health.agent.confidence import KEYS, ConfidenceTable
from review_health.agent.report import Report
from review_health.bench.config import Case
from review_health.bench.scores import right
from review_health.bench.stats import Share, mean, share
from review_health.finding.facts import Fact, JudgedFact


def facts_of(run: dict[str, Any]) -> dict[str, Fact]:
    """The cited facts of a stored run, from its evidence chain."""
    facts: dict[str, Fact] = {}
    for item in run["evidence"]:
        plain = Fact(item["id"], item["value"], item["unit"], item["n"])
        judgment = item["judgment"]
        facts[plain.id] = JudgedFact(*vars(plain).values(), **judgment) if judgment else plain
    return facts


def graded(runs: list[tuple[Case, dict[str, Any]]], key: str, threshold: float) -> list[tuple[str, bool]]:
    """Each model report's bin under the key, and whether it named the right cause."""
    reports = [(case, run, Report.model_validate(run["report"])) for case, run in runs if run["run"]["kind"] == "model"]
    return [
        (KEYS[key](report, facts_of(run), threshold), right(case, report.likely_cause)) for case, run, report in reports
    ]


def fit(pairs: list[tuple[str, bool]]) -> dict[str, Any]:
    """Per bin: the runs, the right ones, and (right + 1) / (runs + 2). And the share right over all of them."""
    bins: dict[str, dict[str, float]] = {}
    for name, hit in pairs:
        entry = bins.setdefault(name, {"runs": 0, "right": 0})
        entry["runs"], entry["right"] = entry["runs"] + 1, entry["right"] + hit
    for entry in bins.values():
        entry["confidence"] = round((entry["right"] + 1) / (entry["runs"] + 2), 4)
    base = sum(hit for _, hit in pairs) / len(pairs) if pairs else 0.5
    return {"base_rate": round(base, 4), "bins": dict(sorted(bins.items()))}


def stated(table: dict[str, Any], name: str) -> float:
    """A bin's confidence. A bin that no tuning run reached gets (0 + 1) / (0 + 2)."""
    return float(table["bins"].get(name, {"confidence": 0.5})["confidence"])


def brier(table: dict[str, Any], pairs: list[tuple[str, bool]]) -> list[float]:
    """Each run's squared error: (confidence - 1)^2 when right, confidence^2 when not."""
    return [(stated(table, name) - hit) ** 2 for name, hit in pairs]


def choose(runs: list[tuple[Case, dict[str, Any]]], threshold: float) -> tuple[str, dict[str, float]]:
    """The key with the lower Brier score on these runs, fitted on the same runs, and each key's score."""
    found = {}
    for key in KEYS:
        pairs = graded(runs, key, threshold)
        found[key] = sum(brier(fit(pairs), pairs)) / len(pairs) if pairs else 1.0
    return min(found, key=lambda key: (found[key], list(KEYS).index(key))), found


def table(runs: dict[str, list[tuple[Case, dict[str, Any]]]], key: str, threshold: float) -> ConfidenceTable:
    """One fitted table per "model prompt_version", from its tuning runs."""
    return ConfidenceTable(key, threshold, {name: fit(graded(found, key, threshold)) for name, found in runs.items()})


@dataclass(frozen=True)
class Reliability:
    """The check on held-out runs: per bin, the stated confidence and the observed share right. Then the Brier score,
    and the score of a constant forecast at the tuning runs' share right."""

    bins: list[tuple[str, float, Share]]
    brier: tuple[float, float, float]
    constant: tuple[float, float, float]


def check(fitted: dict[str, Any], pairs: list[tuple[str, bool]]) -> Reliability:
    names = sorted({name for name, _ in pairs})
    rows = [(name, stated(fitted, name), share([hit for got, hit in pairs if got == name])) for name in names]
    constant = [(fitted["base_rate"] - hit) ** 2 for _, hit in pairs]
    return Reliability(rows, mean(brier(fitted, pairs)), mean(constant))
