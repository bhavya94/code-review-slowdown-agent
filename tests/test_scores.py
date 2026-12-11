"""Layer 3's scores on five hand-made stored runs, with each answer worked by hand."""

from collections import Counter
from datetime import date
from typing import Any

import pytest

from review_health.bench.config import Case
from review_health.bench.scores import right, scores
from review_health.bench.stats import product
from review_health.signals.periods import Period

PERIOD = Period(date(2026, 11, 9), date(2026, 11, 23))
STEPPED, BOTS, SLOW, SHRUNK, CALM = (Case("nordlys-labs/tide", PERIOD, plant, {}, 1) for plant in (
    "reviewer_out", "bots_took_over", "slowdown", "sample_shrunk", "none"))  # fmt: skip
CASES = {case.id: case for case in (STEPPED, BOTS, SLOW, SHRUNK, CALM)}


def run(named: str, kind: str = "model", reason: str | None = None, submissions: int = 1, turns: int = 2,
        cost: float = 0.10, seconds: float = 30.0) -> dict[str, Any]:  # fmt: skip
    record = {"kind": kind, "reason": reason, "submissions": submissions, "model_turns": turns, "read_tool_calls": 5,
              "wall_seconds": seconds, "cost_usd": cost}  # fmt: skip
    return {"report": {"likely_cause": named}, "run": record}


RUNS = {
    1: {STEPPED.id: run("one_reviewer_stepped_back"),  # right
        BOTS.id: run("less_review_done", submissions=2, turns=3, cost=0.20),  # wrong, after one repair
        SLOW.id: run("none", cost=0.12),  # holds back
        SHRUNK.id: run("none", "template", "checker_failed_twice", 2, 4, 0.30),  # a template names none: holds back
        CALM.id: run("bots_reviewed_instead", cost=0.14)},  # names a cause where none was planted
    2: {STEPPED.id: run("one_reviewer_stepped_back"), SLOW.id: run("none")},
    3: {STEPPED.id: run("one_reviewer_stepped_back"), SLOW.id: run("less_review_done")},
}  # fmt: skip


def test_the_agent_scores_by_hand() -> None:
    found = scores(CASES, RUNS, detected=[True, True, False, True])
    assert found.runs == 5
    assert (found.cause_match.hits, found.cause_match.n) == (1, 2)  # of the two planted causes, one named
    assert (found.restraint.hits, found.restraint.n) == (2, 3)  # the slowdown and the shrunk sample hold back
    assert found.end_to_end.value == pytest.approx(0.75 * 0.5)  # 3 of 4 flagged, times 1 of 2 named
    assert (found.first_try.hits, found.first_try.n) == (3, 5)  # not the repaired one, not the template
    assert found.templates == Counter({"checker_failed_twice": 1})
    assert (found.agreement.hits, found.agreement.n) == (1, 2)  # the slowdown's third run names another cause
    pairs = [("one_reviewer_stepped_back", "one_reviewer_stepped_back"), ("bots_reviewed_instead", "less_review_done"),
             ("none", "none"), ("sample_too_small", "none"), ("none", "bots_reviewed_instead")]  # fmt: skip
    assert found.confusion == Counter(pairs)
    # Turns 2, 3, 2, 4, 2: median 2. Sorted 2, 2, 2, 3, 4: the 90th percentile sits 0.6 of the way from 3 to 4.
    assert found.spent["model_turns"] == pytest.approx((2.0, 3.6))
    # Dollars 0.10, 0.12, 0.14, 0.20, 0.30: median 0.14; the 90th percentile 0.20 + 0.6 x 0.10 = 0.26.
    assert found.spent["cost_usd"] == pytest.approx((0.14, 0.26))


def test_a_shrunk_sample_may_be_named_or_not() -> None:
    assert right(SHRUNK, "sample_too_small") and right(SHRUNK, "none") and not right(SHRUNK, "less_review_done")
    assert right(SLOW, "none") and not right(SLOW, "one_group_got_slower")


def test_a_product_has_a_seeded_interval_around_its_value() -> None:
    first, second = [True, True, True, False], [True, False]
    found = product(first, second)
    assert found == product(first, second) and found.value == 0.375
    assert found.low is not None and found.high is not None and found.low < 0.375 < found.high
    assert product([], second).value is None
