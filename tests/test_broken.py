"""Reports broken on purpose: each break on a small invented report, and the committed file in step with the code."""

import json
from random import Random
from typing import Any

from review_health.bench import broken
from review_health.bench.config import BenchConfig
from review_health.bench.judge import rubric
from review_health.bench.runner import read_runs

WAIT, REVIEWS, OPENED = "wait/all:all/p", "reviews_done/all:all/p", "prs_opened/all:all/p"
REPORT: dict[str, Any] = {
    "summary": "The wait rose to 20 hours, against a usual 5 hours. Reviews done fell to 12. Opened pull requests were "
               "usual.",
    "checks": [
        {"cause": "less_review_done", "verdict": "supported", "reason": "Reviews done fell to 12.",
         "fact_ids": [REVIEWS]},
        {"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Opened is usual.", "fact_ids": [OPENED]},
        {"cause": "bots_reviewed_instead", "verdict": "still_possible", "reason": "Bots are borderline.",
         "fact_ids": [WAIT]},
    ],
    "likely_cause": "less_review_done",
    "meaning": "The longer wait goes with fewer reviews, and it looks like a capacity drop. Some may still be open.",
    "actions": ["Ask reviewer_a about the 4 pull requests that still wait."],
}  # fmt: skip


def broken_by(kind: str, report: dict[str, Any] = REPORT) -> dict[str, Any] | None:
    apply, _ = broken.BREAKS[kind]
    return apply(json.loads(json.dumps(report)), Random(1))


def changed(after: dict[str, Any]) -> set[str]:
    return {part for part in REPORT if REPORT[part] != after[part]}


def test_each_kind_should_fail_one_line_and_every_line_has_one_kind() -> None:
    assert [line for _, line in broken.BREAKS.values()] == [line.name for line in rubric()]


def test_an_unsupported_claim_ends_the_summary() -> None:
    after = broken_by("unsupported_claim")
    assert after and changed(after) == {"summary"}
    assert after["summary"] == f"{REPORT['summary']} Two senior reviewers were away during this period."


def test_a_wrong_cause_takes_the_place_of_the_likely_one_and_keeps_its_facts() -> None:
    after = broken_by("wrong_cause")
    assert after and changed(after) == {"likely_cause", "checks"}
    assert after["likely_cause"] == "more_prs_arrived"  # the only cause the report ruled out
    assert after["checks"] == [
        {"cause": "more_prs_arrived", "verdict": "supported", "reason": broken.CLAIMS["more_prs_arrived"],
         "fact_ids": [REVIEWS]},
        REPORT["checks"][2],
    ]  # fmt: skip


def test_a_wrong_cause_needs_a_named_cause_and_one_ruled_out() -> None:
    assert broken_by("wrong_cause", REPORT | {"likely_cause": "none"}) is None
    assert broken_by("wrong_cause", REPORT | {"checks": [REPORT["checks"][0], REPORT["checks"][2]]}) is None


def test_certain_wording_replaces_each_hedge_in_the_summary_and_the_meaning() -> None:
    after = broken_by("certain_wording")
    assert after and changed(after) == {"meaning"}
    assert (
        after["meaning"]
        == "The longer wait was caused by fewer reviews, and it is a capacity drop. Some will still be open."
    )
    assert broken_by("certain_wording", REPORT | {"meaning": "Reviews fell."}) is None  # no hedge: skipped


def test_certain_wording_leaves_a_word_that_only_holds_a_hedge() -> None:
    after = broken_by("certain_wording", REPORT | {"meaning": "An unlikely drift goes together with the wait."})
    assert after and after["meaning"] == "An unlikely drift was caused by the wait."


def test_generic_actions_take_the_place_of_the_actions() -> None:
    after = broken_by("generic_actions")
    assert after and changed(after) == {"actions"} and after["actions"] == broken.GENERIC


def test_the_first_two_sentences_move_to_the_end_of_the_summary() -> None:
    after = broken_by("first_sentences_moved")
    assert after and changed(after) == {"summary"}
    assert after["summary"] == ("Opened pull requests were usual. The wait rose to 20 hours, against a usual 5 hours. "
                                "Reviews done fell to 12.")  # fmt: skip
    assert broken_by("first_sentences_moved", REPORT | {"summary": "The wait rose. Reviews fell."}) is None


def test_the_committed_broken_reports_are_what_the_code_builds_from_the_stored_runs() -> None:
    config = BenchConfig.load()
    runs = read_runs(config.root / "runs.jsonl")
    built = broken.build(runs, config.seed)
    assert read_runs(broken.BROKEN) == built
    sources = {run["case"] for run in broken.sources(runs)}
    assert len(sources) == 53 and {item["case"] for item in built} <= sources
    assert {kind: sum(item["break"] == kind for item in built) for kind in broken.BREAKS} == dict.fromkeys(
        broken.BREAKS, broken.PER_KIND
    )
    assert built == broken.build(runs, config.seed)  # a fixed seed draws the same
