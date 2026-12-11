"""The three-way test's scores, from stored runs and grades only: the rows, the paired view and the exact test."""

from datetime import date
from typing import Any

import pytest

from review_health.agent.prompt import PROMPT_VERSION
from review_health.bench.config import Case
from review_health.bench.judge import JUDGE_PROMPT_VERSION, LINES
from review_health.bench.three_way_scores import mcnemar, summary
from review_health.signals.periods import Period

JUDGE, WRITER = "claude-sonnet-5-5", "claude-sonnet-5-5"
WEEK = Period(date(2026, 11, 2), date(2026, 11, 9))
CASES = {case.id: case for case in [Case("nordlys-labs/tide", WEEK, "reviewer_out", {}, seed) for seed in (1, 2, 3)]
         + [Case("nordlys-labs/tide", WEEK, "none", {}, 1)]}  # fmt: skip
PLANTED = "one_reviewer_stepped_back"


def run(case_id: str, named: str, arm: str | None = None, cost: float = 0.1, kind: str = "model") -> dict[str, Any]:
    record = {"kind": kind, "submissions": 1, "cost_usd": cost, "wall_seconds": 10.0, "input_tokens": 100,
              "cache_read_tokens": 20, "cache_write_tokens": 0}  # fmt: skip
    found = {"case": case_id, "model": WRITER, "prompt_version": PROMPT_VERSION, "repeat": 1,
             "report": {"likely_cause": named}, "run": record}  # fmt: skip
    return found | ({"arm": arm} if arm else {})


def grade(case_id: str, kind: str, passes: bool) -> dict[str, Any]:
    return {"set": kind, "case": case_id, "model": WRITER, "prompt_version": PROMPT_VERSION, "repeat": 1,
            "break": None, "judge_model": JUDGE, "judge_prompt_version": JUDGE_PROMPT_VERSION, "judge_repeat": 1,
            "lines": {line: {"pass": passes, "reason": '"x"'} for line in LINES}}  # fmt: skip


@pytest.mark.parametrize(("only_first", "only_second", "p"), [(0, 0, 1.0), (1, 0, 1.0), (5, 0, 0.0625),
                                                              (6, 0, 0.03125), (7, 2, 0.1797)])  # fmt: skip
def test_the_exact_mcnemar_p_is_a_two_sided_binomial_on_the_cases_only_one_arm_got_right(
    only_first: int, only_second: int, p: float
) -> None:
    assert mcnemar(only_first, only_second) == pytest.approx(p, abs=1e-4)


def test_the_rows_share_their_cases_and_the_paired_view_counts_each_disagreement() -> None:
    ids = list(CASES)
    loop = [run(ids[0], PLANTED), run(ids[1], PLANTED), run(ids[2], "none"), run(ids[3], "none")]
    one_call = [run(ids[0], PLANTED, "all_facts"), run(ids[1], "none", "all_facts"),
                run(ids[2], PLANTED, "all_facts", cost=0.3), run(ids[3], "none", "all_facts", kind="template"),
                run(ids[0], "none", "finding_only")]  # fmt: skip
    grades = [grade(ids[0], "stored", True), grade(ids[1], "stored", False), grade(ids[0], "all_facts", False)]
    found = summary(CASES, loop, one_call, grades[:2], grades[2:], JUDGE)
    assert found is not None
    entry = found["models"][WRITER]
    # finding_only ran one case only, so every arm's row is of that one case.
    assert (entry["cases"], list(entry["rows"])) == (1, ["loop", "all_facts", "finding_only"])
    assert [entry["rows"][arm]["cause"] for arm in entry["rows"]] == [[1, 1], [1, 1], [0, 1]]
    assert entry["rows"]["loop"]["grounded"] == [1, 1] and entry["rows"]["all_facts"]["grounded"] == [0, 1]
    assert entry["paired"]["finding_only"]["cause"] == {"both": 0, "only_loop": 1, "only_arm": 0, "neither": 0,
                                                        "p": 1.0}  # fmt: skip
    # With every arm on all four cases: two planted-cause cases where the arms disagree, and the medians.
    whole = summary(CASES, loop, one_call[:4], grades[:2], grades[2:], JUDGE)
    assert whole is not None
    rows, view = whole["models"][WRITER]["rows"], whole["models"][WRITER]["paired"]["all_facts"]
    # A template names none, so it counts as restraint, as the bench's own scores count it.
    assert (rows["all_facts"]["cause"], rows["all_facts"]["restraint"], rows["all_facts"]["templates"]) == (
        [2, 3], [1, 1], [1, 4])  # fmt: skip
    assert (rows["all_facts"]["median_cost_usd"], rows["all_facts"]["median_input_tokens"]) == (0.1, 120)
    assert view["cause"] == {"both": 1, "only_loop": 1, "only_arm": 1, "neither": 0, "p": 1.0}
    assert view["grounded"] == {"both": 0, "only_loop": 1, "only_arm": 0, "neither": 0, "p": 1.0}
    assert whole["reading"] == (f"With {WRITER} on 4 held-out cases, the loop named the planted cause in 2 of 3 at a "
                                "median $0.100 a run, and one call with every fact in 2 of 3 at $0.100; no difference "
                                "from the loop is larger than chance at this size.")  # fmt: skip
    assert summary(CASES, loop, [], grades, [], JUDGE) is None
