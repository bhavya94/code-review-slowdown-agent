"""The three-way test's scores, from stored runs and grades only. No model runs.

For each model, on the cases that every arm of that model has a run for, one row per arm:

- cause: planted-cause cases where the report named the planted cause. restraint: cases with no cause on the list
  where it named none, or sample_too_small for a shrunk sample. Both as `scores.right` decides.
- first_try: runs whose first report passed the checker. templates: runs that ended as a template.
- the median cost, seconds and input tokens of a run. Input tokens count every token sent: cache misses, reads and
  writes.
- per rubric line, the graded reports that pass. A template is code's text, so it is not graded.

The paired view: per measure, each one-call arm against `loop`, on the cases where both have a value. It counts the
cases that only one arm got right, and gives the exact McNemar test's two-sided p on them.
"""

import math
from collections.abc import Mapping
from statistics import median
from typing import Any

from review_health.agent.prompt import PROMPT_VERSION
from review_health.bench.bakeoff import wilson
from review_health.bench.config import Case
from review_health.bench.judge import LINES
from review_health.bench.judge_scores import graded
from review_health.bench.runner import latest
from review_health.bench.scores import PLANTED, RESTRAINT, right
from review_health.bench.three_way import ARMS

CHANCE = 0.05  # a paired difference with a smaller p is larger than chance at this size
MEASURES = ("cause", "restraint", *LINES)  # what the paired view compares
NAMES = {"loop": "the loop", "all_facts": "one call with every fact", "finding_only": "one call with the finding alone"}
LIMITS = (
    "One model writes the main rows, claude-sonnet-5-5; claude-haiku-5-5 is a second look. The held-out set has been "
    "used before, for the first bench results and the detector bake-off.",
    "The judge is claude-sonnet-5-5, so for the Sonnet rows the judge and the writer are the same model family. That "
    "is the same for every arm, so it favours no arm.",
    "The all_facts first message holds every fact the read tools could return, about 22,000 to 24,000 tokens on the "
    "three cases counted. No rule narrowed it.",
    "The loop's runs are the stored ones, made earlier. The one-call arms ran later, with the same model ID.",
)  # fmt: skip
Runs = dict[str, dict[str, Any]]  # the run of each case, by case ID


def arm_runs(loop: list[dict[str, Any]], one_call: list[dict[str, Any]], model: str, listed: Mapping[str, Case],
             ) -> dict[str, Runs]:  # fmt: skip
    """Per arm, the last stored run of each listed case for this model, first runs at the current prompt version.
    The loop's come from `bench/runs.jsonl`, the others' from `bench/three_way/runs.jsonl`."""
    stored = latest(loop, model, PROMPT_VERSION)
    found = {"loop": {case_id: run for case_id, run in stored.items() if case_id in listed}}
    mine = [run for run in one_call if run["case"] in listed and (run["model"], run["prompt_version"]) == (
        model, PROMPT_VERSION)]  # fmt: skip
    for arm in ARMS[1:]:
        found[arm] = {run["case"]: run for run in mine if run["arm"] == arm}
    return {arm: runs for arm, runs in found.items() if runs}


def arm_grades(stored: list[dict[str, Any]], one_call: list[dict[str, Any]], judge_model: str, model: str,
               ) -> dict[str, dict[str, Any]]:  # fmt: skip
    """Per arm, the judge's five lines of each graded report of this model, by case ID: the loop's from the stored
    grades, the others' from the three-way grades. Judge repeat 1 at the judge's current prompt version."""
    found: dict[str, dict[str, Any]] = {arm: {} for arm in ARMS}
    for (kind, case_id, writer, version, repeat, broken), lines in (graded(stored, judge_model) | graded(
            one_call, judge_model)).items():  # fmt: skip
        arm = "loop" if kind == "stored" else kind
        if arm in found and (writer, version, repeat, broken) == (model, PROMPT_VERSION, 1, None):
            found[arm][case_id] = lines
    return found


def outcomes(cases: list[Case], runs: Runs, lines: Mapping[str, Any]) -> dict[str, dict[str, bool]]:
    """Per measure, each case's outcome: right or not, passes or not. A case with no outcome is left out."""
    named = {case.id: right(case, runs[case.id]["report"]["likely_cause"]) for case in cases}  # right or not
    found = {"cause": {case.id: named[case.id] for case in cases if case.plant in PLANTED},
             "restraint": {case.id: named[case.id] for case in cases if case.plant in RESTRAINT}}  # fmt: skip
    found |= {line: {case.id: lines[case.id][line]["pass"] for case in cases if case.id in lines} for line in LINES}
    return found


def row(cases: list[Case], runs: Runs, lines: Mapping[str, Any]) -> dict[str, Any]:
    """One arm's counts and medians on these cases."""
    records = [runs[case.id]["run"] for case in cases]
    counted = {name: _counts(list(found.values())) for name, found in outcomes(cases, runs, lines).items()}
    tokens = [record["input_tokens"] + record["cache_read_tokens"] + record["cache_write_tokens"] for record in records]
    return {"runs": len(records), **counted,
            "first_try": _counts([record["kind"] == "model" and record["submissions"] == 1 for record in records]),
            "templates": _counts([record["kind"] == "template" for record in records]),
            "median_cost_usd": round(median(record["cost_usd"] for record in records), 6),
            "median_seconds": round(median(record["wall_seconds"] for record in records), 3),
            "median_input_tokens": median(tokens)}  # fmt: skip


def mcnemar(only_first: int, only_second: int) -> float:
    """The exact McNemar test's two-sided p: under no difference, each case that only one arm got right is a fair
    coin toss between the arms."""
    n = only_first + only_second
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(only_first, only_second) + 1)) / 2.0**n
    return min(1.0, 2.0 * tail)


def paired(first: Mapping[str, Mapping[str, bool]], second: Mapping[str, Mapping[str, bool]]) -> dict[str, Any]:
    """Per measure, the cases where both arms have an outcome: both right, only the first, only the second, neither,
    and the exact McNemar p."""
    found = {}
    for measure in MEASURES:
        both = [(first[measure][case_id], second[measure][case_id]) for case_id in first[measure]
                if case_id in second[measure]]  # fmt: skip
        counts = [sum(pair == wanted for pair in both) for wanted in ((True, True), (True, False), (False, True),
                                                                      (False, False))]  # fmt: skip
        found[measure] = {"both": counts[0], "only_loop": counts[1], "only_arm": counts[2], "neither": counts[3],
                          "p": round(mcnemar(counts[1], counts[2]), 4)}  # fmt: skip
    return found


def summary(listed: Mapping[str, Case], loop: list[dict[str, Any]], one_call: list[dict[str, Any]],
            stored_grades: list[dict[str, Any]], one_call_grades: list[dict[str, Any]], judge_model: str,
            ) -> dict[str, Any] | None:  # fmt: skip
    """The counts behind the table, per model with a one-call run: its arms' rows on their shared cases, and the
    paired view. None while no one-call run is stored."""
    models = dict.fromkeys(run["model"] for run in one_call if run["prompt_version"] == PROMPT_VERSION)
    found = {}
    for model in models:
        runs = arm_runs(loop, one_call, model, listed)
        shared = [listed[case_id] for case_id in listed if all(case_id in each for each in runs.values())]
        lines = arm_grades(stored_grades, one_call_grades, judge_model, model)
        rows = {arm: row(shared, runs[arm], lines[arm]) for arm in runs}
        seen = {arm: outcomes(shared, runs[arm], lines[arm]) for arm in runs}
        found[model] = {"cases": len(shared), "rows": rows,
                        "paired": {arm: paired(seen["loop"], seen[arm]) for arm in runs if arm != "loop"}}  # fmt: skip
    if not found:
        return None
    return {"prompt_version": PROMPT_VERSION, "judge_model": judge_model, "models": found, "limits": list(LIMITS),
            "reading": reading(found)}  # fmt: skip


def larger_than_chance(found: Mapping[str, Any]) -> list[str]:
    """Each paired difference with p below CHANCE, as words."""
    return [f"{model}, {measure}: loop {view['only_loop']} only, {arm} {view['only_arm']} only (p {view['p']:.3f})"
            for model, entry in found.items() for arm, measures in entry["paired"].items()
            for measure, view in measures.items() if view["p"] < CHANCE]  # fmt: skip


def reading(found: Mapping[str, Any]) -> str:
    """One sentence: the first model's cause match and median cost in each arm, and whether any difference from the
    loop beats chance."""
    model, entry = next(iter(found.items()))
    (name, cause, cost), *others = [(NAMES[arm], _of(row["cause"]), row["median_cost_usd"])
                                    for arm, row in entry["rows"].items()]  # fmt: skip
    parts = [f"{name} named the planted cause in {cause} at a median ${cost:.3f} a run",
             *(f"{name} in {cause} at ${cost:.3f}" for name, cause, cost in others)]  # fmt: skip
    listed = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])}, and {parts[-1]}"
    beats = larger_than_chance(found)
    verdict = f"these differences from the loop are larger than chance: {'; '.join(beats)}" if beats else (
        "no difference from the loop is larger than chance at this size")  # fmt: skip
    return f"With {model} on {entry['cases']} held-out cases, {listed}; {verdict}."


def wilson_text(counts: list[int]) -> str:
    """`10 of 21 [0.31, 0.65]`: the count and its 90% Wilson interval."""
    low, high = wilson(*counts)
    return f"{_of(counts)} [{low:.2f}, {high:.2f}]"


def _counts(outcomes: list[bool]) -> list[int]:
    return [sum(outcomes), len(outcomes)]


def _of(counts: list[int]) -> str:
    return "{} of {}".format(*counts)
