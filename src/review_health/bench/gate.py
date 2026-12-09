"""The gate: the three layers of one set measured again, as one flat table, and compared with a committed baseline.

Layers 1 and 2 run from the snapshots, and layer 3 scores the stored runs again. Nothing calls a model.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from review_health.agent.confidence import ConfidenceTable
from review_health.bench import confidence, support
from review_health.bench.config import BenchConfig, Case
from review_health.bench.detection import DetectorScores, scores, untouched
from review_health.bench.history import History
from review_health.bench.runner import latest
from review_health.bench.scores import PLANTED, AgentScores
from review_health.bench.scores import scores as agent_scores
from review_health.bench.stats import Product, Share
from review_health.config import DetectorRules

LOWER_IS_BETTER = ("flag_rate", "any_unusual_rate", "ambiguous")  # a rise in these is the fall


@dataclass(frozen=True)
class Measured:
    periods: int
    cases: int
    layer1: DetectorScores
    layer2: list[support.RuleScores]
    layer3: dict[str, AgentScores]  # by "model prompt_version"
    reliability: dict[str, confidence.Reliability]  # by "model prompt_version", where the table has one


async def measure(history: History, config: BenchConfig, repos: list[str], listed: list[Case],
                  runs: list[dict[str, Any]], rules: DetectorRules,
                  fitted: ConfidenceTable | None) -> Measured:  # fmt: skip
    """Every score of one set: layer 1 and layer 2 from the history, and layer 3 from the stored runs."""
    periods = await untouched(history, config, repos, rules)
    layer1 = await scores(history, periods, [case for case in listed if case.plant == "slowdown"], rules)
    results = await support.judge(history, listed, rules)
    by_id = {case.id: case for case in listed}
    detected = [result.flagged for result in results if result.case.plant in PLANTED]
    layer3, reliability = {}, {}
    mine = [run for run in runs if run["case"] in by_id]
    for model, version in dict.fromkeys((run["model"], run["prompt_version"]) for run in mine):
        name, repeats = f"{model} {version}", {k: latest(mine, model, version, k) for k in (1, 2, 3)}
        layer3[name] = agent_scores(by_id, repeats, detected)
        if fitted and name in fitted.tables:
            pairs = confidence.graded([(by_id[i], run) for i, run in repeats[1].items()], fitted.key, fitted.threshold)
            reliability[name] = confidence.check(fitted.tables[name], pairs)
    return Measured(len(periods), len(listed), layer1, support.scores(results), layer3, reliability)


def flat(found: Measured) -> dict[str, Share | Product]:
    """Each share by a stable name, such as `layer2/bots_took_over/supportable`."""
    table: dict[str, Share | Product] = {"layer1/flag_rate": found.layer1.flag_rate,
                                         "layer1/any_unusual_rate": found.layer1.any_rate}  # fmt: skip
    table |= {f"layer1/recall_at_{k:g}x": value for k, value in found.layer1.recall.items()}
    for row in found.layer2:
        for label, value in (("supportable", row.supportable), ("ambiguous", row.ambiguous),
                             ("restraint", row.restraint)):  # fmt: skip
            if value.n:
                table[f"layer2/{row.plant}/{label}"] = value
    for name, agent in found.layer3.items():
        named: dict[str, Share | Product] = {"cause_match": agent.cause_match, "restraint": agent.restraint,
                                             "end_to_end": agent.end_to_end, "first_try": agent.first_try,
                                             "agreement": agent.agreement}  # fmt: skip
        table |= {f"layer3/{name}/{label}": value for label, value in named.items()}
    return table


def fallen(baseline: Mapping[str, float | None], now: Mapping[str, float | None], margin: float) -> list[str]:
    """Each score that is worse than its baseline by more than the margin, or that is gone, with both values."""
    found = []
    for name, before in baseline.items():
        after = now.get(name)
        if before is None:
            continue
        if after is None:
            found.append(f"{name}: {before:.3f} before, none now")
            continue
        worse = after - before if name.split("/")[-1] in LOWER_IS_BETTER else before - after
        if worse > margin:
            found.append(f"{name}: {before:.3f} before, {after:.3f} now")
    return found


def read_baseline(path: Path) -> tuple[float, dict[str, float | None]]:
    data = json.loads(path.read_text())
    return float(data["margin"]), data["scores"]


def write_baseline(path: Path, margin: float, now: dict[str, float | None]) -> None:
    path.write_text(json.dumps({"margin": margin, "scores": now}, indent=2, sort_keys=True) + "\n")
