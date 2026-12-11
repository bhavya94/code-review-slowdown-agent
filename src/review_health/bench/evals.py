"""The bench results that the page's Evals tab shows, as one small file: `config/evals.json`.

`review-health bench evals` measures the held-out set with the bench's own code, as `make bench` does, and writes the
counts. The service reads the file at start-up and computes nothing at request time. A test checks the file against
the stored runs and against `bench/baseline.json`, which `make gate` holds in step with `make bench`.
"""

import json
from pathlib import Path
from typing import Any

from review_health.agent.confidence import TABLE
from review_health.agent.prompt import PROMPT_VERSION
from review_health.bench.gate import Measured
from review_health.bench.stats import Share

EVALS = TABLE.with_name("evals.json")  # beside config/confidence.json
SET = "held-out"  # repositories that no tuned value saw
SLOWDOWN = 3.0  # the planted slowdown whose recall the page shows


def summary(found: Measured, runs: list[dict[str, Any]]) -> dict[str, Any]:
    """The counts behind each figure: the detector's two shares, each model's row at the current prompt version, and
    every stored run. `runs` is every line of `bench/runs.jsonl`."""
    agent = []
    for name, scores in found.layer3.items():
        model, version = name.split(" ")
        if version == PROMPT_VERSION:
            agent.append({"model": model, "cause_match": _counts(scores.cause_match),
                          "restraint": _counts(scores.restraint), "first_try": _counts(scores.first_try),
                          "median_cost_usd": round(scores.spent["cost_usd"][0], 6),
                          "median_seconds": round(scores.spent["wall_seconds"][0], 3)})  # fmt: skip
    detector = {"flagged": _counts(found.layer1.recall[SLOWDOWN]), "false_flags": _counts(found.layer1.flag_rate)}
    total = {"count": len(runs), "cost_usd": round(sum(run["run"]["cost_usd"] for run in runs), 6)}
    return {"set": SET, "prompt_version": PROMPT_VERSION, "detector": detector, "agent": agent, "runs": total}


def write(summary: dict[str, Any], path: Path = EVALS) -> None:
    path.write_text(json.dumps(summary, indent=2) + "\n")


def read(path: Path = EVALS) -> dict[str, Any] | None:
    """The summary, or None when no file was written."""
    return json.loads(path.read_text()) if path.exists() else None


def shown(summary: dict[str, Any]) -> dict[str, Any]:
    """The reply: each figure as the text the page shows, such as `18 of 38`. The judge and the ablation are to come.
    `weak` says what is weak in plain words: the detector's misses come from the same counts, and the confidence line
    is the held-out finding of NOTES.md, where its Brier score is no better than a constant forecast's."""
    detector = summary["detector"]
    hits, n = detector["flagged"]
    return {
        "set": summary["set"],
        "prompt_version": summary["prompt_version"],
        "detector": {"flagged": _of(detector["flagged"]), "false_flags": _of(detector["false_flags"]),
                     "note": f"planted slowdowns of {SLOWDOWN:g} times, on repositories the detector never saw"},
        "agent": [{"model": row["model"], "cause": _of(row["cause_match"]), "restraint": _of(row["restraint"]),
                   "first_try": _of(row["first_try"]), "cost": f"${row['median_cost_usd']:.3f}",
                   "seconds": f"{row['median_seconds']:.1f} s"} for row in summary["agent"]],
        "runs": {"count": str(summary["runs"]["count"]), "cost": f"${summary['runs']['cost_usd']:.2f}"},
        "judge": {"status": "pending"},
        "ablation": {"status": "pending"},
        "weak": [f"The detector misses {n - hits} of {n} planted slowdowns of {SLOWDOWN:g} times.",
                 "The confidence figure did no better than one fixed number."],
    }  # fmt: skip


def _counts(value: Share) -> list[int]:
    return [value.hits, value.n]


def _of(counts: list[int]) -> str:
    hits, n = counts
    return f"{hits} of {n}"
