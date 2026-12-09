"""The checker and the renderer, on facts from the live finding for astral-sh/uv, 2026-11-10 to 2026-11-24."""

from typing import Any

from review_health.agent.checker import check, cited
from review_health.agent.render import render
from review_health.agent.report import Report
from review_health.finding.facts import Fact, JudgedFact

P = "2026-11-10..2026-11-24"
WAIT = JudgedFact(f"median_first_review_wait_hours/all:all/{P}", 20.75, "hours", 68, 1.65, 19.1, "unusual", "up")
OPENED = JudgedFact(f"prs_opened/all:all/{P}", 81, "count", 81, 140, -4.2143, "unusual", "down")
REVIEWS = JudgedFact(f"reviews_done/all:all/{P}", 57, "count", 57, 133.5, -3.2209, "borderline", "down")
BOTS = JudgedFact(f"bot_review_share/all:all/{P}", 0.8359, "share", 701, 0.0417, 15.9, "unusual", "up")
ONE_PR = Fact(f"first_review_wait_hours/pr:23558/{P}", 52.5, "hours", 1)
LEDGER = {fact.id: fact for fact in (WAIT, OPENED, REVIEWS, BOTS, ONE_PR)}


def report(**changes: Any) -> Report:
    good = {
        "summary": f"The median wait for a first review rose to {{{{fact:{WAIT.id}}}}} against a usual "
        f"{{{{center:{WAIT.id}}}}}. Bots wrote {{{{fact:{BOTS.id}}}}} of the review events.",
        "checks": [
            {"cause": "more_prs_arrived", "verdict": "ruled_out", "reason": "Fewer pull requests arrived than usual.",
             "fact_ids": [OPENED.id]},
            {"cause": "less_review_done", "verdict": "still_possible",
             "reason": f"Review pairs fell to {{{{fact:{REVIEWS.id}}}}}, a score of {{{{score:{REVIEWS.id}}}}}, "
             "just inside the threshold.", "fact_ids": [REVIEWS.id]},
        ],
        "likely_cause": "none",
        "meaning": f"Authors wait far longer for a first look; the median rests on {{{{n:{WAIT.id}}}}} waits.",
        "actions": ["Ask the regular reviewers whether bot reviews replaced their own."],
    }  # fmt: skip
    return Report.model_validate(good | changes)


def test_a_sound_report_passes_and_renders_its_numbers() -> None:
    sound = report()
    assert check(sound, LEDGER) == []
    rendered = render(sound, LEDGER)
    assert rendered["summary"] == ("The median wait for a first review rose to 20.75 hours against a usual 1.65 hours. "
                                   "Bots wrote 84% of the review events.")  # fmt: skip
    assert rendered["checks"][1]["reason"] == "Review pairs fell to 57, a score of -3.22, just inside the threshold."
    assert rendered["meaning"] == "Authors wait far longer for a first look; the median rests on 68 waits."
    assert cited(sound) == [WAIT.id, BOTS.id, REVIEWS.id, OPENED.id]


def test_an_unknown_fact_id_is_caught_in_a_placeholder_and_in_a_check() -> None:
    made_up = f"median_first_review_wait_hours/size_band:xl/{P}"
    errors = check(report(meaning=f"Large changes wait {{{{fact:{made_up}}}}}.", checks=[
        {"cause": "none_of_these", "verdict": "still_possible", "reason": "Nothing fits.", "fact_ids": [made_up]}]),
        LEDGER)  # fmt: skip
    assert errors == [f"meaning cites {made_up}, which no tool returned.",
                      f"checks[0] cites {made_up}, which no tool returned."]  # fmt: skip


def test_a_digit_outside_a_placeholder_is_caught() -> None:
    errors = check(report(meaning="Authors wait 12 times longer than usual."), LEDGER)
    assert errors == ["meaning has a digit outside a placeholder. Write each number as {{fact:ID}}."]


def test_a_unit_right_after_a_placeholder_is_caught() -> None:
    summary = f"The wait rose to {{{{fact:{WAIT.id}}}}} hours. Bots wrote {{{{fact:{BOTS.id}}}}}% of the reviews."
    errors = check(report(summary=summary, meaning=f"About {{{{fact:{OPENED.id}}}}} have opened."), LEDGER)
    assert errors == ["summary writes 'hours' right after a placeholder. Code writes the unit: leave it out.",
                      "summary writes '%' right after a placeholder. Code writes the unit: leave it out."]  # fmt: skip


def test_a_supported_verdict_needs_a_fact_that_shows_its_cause() -> None:
    arrived = {"cause": "more_prs_arrived", "verdict": "supported", "reason": "More arrived.", "fact_ids": [OPENED.id]}
    errors = check(report(checks=[arrived], likely_cause="more_prs_arrived"), LEDGER)
    # Pull requests opened fell, so the check fails. Its likely cause still rests on a check marked supported.
    assert errors == ["checks[0] says more_prs_arrived is supported, but no fact it cites shows: prs_opened unusual "
                      "and up."]  # fmt: skip


def test_a_ruled_out_verdict_needs_every_signal_of_its_cause() -> None:
    ruled = {"cause": "less_review_done", "verdict": "ruled_out", "reason": "Not it.", "fact_ids": [REVIEWS.id]}
    assert check(report(checks=[ruled]), LEDGER) == [
        "checks[0] rules out less_review_done, but it must cite the whole-period fact of active_reviewers; "
        f"{REVIEWS.id} is borderline, not usual or moved the other way."]  # fmt: skip


def test_a_likely_cause_needs_a_supported_check() -> None:
    errors = check(report(likely_cause="less_review_done"), LEDGER)  # its check says still_possible
    assert errors == ["likely_cause is less_review_done, but no check supports it. Use none, or support it."]


def test_the_counts_and_a_center_of_a_plain_fact_are_caught() -> None:
    assert check(report(summary="Slow.", meaning="Authors wait. Reviews lag. Bots fill in."), LEDGER) == []
    meaning = f"One waited {{{{center:{ONE_PR.id}}}}}. Then more. And more. Too long."
    errors = check(report(summary="Slow. Slower. Slowest. Still slow. Very slow. Stuck.",
                          actions=["Look.", "Ask.", "Wait.", "Repeat."], meaning=meaning), LEDGER)  # fmt: skip
    assert errors == ["summary has 6 sentences; it needs 1 to 5.", "meaning has 4 sentences; it needs 1 to 3.",
                      "actions has 4 items; the most is 3.",
                      f"meaning asks for the center of {ONE_PR.id}, which has none."]  # fmt: skip
