"""The report shape and the fixed cause list."""

from typing import Any, get_args

import pytest
from pydantic import ValidationError

from review_health.agent.causes import CAUSES
from review_health.agent.report import CauseId, Report
from review_health.finding.facts import Fact, JudgedFact

PERIOD = "2026-11-10..2026-11-24"


def judged(fact_id: str, value: float, center: float, score: float, status: str = "unusual") -> JudgedFact:
    direction = "up" if score > 0 else "down" if score < 0 else None
    unit = "share" if "share" in fact_id else "hours" if "hours" in fact_id else "count"
    return JudgedFact(f"{fact_id}/{PERIOD}", value, unit, 81, center, score, status, direction)


# The live finding for astral-sh/uv in this period, and two invented groups of a size split.
WAIT = judged("median_first_review_wait_hours/all:all", 20.75, 1.65, 19.1)
OPENED = judged("prs_opened/all:all", 81, 140, -4.21)
REVIEWS = judged("reviews_done/all:all", 57, 133.5, -3.22, "usual")
LARGE_SHARE = judged("share_of_opened/size_band:l", 0.4, 0.1, 6.0)
LARGE_WAIT = judged("median_first_review_wait_hours/size_band:l", 30.0, 4.0, 26.0)
REVIEWER = judged("reviews_done/reviewer:reviewer_b", 2, 25, -5.75)
BOTS = judged("bot_review_share/all:all", 0.84, 0.04, 16.0)


def report(**changes: Any) -> dict[str, Any]:
    valid = {
        "summary": "The wait rose to {{fact:" + WAIT.id + "}}. Arrivals fell.",
        "checks": [
            {"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Fewer arrived.", "fact_ids": [OPENED.id]}
        ],
        "likely_cause": "none",
        "meaning": "Authors wait longer.",
        "actions": [],
    }
    return valid | changes


def test_a_report_takes_known_causes_and_verdicts_only() -> None:
    assert Report.model_validate(report()).checks[0].verdict == "ruled_out"
    for bad in (
        {"likely_cause": "reviewers_on_holiday"},
        {"checks": [{"cause": "more_prs_arrived", "verdict": "probably", "reason": "R.", "fact_ids": []}]},
        {"confidence": 0.9},  # code sets the confidence, never the model
    ):
        with pytest.raises(ValidationError):
            Report.model_validate(report(**bad))


def test_the_cause_list_and_the_report_type_name_the_same_causes() -> None:
    assert set(get_args(CauseId)) == set(CAUSES)


@pytest.mark.parametrize(
    ("cause", "fact", "supports", "rules_out"),
    [
        ("more_prs_arrived", OPENED, False, True),  # arrivals fell: the other way
        ("less_review_done", REVIEWS, False, True),  # 57 against 133.5 is down, but just inside the threshold
        ("one_reviewer_stepped_back", REVIEWER, True, False),
        ("one_reviewer_stepped_back", REVIEWS, False, False),  # the whole period, not the reviewer split
        ("one_group_got_slower", LARGE_WAIT, True, False),
        ("one_group_got_slower", WAIT, False, False),  # the whole period, not a group
        ("sample_too_small", WAIT, False, True),  # the headline has enough items
        ("bots_reviewed_instead", BOTS, True, False),  # bots wrote 84% of reviews, against a usual 4%
        ("team_did_less_overall", WAIT, False, False),  # not a signal this cause expects
    ],
)
def test_each_cause_expects_its_own_facts(cause: str, fact: JudgedFact, supports: bool, rules_out: bool) -> None:
    assert (CAUSES[cause].supports(fact, {}), CAUSES[cause].rules_out(fact)) == (supports, rules_out)


def test_a_mix_shift_needs_a_slow_group_in_the_run() -> None:
    mix = CAUSES["mix_shifted"]
    facts: dict[str, Fact] = {WAIT.id: WAIT, LARGE_WAIT.id: LARGE_WAIT}
    # Large changes rose to 40% of the period, and they usually wait 4 hours, above the usual 1.65.
    assert mix.supports(LARGE_SHARE, facts)
    fast = judged("median_first_review_wait_hours/size_band:l", 1.0, 1.0, 0.0, "usual")
    assert not mix.supports(LARGE_SHARE, facts | {fast.id: fast})  # usually faster than the whole period
    assert not mix.supports(LARGE_SHARE, {WAIT.id: WAIT})  # the group's wait was never read
    too_small = judged("median_first_review_wait_hours/all:all", 40.0, 1.65, 0.0, "too_few")
    assert CAUSES["sample_too_small"].supports(too_small, {})
