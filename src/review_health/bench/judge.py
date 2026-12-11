"""The judge: a model that grades one stored report on the owner's five-line rubric, through one strict tool.

The judge reads the rendered report and its cited evidence, and nothing else: not the planted cause, not the writer's
model, not whether the report was broken on purpose. Code checks the shape of each answer, and that each reason holds
a quote. A bad answer gets one retry, then is stored as failed.
"""

import math
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from review_health.agent.meter import CostMeter
from review_health.agent.model import ModelClient, ModelError, ModelReply, Usage
from review_health.agent.render import shown_in_evidence
from review_health.agent.tools import ToolSpec
from review_health.bench.config import BENCH
from review_health.config import Price

JUDGE = BENCH / "judge"  # the rubric, the judge's settings, and what it writes
PROMPT = Path(__file__).with_name("judge_prompt.md").read_text()
JUDGE_PROMPT_VERSION = "2"  # part of a grade's identity: change it with any change to the prompt, rubric or tool
QUOTE = re.compile(r'"([^"]+)"')
RETRY = ("Your last answer was not accepted: {problems}. Call {tool} once, with all five lines. Each reason must quote "
         "the report's own words in double quotes, exactly as the report writes them.")  # fmt: skip


@dataclass(frozen=True)
class Line:
    """One line of the rubric: its name, when it passes, and when it fails."""

    name: str
    passes: str
    fails: str


def rubric(path: Path = JUDGE / "rubric.toml") -> list[Line]:
    with path.open("rb") as file:
        return [Line(**line) for line in tomllib.load(file)["lines"]]


@dataclass(frozen=True)
class JudgeSettings:
    """The judge's model and caps. `bench/judge/judge.toml` explains each value."""

    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int
    max_seconds: float

    @classmethod
    def load(cls, path: Path = JUDGE / "judge.toml") -> Self:
        with path.open("rb") as file:
            return cls(**tomllib.load(file))


LINES = ("grounded", "reasoned", "calibrated", "actionable", "clear")  # the rubric's names, in its order
REASON = "One sentence that quotes the report's deciding words in double quotes."


class Grade(BaseModel):
    """The input of `submit_grade`: for each line of the rubric, pass or fail, and its reason. It is flat: with one
    object for each line, the judge sent a line that was not an object, which the strict tool should rule out, in at
    least 3 of its first 15 answers."""

    model_config = ConfigDict(extra="forbid")

    grounded_pass: bool
    grounded_reason: str = Field(description=REASON)
    reasoned_pass: bool
    reasoned_reason: str = Field(description=REASON)
    calibrated_pass: bool
    calibrated_reason: str = Field(description=REASON)
    actionable_pass: bool
    actionable_reason: str = Field(description=REASON)
    clear_pass: bool
    clear_reason: str = Field(description=REASON)

    def lines(self) -> dict[str, dict[str, Any]]:
        """`{name: {"pass": bool, "reason": str}}`, for each line."""
        return {name: {"pass": getattr(self, f"{name}_pass"), "reason": getattr(self, f"{name}_reason")}
                for name in LINES}  # fmt: skip


TOOL = ToolSpec("submit_grade", "Submit the grade: for each of the five lines of the rubric, pass or fail, and one "
                "sentence of reason that quotes the report.", Grade)  # fmt: skip


def system_prompt(lines: Sequence[Line]) -> str:
    """The judge's system prompt, with the rubric as a table."""
    rows = ["| Line | Passes when | Fails when |", "|---|---|---|"]
    rows += [f"| `{line.name}` | {line.passes} | {line.fails} |" for line in lines]
    return PROMPT.replace("{rubric}", "\n".join(rows))


def judge_text(rendered: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]]) -> str:
    """What the judge reads: the rendered report, then each cited fact as ID, value, usual, score, status and count."""
    checks = [f"- {check['cause']}: {check['verdict']}. {check['reason']} Cites: {', '.join(check['fact_ids'])}."
              for check in rendered["checks"]]  # fmt: skip
    lines = ["# The report", "", f"Summary: {rendered['summary']}", "", f"Likely cause: {rendered['likely_cause']}", "",
             "Checks:", *(checks or ["- none"]), "", f"Meaning: {rendered['meaning']}", "", "Actions:",
             *([f"- {action}" for action in rendered["actions"]] or ["- none"]), "", "# The cited evidence", "",
             "ID | value | usual | score | status | count"]  # fmt: skip
    lines += [" | ".join(evidence_row(item).values()) for item in evidence]
    return "\n".join(lines)


def evidence_row(item: Mapping[str, Any]) -> dict[str, str]:
    """One cited fact as the judge reads it: ID, value, usual, score, status and count. A dash where it has none."""
    shown = shown_in_evidence(item)
    return {"id": item["id"], "value": shown["fact"], "usual": shown.get("center", "-"),
            "score": shown.get("score", "-"), "status": item["judgment"]["status"] if item["judgment"] else "-",
            "count": shown["n"]}  # fmt: skip


def quotes(reason: str) -> list[str]:
    """The parts of a reason in double quotes, straight or curly."""
    return QUOTE.findall(reason.replace("“", '"').replace("”", '"'))


def read(reply: ModelReply) -> tuple[dict[str, dict[str, Any]] | None, list[str]]:
    """The five lines of one answer as `{name: {"pass": bool, "reason": str}}`, or None and the problems."""
    if reply.stop_reason == "max_tokens":
        return None, ["the reply hit its token cap before the answer was whole"]
    if [call.name for call in reply.calls] != [TOOL.name]:
        return None, [f"it made {len(reply.calls)} tool calls and stopped at {reply.stop_reason}; it needs exactly one "
                      f"call to {TOOL.name}"]  # fmt: skip
    try:
        grade = Grade.model_validate(reply.calls[0].input)
    except ValidationError as error:
        return None, [f"{'.'.join(map(str, problem['loc']))}: {problem['msg']}, not {type(problem['input']).__name__}"
                      for problem in error.errors()]  # fmt: skip
    lines = grade.lines()
    problems = [f"the {name} reason quotes nothing in double quotes" for name, line in lines.items()
                if not quotes(line["reason"])]  # fmt: skip
    return (None if problems else lines), problems


@dataclass(frozen=True)
class Graded:
    """The five lines, or the problems that ended the grade after its retry; and the tokens of every call.
    `retried` holds the problems of the first answer when it was not accepted."""

    lines: dict[str, dict[str, Any]] | None
    error: str | None
    usage: Usage
    calls: int
    retried: str | None = None


class Judge:
    """Owns the model and the system prompt. Each grade is one call, and one fresh retry after a bad answer."""

    def __init__(self, model: ModelClient, lines: Sequence[Line]) -> None:
        self._model = model
        self.system = system_prompt(lines)

    async def grade(self, text: str) -> Graded:
        """Grade one report, given as `judge_text`. A model error ends the grade, with the tokens of the calls before
        it, and an error that starts with `model_error`: a later run grades the report again."""
        usage, message, retried, problems = Usage(), text, None, list[str]()
        for calls in (1, 2):
            try:
                reply = await self._model.turn(self.system, [TOOL], [{"role": "user", "content": message}])
            except ModelError as error:
                return Graded(None, f"model_error:{error.code}", usage, calls - 1, retried)
            usage += reply.usage
            lines, problems = read(reply)
            if lines is not None:
                return Graded(lines, None, usage, calls, retried)
            retried = "; ".join(problems)
            message = f"{text}\n\n{RETRY.format(problems=retried, tool=TOOL.name)}"
        return Graded(None, "; ".join(problems), usage, 2, retried)


def subject(run: Mapping[str, Any]) -> dict[str, Any]:
    """The stored run that a grade is of: its case, model, prompt version and repeat."""
    return {name: run[name] for name in ("case", "model", "prompt_version", "repeat")}


def record(of: Mapping[str, Any], judge_model: str, judge_repeat: int, graded: Graded, price: Price,
           seconds: float) -> dict[str, Any]:  # fmt: skip
    """One stored grade, as one line of `bench/judge/grades.jsonl`. The cost is the price table's, from the tokens."""
    cost = CostMeter(price, math.inf, math.inf, 0.0).add(graded.usage)  # a meter with no cap: only its sum is read
    return {**of, "judge_model": judge_model, "judge_prompt_version": JUDGE_PROMPT_VERSION,
            "judge_repeat": judge_repeat, "status": "failed" if graded.lines is None else "graded",
            "error": graded.error, "retried": graded.retried, "lines": graded.lines, "calls": graded.calls,
            **asdict(graded.usage),
            "cost_usd": round(cost, 6), "wall_seconds": round(seconds, 3)}  # fmt: skip
