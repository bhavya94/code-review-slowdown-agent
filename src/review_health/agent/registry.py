"""Investigations: each run is a task in the event loop, as a sync is. One run per identity."""

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from review_health.agent.confidence import ConfidenceTable
from review_health.agent.investigator import Investigator, Step
from review_health.agent.meter import CostMeter
from review_health.agent.model import ModelClient
from review_health.agent.prompt import PROMPT_VERSION
from review_health.agent.tools import Ledger, Tools
from review_health.config import AgentRules
from review_health.finding.service import Finding, FindingService
from review_health.signals.periods import Period
from review_health.store.records import Investigation, StepRecord, TranscriptEntry
from review_health.store.store import Store

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


class Investigations:
    """Starts an investigation as a task, or returns the stored one with the same identity.

    `model` is None when no model key is set; then each run saves the template report, under the model `none`.
    `confidence` is the bench's table, or None when the bench has fitted none.
    """

    def __init__(self, store: Store, findings: FindingService, model: ModelClient | None, rules: AgentRules,
                 confidence: ConfidenceTable | None = None) -> None:  # fmt: skip
        self._store = store
        self._confidence = confidence
        self._findings = findings
        self._model = model
        self._rules = rules
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

    async def start(self, repo: str, period: Period) -> tuple[Investigation, bool]:
        """The investigation, and True when a new run started. Raises NotCovered when the store cannot answer.

        A stored run that is done or still running comes back as it is. One that failed or was interrupted starts
        again, under the same ID.
        """
        finding = await self._findings.finding(repo, period)
        synced_through = datetime.fromisoformat(finding.synced_through)
        model = self._model.model_id if self._model else "none"
        async with self._lock:
            found = await self._store.find_investigation(repo, str(period), synced_through, model, PROMPT_VERSION)
            if found and found.status in ("running", "done"):
                return found, False
            run = Investigation(found.id if found else uuid4().hex, repo, str(period), synced_through, model,
                                PROMPT_VERSION, "running", _now())  # fmt: skip
            await self._store.delete_steps(run.id)
            await self._store.upsert([run])
            task = asyncio.create_task(self._run(run, finding, period), name=f"investigation {run.id}")
            self._tasks[run.id] = task
            task.add_done_callback(lambda _: self._tasks.pop(run.id, None))
        return run, True

    def task(self, investigation_id: str) -> asyncio.Task[None] | None:
        """The running task of an investigation, if any."""
        return self._tasks.get(investigation_id)

    async def close(self) -> None:
        """Cancel running investigations. They stay `running`, and the next startup marks them `interrupted`."""
        for task in list(self._tasks.values()):
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def _run(self, run: Investigation, finding: Finding, period: Period) -> None:
        rules = self._rules
        try:
            spent = await self._store.spent_dollars()
            meter = CostMeter(rules.prices[rules.model], rules.max_dollars_per_run, rules.max_dollars_total, spent)
            tools = Tools(self._findings, finding, period, Ledger())

            async def save(step: Step) -> None:
                said = [] if step.transcript is None else [TranscriptEntry(run.id, step.number,
                                                                           json.dumps(step.transcript))]  # fmt: skip
                await self._store.upsert([_record(run.id, step)], said)

            saved = await Investigator(self._model, tools, rules, meter, save, self._confidence).run(finding, period)
        except Exception:
            log.exception("investigation %s failed", run.id)
            await self._store.upsert([replace(run, status="failed", finished_at=_now())])
            return
        # A model error may pass, so the same POST may start the run again. Any other outcome is final.
        status = "failed" if (saved["run"]["reason"] or "").startswith("model_error") else "done"
        await self._store.upsert([replace(run, status=status, finished_at=_now(), cost_usd=saved["run"]["cost_usd"],
                                          report=json.dumps(saved))])  # fmt: skip


def _record(investigation_id: str, step: Step) -> StepRecord:
    usage = step.usage
    return StepRecord(investigation_id, step.number, step.kind, step.seconds, step.tool,
                      None if step.input is None else json.dumps(step.input), json.dumps(list(step.fact_ids)),
                      usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens,
                      step.error)  # fmt: skip
