"""The harness: one model in a loop with read-only tools, under caps, and code that checks what the model writes.

The model proposes; code decides what leaves the service. A report that passes the checker is saved with its numbers
filled in by code. A cap, a model error, or a second failed check gives the template report instead.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from review_health.agent.checker import check, cited
from review_health.agent.confidence import NO_TABLE, TEMPLATE, ConfidenceTable, uncalibrated
from review_health.agent.meter import CapHit, CostMeter
from review_health.agent.model import ModelClient, ModelError, ModelReply, Usage
from review_health.agent.prompt import PROMPT, PROMPT_VERSION, first_facts, first_message
from review_health.agent.render import render
from review_health.agent.report import Report
from review_health.agent.template import template_report
from review_health.agent.tools import ToolResult, Tools
from review_health.config import AgentRules
from review_health.finding.facts import Fact, JudgedFact
from review_health.finding.service import Finding
from review_health.signals.periods import Period

REPAIR = "The report did not pass the checker. Fix each problem, then call submit_report again.\n"
REMINDER = "Call submit_report with your report now. The run ends without a report otherwise."


@dataclass(frozen=True)
class Step:
    """One step of a run: a model turn, with its tokens, or a tool call, with its input and the facts it returned.

    `transcript` is what the model wrote or saw in the step. A model turn: its text and the tool calls it asked for. A
    tool call: the content that went back to the model, or None when none went back because the run ended. A report
    adds the checker's errors. It holds no thinking and no provider field.
    """

    number: int
    kind: str  # model or tool
    seconds: float
    usage: Usage = field(default_factory=Usage)
    tool: str | None = None
    input: dict[str, Any] | None = None
    fact_ids: tuple[str, ...] = ()
    error: str | None = None
    transcript: dict[str, Any] | None = None


class Investigator:
    """Owns the loop and the caps of one run. `model` is None when no model key is set: the run gives a template.

    `on_step` is awaited with each step as it happens, so a caller can save it. `confidence` is the bench's table;
    with none, or with no row for the model and prompt version, a report's confidence stays null. `prompt` is the
    system prompt: the product's, unless a bench arm swaps its lines about tools. The model gets `tools.specs`.
    """

    def __init__(self, model: ModelClient | None, tools: Tools, rules: AgentRules, meter: CostMeter,
                 on_step: Callable[[Step], Awaitable[None]] | None = None,
                 confidence: ConfidenceTable | None = None, prompt: str = PROMPT) -> None:  # fmt: skip
        self._model = model
        self._confidence = confidence
        self._prompt = prompt
        self._tools = tools
        self._rules = rules
        self._meter = meter
        self._on_step = on_step
        self.steps: list[Step] = []
        self.checker_errors: list[list[str]] = []
        self.read_tool_calls = 0  # each counts against the cap: a bad call too, a call refused at the cap not

    async def run(self, finding: Finding, period: Period,
                  opening: tuple[list[Fact], str] | None = None) -> dict[str, Any]:  # fmt: skip
        """Investigate the finding and return the saved report: text, confidence, evidence and the run record.

        `opening` is the facts of the first message and its text. None is the product's: the finding alone."""
        started = time.monotonic()
        if opening is None:
            facts = first_facts(finding, period)
            opening = facts, first_message(finding, facts)
        facts, first = opening
        self._tools.ledger.add(facts, step=0, tool="first_message")
        outcome: Report | str = "no_model_key"
        if self._model is not None:
            try:
                async with asyncio.timeout(self._rules.max_seconds):
                    outcome = await self._loop(self._model, first)
            except CapHit as hit:
                outcome = hit.cap
            except TimeoutError:
                outcome = "max_seconds"
            except ModelError as error:
                outcome = f"model_error:{error.code}"
        confidence, note = None, uncalibrated(TEMPLATE)
        if isinstance(outcome, Report):
            body, rendered, ids = outcome.model_dump(), render(outcome, self._tools.ledger.facts), cited(outcome)
            note = uncalibrated(NO_TABLE)
            if self._confidence and self._model:
                shown = {fact_id: self._tools.ledger.facts[fact_id] for fact_id in ids}
                confidence, note = self._confidence.lookup(self._model.model_id, PROMPT_VERSION, outcome, shown)
        else:
            body, ids = template_report(finding, period, outcome)
            rendered = body
        status = "not_calibrated" if confidence is None else "calibrated_on_planted_problems"
        return {"report": body, "rendered": rendered, "confidence": confidence, "confidence_status": status,
                "confidence_note": note, "evidence": [self._evidence(fact_id) for fact_id in ids],
                "run": self._record(outcome, time.monotonic() - started)}  # fmt: skip

    async def _loop(self, model: ModelClient, first: str) -> Report | str:
        messages: list[Any] = [{"role": "user", "content": first}]
        turns = 0
        reminded = False
        while True:
            if turns == self._rules.max_turns:
                raise CapHit("max_turns")
            self._meter.check()
            reply = await self._turn(model, messages)
            turns += 1
            messages.append({"role": "assistant", "content": reply.content})
            if reply.stop_reason == "refusal":
                return "model_refused"
            if not reply.calls:
                if reminded:
                    return "no_report"
                reminded = True
                messages.append({"role": "user", "content": REMINDER})
                continue
            results = []
            for call in reply.calls:
                started = time.monotonic()
                if call.name != "submit_report" and self.read_tool_calls == self._rules.max_tool_calls:
                    result = ToolResult(
                        error=f"No tool calls are left: the cap is {self.read_tool_calls}. Call submit_report now."
                    )
                else:
                    self.read_tool_calls += call.name != "submit_report"
                    result = await self._tools.call(call.name, call.input, step=len(self.steps) + 1)
                error = result.error
                if result.report is not None:
                    self.checker_errors.append(check(result.report, self._tools.ledger.facts))
                    error = (REPAIR + "\n".join(f"- {problem}" for problem in self.checker_errors[-1])
                             if self.checker_errors[-1] else None)  # fmt: skip
                ends = result.report is not None and (error is None or len(self.checker_errors) == 2)
                said: dict[str, Any] = {"content": None if ends else error or result.content,
                                        "is_error": error is not None and not ends}  # fmt: skip
                if result.report is not None:
                    said["checker_errors"] = self.checker_errors[-1]
                await self._step("tool", started, tool=call.name, input=call.input, fact_ids=result.fact_ids,
                                 error=error, transcript=said)  # fmt: skip
                if result.report is not None and error is None:
                    return result.report
                if result.report is not None and len(self.checker_errors) == 2:
                    return "checker_failed_twice"
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": error or result.content}
                               | ({"is_error": True} if error else {}))  # fmt: skip
            messages.append({"role": "user", "content": results})

    async def _turn(self, model: ModelClient, messages: list[Any]) -> ModelReply:
        started = time.monotonic()
        system = self._prompt.replace("MAX_TOOL_CALLS", str(self._rules.max_tool_calls))
        reply = await model.turn(system, self._tools.specs, messages)
        self._meter.add(reply.usage)
        calls = [{"tool": call.name, "input": call.input} for call in reply.calls]
        await self._step("model", started, usage=reply.usage, transcript={"text": reply.text, "calls": calls})
        return reply

    async def _step(self, kind: str, started: float, **details: Any) -> None:
        step = Step(len(self.steps) + 1, kind, round(time.monotonic() - started, 3), **details)
        self.steps.append(step)
        if self._on_step:
            await self._on_step(step)

    def _evidence(self, cited_id: str) -> dict[str, Any]:
        fact, (step, tool) = self._tools.ledger.facts[cited_id], self._tools.ledger.sources[cited_id]
        judgment = None
        if isinstance(fact, JudgedFact):
            judgment = {"center": fact.center, "score": fact.score, "status": fact.status, "direction": fact.direction}
        return {"id": fact.id, "value": fact.value, "unit": fact.unit, "n": fact.n, "judgment": judgment, "step": step,
                "tool": tool}  # fmt: skip

    def _record(self, outcome: Report | str, seconds: float) -> dict[str, Any]:
        usage = sum((step.usage for step in self.steps), Usage())
        return {"kind": "model" if isinstance(outcome, Report) else "template",
                "reason": None if isinstance(outcome, Report) else outcome,
                "steps": len(self.steps), "model_turns": sum(step.kind == "model" for step in self.steps),
                "read_tool_calls": self.read_tool_calls,
                "submissions": sum(step.tool == "submit_report" for step in self.steps),
                "repairs": len([errors for errors in self.checker_errors if errors]),
                "checker_errors": self.checker_errors, **asdict(usage), "cost_usd": round(self._meter.spent, 6),
                "wall_seconds": round(seconds, 3), "model": self._model.model_id if self._model else None,
                "prompt_version": PROMPT_VERSION}  # fmt: skip
