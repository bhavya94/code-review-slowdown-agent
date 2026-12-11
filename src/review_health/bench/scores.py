"""Layer 3's scores: the cause the agent named, against the cause that was planted. They read stored runs only."""

from collections import Counter
from dataclasses import dataclass
from statistics import median, quantiles
from typing import Any

from review_health.bench.config import Case
from review_health.bench.stats import Product, Share, product, share

PLANTED = ("reviewer_out", "reviews_dropped", "bots_took_over", "group_slowed")  # plants with a cause on the list
RESTRAINT = ("slowdown", "none", "sample_shrunk")  # plants with no cause on the list to find
SPENT = ("model_turns", "read_tool_calls", "wall_seconds", "cost_usd")


def right(case: Case, named: str) -> bool:
    """The planted cause, or `none` when no cause on the list was planted. A shrunk sample may also be named."""
    if case.plant == "sample_shrunk":
        return named in ("sample_too_small", "none")
    return named == case.cause


@dataclass(frozen=True)
class AgentScores:
    runs: int
    cause_match: Share  # planted-cause runs that named the planted cause
    confusion: Counter[tuple[str, str]]  # (planted cause, named cause): runs
    restraint: Share  # restraint runs that named none, or sample_too_small for a shrunk sample
    end_to_end: Product  # the detector flags it, times the agent names it
    first_try: Share  # runs whose first report passed the checker
    templates: Counter[str]  # runs that ended as a template, by reason
    agreement: Share  # agreement cases where all three runs named the same cause
    spent: dict[str, tuple[float, float]]  # median and 90th percentile, per run, of each of SPENT


def scores(cases: dict[str, Case], runs: dict[int, dict[str, dict[str, Any]]], detected: list[bool]) -> AgentScores:
    """`runs` holds, per repeat, the latest run of each case by case ID. `detected` says, for every planted-cause
    case of the set, whether the detector flagged it: a detector miss counts against the end-to-end score."""
    first = [(cases[case_id], run) for case_id, run in runs.get(1, {}).items()]
    named = [(case, run["report"]["likely_cause"]) for case, run in first]
    matched = [right(case, cause) for case, cause in named if case.plant in PLANTED]
    held = [right(case, cause) for case, cause in named if case.plant in RESTRAINT]
    records = [run["run"] for _, run in first]
    again = [case_id for case_id in runs.get(2, {}) if case_id in runs.get(3, {}) and case_id in runs.get(1, {})]
    same = [len({runs[k][case_id]["report"]["likely_cause"] for k in (1, 2, 3)}) == 1 for case_id in again]
    return AgentScores(
        runs=len(first),
        cause_match=share(matched),
        confusion=Counter((case.cause, cause) for case, cause in named),
        restraint=share(held),
        end_to_end=product(detected, matched),
        first_try=share([record["kind"] == "model" and record["submissions"] == 1 for record in records]),
        templates=Counter(record["reason"] for record in records if record["kind"] == "template"),
        agreement=share(same),
        spent={name: _middle_and_top([float(record[name]) for record in records]) for name in SPENT},
    )


def _middle_and_top(values: list[float]) -> tuple[float, float]:
    """The median and the 90th percentile. With one value, both are that value."""
    if len(values) < 2:
        return (values[0], values[0]) if values else (0.0, 0.0)
    return median(values), quantiles(values, n=10, method="inclusive")[-1]
