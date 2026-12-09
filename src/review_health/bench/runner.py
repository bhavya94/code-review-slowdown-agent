"""Layer 3's paid runs: the real Investigator with a real model on one case's scratch store, under a dollar budget.

Each run is stored as one JSON line, so anyone can score it again with no key. A stored run holds labels and fact IDs
only: the scratch store has no login, only pseudonyms, and the model sees reviewers as `reviewer_a` and on.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Any

from review_health.agent.investigator import Investigator
from review_health.agent.meter import CostMeter
from review_health.agent.model import ModelClient
from review_health.agent.prompt import PROMPT_VERSION
from review_health.agent.tools import Ledger, Tools
from review_health.bench.config import Case
from review_health.bench.history import History
from review_health.config import AgentRules
from review_health.finding.service import FindingService

DRAW = {"reviewer_out": 6, "reviews_dropped": 6, "bots_took_over": 6, "group_slowed": 6, "slowdown": 6, "none": 5,
        "sample_shrunk": 5}  # fmt: skip
"""How many cases of each plant a paid set draws: about 6 for each planted cause, and 16 to test restraint."""
ALL_CASES = ("none", "sample_shrunk")  # drawn whether or not the detector flags them
AGREEMENT = 10  # cases that run twice more, to see whether three runs name the same cause


def draw(cases: list[Case], flagged: set[str], seed: int) -> list[Case]:
    """A seeded draw from the flagged cases of each plant, and from all of them for `none` and `sample_shrunk`.
    A slowdown is drawn at its largest size only."""
    chosen = []
    for plant, count in DRAW.items():
        pool = [case for case in cases if case.plant == plant and (case.id in flagged or plant in ALL_CASES)]
        if plant == "slowdown":
            pool = [case for case in pool if case.settings["k"] == max(c.settings["k"] for c in pool)]
        chosen += Random(f"{seed}/{plant}").sample(pool, min(count, len(pool)))
    return chosen


def agreement(chosen: list[Case], seed: int) -> list[Case]:
    """The cases that run twice more: a seeded draw from a paid set."""
    return Random(f"{seed}/agreement").sample(chosen, min(AGREEMENT, len(chosen)))


def read_runs(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def latest(runs: list[dict[str, Any]], model: str, prompt_version: str, repeat: int = 1) -> dict[str, dict[str, Any]]:
    """The last stored run of each case for this model, prompt version and repeat, by case ID."""
    return {run["case"]: run for run in runs
            if (run["model"], run["prompt_version"], run["repeat"]) == (model, prompt_version, repeat)}  # fmt: skip


@dataclass(frozen=True)
class Outcome:
    case: Case
    saved: dict[str, Any] | None  # None when the case was skipped: a run is stored already


class Runner:
    """Owns the model, its rules, the runs file and the budget of one invocation.

    It refuses to start a run that could pass the budget. A run stops starting turns at its own dollar cap, and one
    more turn costs far less than that cap again, so no run costs more than twice the cap.
    """

    def __init__(self, history: History, model: ModelClient, rules: AgentRules, runs: Path, budget: float) -> None:
        self._history = history
        self._model = model
        self._rules = rules
        self._runs = runs
        self.budget = budget
        self.spent = 0.0
        self.stopped_at: Case | None = None  # the first case not run because the budget could pass

    @property
    def ceiling(self) -> float:
        """The most one run could cost."""
        return 2 * self._rules.max_dollars_per_run

    async def run(self, cases: list[Case], repeat: int = 1) -> list[Outcome]:
        """Run each case that has no stored run yet for this model, prompt version and repeat, in order, until the
        next run could pass the budget. A run that ended on a model error is not stored as done: it runs again."""
        stored = latest(read_runs(self._runs), self._model.model_id, PROMPT_VERSION, repeat)
        outcomes = []
        for case in cases:
            done = stored.get(case.id)
            if done and not (done["run"]["reason"] or "").startswith("model_error"):
                outcomes.append(Outcome(case, None))
                continue
            if self.spent + self.ceiling > self.budget:
                self.stopped_at = case
                break
            saved = {"case": case.id, "model": self._model.model_id, "prompt_version": PROMPT_VERSION,
                     "repeat": repeat, **await self._one(case)}  # fmt: skip
            self.spent += saved["run"]["cost_usd"]
            with self._runs.open("a") as file:
                file.write(json.dumps(saved, separators=(",", ":")) + "\n")
            outcomes.append(Outcome(case, saved))
        return outcomes

    async def _one(self, case: Case) -> dict[str, Any]:
        store = await self._history.scratch(case)
        try:
            findings = FindingService(store, self._history.rules)
            finding = await findings.finding(case.repo, case.period)
            price = self._rules.prices[self._model.model_id]
            meter = CostMeter(price, self._rules.max_dollars_per_run, self._rules.max_dollars_total, 0.0)
            tools = Tools(findings, finding, case.period, Ledger())
            return await Investigator(self._model, tools, self._rules, meter).run(finding, case.period)
        finally:
            await store.close()
