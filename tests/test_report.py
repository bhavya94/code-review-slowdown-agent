"""The report shape and the fixed cause list."""

from dataclasses import replace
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


# Facts shaped like the live finding for astral-sh/uv in this period, and invented groups of three splits.
WAIT = judged("median_first_review_wait_hours/all:all", 20.75, 1.65, 19.1)
OPENED = judged("prs_opened/all:all", 81, 140, -4.21)
REVIEWS = judged("reviews_done/all:all", 57, 133.5, -3.22, "borderline")  # past the watch level of 2.0
ACTIVE = judged("active_reviewers/all:all", 14, 14, 0.0, "usual")
BOTS = judged("bot_review_share/all:all", 0.84, 0.04, 16.0)
LARGE_SHARE = judged("share_of_opened/size_band:l", 0.4, 0.1, 6.0)
LARGE_WAIT = judged("median_first_review_wait_hours/size_band:l", 30.0, 4.0, 26.0)
SMALL_WAIT = judged("median_first_review_wait_hours/size_band:s", 1.5, 1.4, 0.1, "usual")
FREQUENT_WAIT = judged("median_first_review_wait_hours/author_group:frequent", 21.32, 1.53, 19.8)
NEW_WAIT = judged("median_first_review_wait_hours/author_group:new", 20.19, 8.47, 5.3, "too_few")
REVIEWER_A = judged("reviews_done/reviewer:reviewer_a", 4, 39, -2.49, "borderline")
REVIEWER_B = judged("reviews_done/reviewer:reviewer_b", 2, 25, -5.75)
REVIEWER_C = judged("reviews_done/reviewer:reviewer_c", 20, 21, -0.2, "usual")


def ledger(*facts: JudgedFact) -> dict[str, Fact]:
    return {fact.id: fact for fact in facts}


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
        ("bots_reviewed_instead", BOTS, True, False),  # bots wrote 84% of reviews, against a usual 4%
        ("sample_too_small", WAIT, False, True),  # the headline has enough items
        ("one_group_got_slower", WAIT, False, False),  # the whole period, not a group
        ("one_reviewer_stepped_back", REVIEWS, False, False),  # the whole period, not the reviewer split
        ("team_did_less_overall", WAIT, False, False),  # not a signal this cause expects
    ],
)
def test_each_cause_expects_its_own_facts(cause: str, fact: JudgedFact, supports: bool, rules_out: bool) -> None:
    gaps = CAUSES[cause].support_gap([fact], ledger(fact)), CAUSES[cause].rule_out_gap([fact])
    assert (gaps[0] is None, gaps[1] is None) == (supports, rules_out)


def test_a_whole_period_cause_is_ruled_out_only_by_all_its_signals() -> None:
    less_review = CAUSES["less_review_done"]
    # 14 active reviewers is usual, but the check must also cite review pairs, which fell to a borderline 57.
    assert less_review.rule_out_gap([ACTIVE]) == "it must cite the whole-period fact of reviews_done"
    assert (
        less_review.rule_out_gap([ACTIVE, REVIEWS]) == f"{REVIEWS.id} is borderline, not usual or moved the other way"
    )
    usual_reviews = judged("reviews_done/all:all", 120, 133.5, -1.1, "usual")
    assert less_review.rule_out_gap([ACTIVE, usual_reviews]) is None
    # A borderline fact supports nothing either: review pairs are down, but not unusual.
    assert less_review.support_gap([REVIEWS], ledger(REVIEWS)) is not None


def test_a_group_effect_needs_another_usual_group_of_the_same_split() -> None:
    slower = CAUSES["one_group_got_slower"]
    # Frequent authors are unusual and up, but the other author group is too_few: the effect may be the whole period's.
    gap = slower.support_gap([FREQUENT_WAIT], ledger(FREQUENT_WAIT, NEW_WAIT, SMALL_WAIT))
    assert gap is not None and gap.startswith(f"no other group of the same split and signal as {FREQUENT_WAIT.id} is")
    # Large changes are unusual and up while small ones stay usual: the effect sits in one group.
    assert slower.support_gap([LARGE_WAIT], ledger(LARGE_WAIT, SMALL_WAIT)) is None
    stepped_back = CAUSES["one_reviewer_stepped_back"]
    assert stepped_back.support_gap([REVIEWER_B], ledger(REVIEWER_A, REVIEWER_B)) is not None  # A is borderline
    assert stepped_back.support_gap([REVIEWER_B], ledger(REVIEWER_A, REVIEWER_B, REVIEWER_C)) is None
    assert stepped_back.support_gap([REVIEWER_A], ledger(REVIEWER_A, REVIEWER_C)) is not None  # borderline: no


def test_a_mix_shift_needs_a_slow_group_in_the_run() -> None:
    mix = CAUSES["mix_shifted"]
    # Large changes rose to 40% of the period, and they usually wait 4 hours, above the usual 1.65.
    assert mix.support_gap([LARGE_SHARE], ledger(WAIT, LARGE_WAIT)) is None
    fast = judged("median_first_review_wait_hours/size_band:l", 1.0, 1.0, 0.0, "usual")
    assert mix.support_gap([LARGE_SHARE], ledger(WAIT, fast)) is not None  # usually faster than the whole period
    assert mix.support_gap([LARGE_SHARE], ledger(WAIT)) is not None  # the group's wait was never read
    # The field asks for the slow group, not the name: without it, the share alone is enough.
    assert replace(mix, slow_group=False).support_gap([LARGE_SHARE], ledger(WAIT)) is None
    too_small = judged("median_first_review_wait_hours/all:all", 40.0, 1.65, 0.0, "too_few")
    assert CAUSES["sample_too_small"].support_gap([too_small], ledger(too_small)) is None
