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
from review_health.bench.judge import LINES
from review_health.bench.judge_scores import BEFORE
from review_health.bench.stats import Share

EVALS = TABLE.with_name("evals.json")  # beside config/confidence.json
SET = "held-out"  # repositories that no tuned value saw
SLOWDOWN = 3.0  # the planted slowdown whose recall the page shows


def summary(found: Measured, runs: list[dict[str, Any]], judge: dict[str, Any] | None = None,
            ablation: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    """The counts behind each figure: the detector's two shares, each model's row at the current prompt version, and
    every stored run. `runs` is every line of `bench/runs.jsonl`. `judge` is the judge's counts, from
    `judge_scores.summary`, or None while no grade is stored. `ablation` is the three-way test's counts, from
    `three_way_scores.summary`, or None while no one-call run is stored."""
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
    return {"set": SET, "prompt_version": PROMPT_VERSION, "detector": detector, "agent": agent, "runs": total,
            "judge": judge, "ablation": ablation}  # fmt: skip


def write(summary: dict[str, Any], path: Path = EVALS) -> None:
    path.write_text(json.dumps(summary, indent=2) + "\n")


def read(path: Path = EVALS) -> dict[str, Any] | None:
    """The summary, or None when no file was written."""
    return json.loads(path.read_text()) if path.exists() else None


def shown(summary: dict[str, Any]) -> dict[str, Any]:
    """The reply: each figure as the text the page shows, such as `18 of 38`. A part with no data yet is pending.
    `weak` says what is weak in plain words: the detector's misses come from the same counts, and the confidence line
    is the held-out finding of NOTES.md, where its Brier score is no better than a constant forecast's. The judge's
    line appears when a person's labels are stored and the judge failed far more marks than the person did."""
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
        "judge": _judge(summary.get("judge")),
        "ablation": _ablation(summary.get("ablation")),
        "weak": [f"The detector misses {n - hits} of {n} planted slowdowns of {SLOWDOWN:g} times.",
                 "The confidence figure did no better than one fixed number.",
                 *_strict((summary.get("judge") or {}).get("human"))],
    }  # fmt: skip


def _marks(people: dict[str, Any]) -> tuple[int, int, int, int]:
    """Over the five lines: the marks the judge passed, those of them the person passed too, the marks the judge
    failed, and those of them the person failed too. Each table is (person, judge): pass-pass, pass-fail, fail-pass,
    fail-fail."""
    tables = [row["table"] for row in people.values()]
    both, mine, theirs, neither = (sum(column) for column in zip(*tables, strict=True))
    return both + theirs, both, mine + neither, neither


def _strict(people: dict[str, Any] | None) -> list[str]:
    """One weak point, when a person failed fewer than half of the marks that the judge failed."""
    if not people:
        return []
    _, _, failed, agreed = _marks(people)
    return [f"The judge is stricter than a person: it failed {failed} marks, and the person failed {agreed} of them."
            ] if agreed * 2 < failed else []  # fmt: skip


def _judge(judge: dict[str, Any] | None) -> dict[str, Any]:
    """The judge's figures as text. Its grades are of every stored first report, not only the held-out set's."""
    if judge is None:
        return {"status": "pending"}
    again, people, earlier = judge["self_agreement"], judge["human"], judge.get("human_before")
    pending = {"status": "pending"}
    return {
        "model": judge["model"],
        "prompt_version": judge["prompt_version"],
        "note": "a fixed rubric of five lines, on every stored first report of both sets, and on 60 reports broken "
                "on purpose",
        "catch": {kind: {"line": row["line"], "caught": _of(row["caught"]), "failed_unbroken": _of(row["before"])}
                  for kind, row in judge["catch"].items()},
        "pass": {model: {line: _of(counts) for line, counts in lines.items()}
                 for model, lines in judge["pass"].items()},
        "self_agreement": {line: _of(counts) for line, counts in again.items()} if any(n for _, n in again.values())
        else pending,
        "human": {line: _human(row) for line, row in people.items()} if people is not None else pending,
        "human_reading": _reading(people) if people is not None else "",
        "human_before": {"prompt_version": BEFORE, "lines": {line: _human(row) for line, row in earlier.items()}}
        if earlier else None,
    }  # fmt: skip


def _reading(people: dict[str, Any]) -> str:
    """The two counts that say which way the judge and the person differ."""
    passed, both, failed, agreed = _marks(people)
    return (
        f"Over the five lines, the judge passed {passed} marks, and the person passed {both} of them too. "
        f"The judge failed {failed} marks, and the person failed {agreed} of them."
    )


def _ablation(ablation: dict[str, Any] | None) -> dict[str, Any]:
    """The three-way test's figures as text: each arm's row, per model, and the reading. Pending while no one-call
    run is stored."""
    if ablation is None:
        return {"status": "pending"}
    arms = [{"model": model, "arm": arm, "cases": str(entry["cases"]), "cause": _of(row["cause"]),
             "restraint": _of(row["restraint"]), "first_try": _of(row["first_try"]), "templates": _of(row["templates"]),
             "cost": f"${row['median_cost_usd']:.3f}", "seconds": f"{row['median_seconds']:.1f} s",
             "input_tokens": f"{row['median_input_tokens']:,.0f}", "judge": {line: _of(row[line]) for line in LINES}}
            for model, entry in ablation["models"].items() for arm, row in entry["rows"].items()]  # fmt: skip
    return {"note": "the agent's tool loop against one call with every fact, and one call with the finding alone, on "
            "the same held-out cases", "arms": arms, "reading": ablation["reading"]}  # fmt: skip


def _human(row: dict[str, Any]) -> dict[str, str]:
    """One line, a person against the judge, as text: the passes of each, the reports with the same grade, and kappa."""
    both, mine, theirs, neither = row["table"]  # (person, judge): pass-pass, pass-fail, fail-pass, fail-fail
    n = sum(row["table"])
    table = "person, judge: pass-pass {}, pass-fail {}, fail-pass {}, fail-fail {}".format(*row["table"])
    kappa = "-" if row["kappa"] is None else f"{row['kappa']:.2f}"
    if row["low"] is not None:
        kappa += f" [{row['low']:.2f}, {row['high']:.2f}]"
    return {"person": _of([both + mine, n]), "judge": _of([both + theirs, n]), "same": _of([both + neither, n]),
            "table": table, "kappa": kappa,
            "note": "fewer than 5 fails from a rater: kappa means little" if row["few"] else ""}  # fmt: skip


def _counts(value: Share) -> list[int]:
    return [value.hits, value.n]


def _of(counts: list[int]) -> str:
    hits, n = counts
    return f"{hits} of {n}"
