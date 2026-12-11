"""The judge: the owner's rubric word for word, what the judge reads, and its one retry. A fake model answers."""

from typing import Any

import pytest
from fake_model import FakeModel, Turn

from review_health.agent.model import ModelError, ModelReply, ToolCall, Usage
from review_health.bench.config import BenchConfig
from review_health.bench.judge import (
    JUDGE_PROMPT_VERSION,
    TOOL,
    Judge,
    JudgeSettings,
    judge_text,
    read,
    record,
    rubric,
    subject,
)
from review_health.bench.runner import read_runs
from review_health.config import Price

OWNER = [
    ("grounded",
     "Every claim in the summary and the meaning rests on a cited fact, and none goes past what that fact says.",
     "A claim has no cited fact behind it, or says more than the fact does."),
    ("reasoned",
     "The likely cause is argued from the evidence: the text links the cause to the change with facts. When no cause "
     "is named, the text says why none is supported.",
     "The cause is only stated, or the argument contradicts a cited fact."),
    ("calibrated",
     'The wording claims no more certainty than the evidence gives ("goes together with", "likely"), and names a '
     "material doubt, such as a small sample or a cause that is still possible.",
     "It states a cause as certain, or hides a material doubt that the evidence shows."),
    ("actionable", "Each action follows from the finding and is specific enough to do.",
     "An action does not follow from the cited facts, or is generic advice."),
    ("clear", "The first two sentences say what changed and by how much, in plain words, with no contradiction.",
     "The reader must hunt for what changed, or two statements contradict each other."),
]  # fmt: skip
PERIOD = "2026-11-10..2026-11-24"
WAIT, REVIEWS = f"median_first_review_wait_hours/all:all/{PERIOD}", f"reviews_done/all:all/{PERIOD}"
EVIDENCE: list[dict[str, Any]] = [
    {"id": WAIT, "value": 20.75, "unit": "hours", "n": 30,
     "judgment": {"center": 5.0, "score": 7.5, "status": "unusual", "direction": "up"}},
    {"id": REVIEWS, "value": 12, "unit": "count", "n": 12,
     "judgment": {"center": 40.0, "score": -6.25, "status": "unusual", "direction": "down"}},
    {"id": f"still_waiting_for_first_review/all:all/{PERIOD}", "value": 4, "unit": "count", "n": 4, "judgment": None},
]  # fmt: skip
RENDERED: dict[str, Any] = {
    "summary": "The median wait for a first review rose to 20.75 hours, against a usual 5 hours. Reviews done fell to "
               "12, against a usual 40.",
    "checks": [{"cause": "less_review_done", "verdict": "supported",
                "reason": "Reviews done are unusual and down, at 12.", "fact_ids": [REVIEWS]}],
    "likely_cause": "less_review_done",
    "meaning": "The longer wait goes with fewer reviews. Four pull requests still wait, so the wait may grow.",
    "actions": ["Look at the 4 pull requests that still wait for a first review."],
}  # fmt: skip
PRICE = Price(input=2.0, output=10.0, cache_write=2.5, cache_read=0.1)


def answer(reason: str = 'The summary says "rose to 20.75 hours".', passed: bool = True) -> dict[str, Any]:
    """Five lines, as a grade stores them."""
    return {line: {"pass": passed, "reason": reason} for line, _, _ in OWNER}


def sent(lines: dict[str, Any]) -> dict[str, Any]:
    """The same lines, as the judge sends them through the flat tool."""
    return {f"{line}_{part}": entry[part] for line, entry in lines.items() for part in ("pass", "reason")}


def test_the_rubric_is_the_owners_five_lines_word_for_word() -> None:
    assert [(line.name, line.passes, line.fails) for line in rubric()] == OWNER
    assert list(TOOL.input_model.model_fields) == [
        f"{name}_{part}" for name, _, _ in OWNER for part in ("pass", "reason")
    ]


def test_the_default_judge_is_sonnet_at_medium_effort() -> None:
    settings = JudgeSettings.load()
    assert (settings.model, settings.effort) == ("claude-sonnet-5-5", "medium")


def test_the_judge_reads_the_rendered_report_and_each_cited_fact() -> None:
    text = judge_text(RENDERED, EVIDENCE)
    check = f"- less_review_done: supported. Reviews done are unusual and down, at 12. Cites: {REVIEWS}."
    for part in (RENDERED["summary"], "Likely cause: less_review_done", RENDERED["meaning"], RENDERED["actions"][0],
                 check):  # fmt: skip
        assert part in text
    assert f"{WAIT} | 20.75 hours | 5 hours | 7.5 | unusual | 30" in text
    assert f"{REVIEWS} | 12 | 40 | -6.25 | unusual | 12" in text
    assert f"still_waiting_for_first_review/all:all/{PERIOD} | 4 | - | - | - | 4" in text


def test_no_stored_report_tells_the_judge_its_case_its_writer_or_its_plant() -> None:
    config = BenchConfig.load()
    plants = [plant for plant in config.plants if plant not in ("none", "slowdown")]  # both are words of the reports
    for run in read_runs(config.root / "runs.jsonl"):
        text = judge_text(run["rendered"], run["evidence"]).lower()
        assert run["case"].lower() not in text
        assert not [word for word in ("claude", "opus", "sonnet", "haiku", *plants) if word in text], run["case"]


async def test_a_good_answer_is_one_call_with_the_rubric_and_the_report_only() -> None:
    model = FakeModel([Turn([("submit_grade", sent(answer()))])], model_id="claude-sonnet-5-5")
    graded = await Judge(model, rubric()).grade(judge_text(RENDERED, EVIDENCE))
    assert (graded.error, graded.calls, graded.usage) == (None, 1, Usage(input_tokens=2000, output_tokens=300))
    assert graded.lines == answer()
    [request] = model.requests
    assert request["tools"] == ["submit_grade"]
    assert all(line.passes in request["system"] and line.fails in request["system"] for line in rubric())
    assert request["messages"] == [{"role": "user", "content": judge_text(RENDERED, EVIDENCE)}]


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (Turn(text="All five lines pass."), "it made 0 tool calls and stopped at end_turn"),
        (Turn([("submit_grade", sent(answer(reason="The summary is clear.")))]), "the grounded reason quotes nothing"),
        (Turn([("submit_grade", sent(answer()) | {"clear_pass": "maybe"})]), "clear_pass: Input should be a valid"),
        (
            Turn([("submit_grade", {"grounded_pass": True, "grounded_reason": '"rose"'})]),
            "reasoned_pass: Field required",
        ),
    ],
)
async def test_a_bad_answer_gets_one_fresh_retry_that_names_the_problem(bad: Turn, problem: str) -> None:
    model = FakeModel([bad, Turn([("submit_grade", sent(answer(passed=False)))])], model_id="claude-sonnet-5-5")
    text = judge_text(RENDERED, EVIDENCE)
    graded = await Judge(model, rubric()).grade(text)
    assert (graded.calls, graded.lines, graded.usage.input_tokens) == (2, answer(passed=False), 4000)
    assert problem in (graded.retried or "")
    retry = model.requests[1]["messages"]
    assert len(retry) == 1 and retry[0]["content"].startswith(text) and problem in retry[0]["content"]


def test_a_reply_cut_at_its_token_cap_is_a_bad_answer() -> None:
    cut = ModelReply([], [ToolCall("toolu_1", "submit_grade", {})], Usage(output_tokens=16000), "max_tokens")
    assert read(cut) == (None, ["the reply hit its token cap before the answer was whole"])


def test_a_reason_in_curly_quotes_counts_as_a_quote() -> None:
    lines = answer() | {"clear": {"pass": False, "reason": "It opens with “rose to 20.75 hours”."}}
    assert read(ModelReply([], [ToolCall("toolu_1", "submit_grade", sent(lines))], Usage(), "tool_use")) == (lines, [])


async def test_two_bad_answers_end_as_a_failed_grade_with_the_tokens_of_both() -> None:
    model = FakeModel([Turn(text="Pass."), Turn(text="Pass.")], model_id="claude-sonnet-5-5")
    graded = await Judge(model, rubric()).grade(judge_text(RENDERED, EVIDENCE))
    assert graded.lines is None and graded.calls == 2 and "0 tool calls" in (graded.error or "")
    assert graded.retried == graded.error
    assert graded.usage == Usage(input_tokens=4000, output_tokens=600)


async def test_a_model_error_ends_the_grade_with_the_tokens_of_the_calls_before_it() -> None:
    model = FakeModel([Turn(text="Pass."), Turn(error=ModelError("rate_limited", "slow down"))], "claude-sonnet-5-5")
    graded = await Judge(model, rubric()).grade(judge_text(RENDERED, EVIDENCE))
    assert graded.lines is None and (graded.error, graded.calls) == ("model_error:rate_limited", 1)
    assert graded.usage == Usage(input_tokens=2000, output_tokens=300) and "0 tool calls" in (graded.retried or "")


async def test_a_stored_grade_names_the_run_the_judge_and_the_cost_from_the_tokens() -> None:
    model = FakeModel(
        [Turn([("submit_grade", sent(answer()))], usage=Usage(3000, 500, 1000, 200))], "claude-sonnet-5-5"
    )
    graded = await Judge(model, rubric()).grade(judge_text(RENDERED, EVIDENCE))
    run = {"case": "uv/2026-11-10/none/-/s1", "model": "claude-opus-5-5", "prompt_version": "4", "repeat": 1,
           "rendered": RENDERED, "evidence": EVIDENCE}  # fmt: skip
    saved = record(subject(run), "claude-sonnet-5-5", 1, graded, PRICE, 12.3456)
    assert saved == {
        "case": "uv/2026-11-10/none/-/s1", "model": "claude-opus-5-5", "prompt_version": "4", "repeat": 1,
        "judge_model": "claude-sonnet-5-5", "judge_prompt_version": JUDGE_PROMPT_VERSION, "judge_repeat": 1,
        "status": "graded",
        "error": None, "retried": None, "lines": answer(), "calls": 1, "input_tokens": 3000, "output_tokens": 500,
        "cache_read_tokens": 1000, "cache_write_tokens": 200,
        "cost_usd": round((3000 * 2.0 + 500 * 10.0 + 1000 * 0.1 + 200 * 2.5) / 1e6, 6), "wall_seconds": 12.346,
    }  # fmt: skip
