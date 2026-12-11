"""The three-way test: does the agent's tool loop add anything over one plain model call?

Three arms on the same held-out cases, with the same model, report schema, checker and harness. The system prompt is
the product's, except for its lines about tools.

- `loop`: the agent as it is. Its runs are stored in `bench/runs.jsonl` already.
- `all_facts`: the first message holds the finding, and every fact that the read tools could return for the period.
  The only tool is `submit_report`.
- `finding_only`: the first message holds the finding, as the product's does. The only tool is `submit_report`.

A one-call arm has one model turn, plus one repair turn if the checker fails. Its runs go to `bench/three_way/`.
"""

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from review_health.agent.investigator import Investigator
from review_health.agent.meter import CostMeter
from review_health.agent.model import ModelClient
from review_health.agent.prompt import PROMPT, PROMPT_VERSION, fact_line, first_facts, first_message
from review_health.agent.tools import BY_NAME, ORDERS, SPECS, Ledger, Tools
from review_health.bench.config import BENCH, Case
from review_health.bench.history import History
from review_health.bench.judge import judge_text, subject
from review_health.bench.judge_runner import Item
from review_health.bench.runner import latest, read_runs
from review_health.config import AgentRules
from review_health.finding.facts import Fact
from review_health.finding.service import Finding, FindingService
from review_health.signals.periods import Period
from review_health.signals.splits import SPLITS

ARMS = ("loop", "all_facts", "finding_only")
NEW_ARMS = ARMS[1:]  # the one-call arms: the bench runs these; the loop's runs are stored
THREE_WAY = BENCH / "three_way"
RUNS = THREE_WAY / "runs.jsonl"
GRADES = THREE_WAY / "grades.jsonl"  # the judge's grades of the one-call arms' reports
SET = "held-out"  # the loop runs to compare with are the held-out set's
MOST_LISTED = 20  # list_pull_requests gives at most this many pull requests in one order
TOOLS_PART = re.compile(r"^## Tools\n.*?(?=^## )", re.MULTILINE | re.DOTALL)
ONE_TOOL = {
    "all_facts": "## Tools\n\nYou have one tool, `submit_report`: your report. It ends the run. The first message "
    "holds the finding, and also\nevery fact that the service's read tools could return for this period: each "
    "signal's 8 baseline facts, every\nbreakdown, and the period's pull requests.\n\n",
    "finding_only": "## Tools\n\nYou have one tool, `submit_report`: your report. It ends the run. The first "
    "message holds every fact you have.\n\n",
}  # fmt: skip
"""Each one-call arm's lines about tools, in place of the product's."""


def prompt(arm: str) -> str:
    """The arm's system prompt: the product's, with its part about tools swapped for a one-call arm."""
    if arm == "loop":
        return PROMPT
    swapped, count = TOOLS_PART.subn(ONE_TOOL[arm], PROMPT)
    assert count == 1, "the system prompt has no single part about tools"
    return swapped


async def all_facts(findings: FindingService, finding: Finding, period: Period) -> tuple[list[Fact], str]:
    """The `all_facts` first message and its facts: the product's first message, then every fact that the three read
    tools could return. It calls each read tool with every valid input, through the tools' own code."""
    shown = first_facts(finding, period)
    tools = Tools(findings, finding, period, Ledger())
    for entry in finding.signals:
        await tools.call("signal_history", {"signal": entry.signal}, step=0)
    for split, signals in SPLITS.items():
        for signal in signals:
            await tools.call("breakdown", {"signal": signal, "split": split}, step=0)
    rows: dict[str, dict[str, Any]] = {}  # each pull request once, by the ID of its first fact
    for order in ORDERS:
        listed = await tools.call("list_pull_requests", {"order": order, "limit": MOST_LISTED}, step=0)
        rows |= {row["facts"][0]["id"]: row for row in json.loads(listed.content)}
    known = {fact.id for fact in shown}
    more = [fact for fact_id, fact in tools.ledger.facts.items() if fact_id not in known]
    by_tool = {name: [fact for fact in more if tools.ledger.sources[fact.id][1] == name]
               for name in ("signal_history", "breakdown")}  # fmt: skip
    lines = [first_message(finding, shown), "",
             "More facts: every fact that the read tools could return for this period. The same columns; a fact of "
             "one pull request has no center, score, status or direction.", "",
             "Each signal's 8 baseline periods, as signal_history gives them:",
             *map(fact_line, by_tool["signal_history"]), "",
             "Every breakdown, as breakdown gives it: each signal by each split that applies to it, with each group's "
             "share of the period's items:", *map(fact_line, by_tool["breakdown"]), "",
             f"The period's pull requests, as list_pull_requests gives them in its {len(ORDERS)} orders, at most "
             f"{MOST_LISTED} in each: {len(rows)} in all. Each has a line of its state and flags, then its "
             "facts."]  # fmt: skip
    for row in rows.values():
        number = row["facts"][0]["id"].split("/")[1].removeprefix("pr:")
        flags = ", ".join(f"{flag} {str(row[flag]).lower()}" for flag in ("docs_only", "touches_tests", "still_waits"))
        lines.append(f"pull request {number}: {row['state'].lower()}; {flags}")
        lines += [fact_line(tools.ledger.facts[fact["id"]]) for fact in row["facts"]]
    lines += ["", "Every fact above may be cited. Call submit_report."]
    return shown + more, "\n".join(lines)


async def run_case(history: History, model: ModelClient, rules: AgentRules, case: Case, arm: str) -> dict[str, Any]:
    """One case in one arm, on the case's scratch store: the same record as a stored run of `bench/runs.jsonl`, with
    its arm named. The `loop` arm is the bench's paid runner's own run."""
    store = await history.scratch(case)
    try:
        findings = FindingService(store, history.rules)
        finding = await findings.finding(case.repo, case.period)
        meter = CostMeter(rules.prices[model.model_id], rules.max_dollars_per_run, rules.max_dollars_total, 0.0)
        tools = Tools(findings, finding, case.period, Ledger(), SPECS if arm == "loop" else [BY_NAME["submit_report"]])
        opening = await all_facts(findings, finding, case.period) if arm == "all_facts" else None
        saved = await Investigator(model, tools, rules, meter, prompt=prompt(arm)).run(finding, case.period, opening)
    finally:
        await store.close()
    return {"case": case.id, "arm": arm, "model": model.model_id, "prompt_version": PROMPT_VERSION, "repeat": 1,
            **saved}  # fmt: skip


def loop_cases(listed: list[Case], runs: list[dict[str, Any]], model: str) -> list[Case]:
    """The cases, in list order, whose `loop` run of this model is stored: first runs at the current prompt version."""
    stored = latest(runs, model, PROMPT_VERSION)
    return [case for case in listed if case.id in stored]


def done(runs: list[dict[str, Any]], model: str) -> set[tuple[str, str]]:
    """Each stored (case, arm) of this model at the current prompt version. A run that ended on a model error is not
    done: it runs again."""
    mine = [run for run in runs if (run["model"], run["prompt_version"]) == (model, PROMPT_VERSION)]
    return {(run["case"], run["arm"]) for run in mine if not (run["run"]["reason"] or "").startswith("model_error")}


class ArmRunner:
    """The paid runs of the one-call arms, under a dollar budget, as the bench's paid runner does them.

    It stores each run as it returns and skips a stored one. It refuses to start a run that could pass the budget: a
    run stops starting turns at its own dollar cap, and one more turn costs far less than that cap again.
    """

    def __init__(self, history: History, model: ModelClient, rules: AgentRules, budget: float,
                 path: Path = RUNS) -> None:  # fmt: skip
        self._history = history
        self._model = model
        self._rules = rules
        self._path = path
        self.budget = budget
        self.spent = 0.0
        self.stopped_at: tuple[Case, str] | None = None  # the first run not started because the budget could pass

    @property
    def ceiling(self) -> float:
        """The most one run could cost."""
        return 2 * self._rules.max_dollars_per_run

    def todo(self, cases: list[Case], arms: Sequence[str], limit: int | None = None) -> list[tuple[Case, str]]:
        """The runs not stored yet: the first `limit` cases that miss an arm, each with every arm it misses."""
        stored = done(read_runs(self._path), self._model.model_id)
        missing = [case for case in cases if any((case.id, arm) not in stored for arm in arms)][:limit]
        return [(case, arm) for case in missing for arm in arms if (case.id, arm) not in stored]

    async def run(self, todo: list[tuple[Case, str]]) -> list[dict[str, Any]]:
        """Run each in order, until done or until the next could pass the budget."""
        saved = []
        for case, arm in todo:
            if self.spent + self.ceiling > self.budget:
                self.stopped_at = (case, arm)
                break
            record = await run_case(self._history, self._model, self._rules, case, arm)
            self.spent += record["run"]["cost_usd"]
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a") as file:
                file.write(json.dumps(record, separators=(",", ":")) + "\n")
            saved.append(record)
        return saved


def judge_items(runs: list[dict[str, Any]], model: str, arms: Sequence[str]) -> list[Item]:
    """Each one-call run of this model that a model wrote, as the judge reads it. Its set is its arm. A template
    report is code's text, not the writer's, so it is not graded, as with the stored runs."""
    return [Item({"set": run["arm"], **subject(run), "break": None}, judge_text(run["rendered"], run["evidence"]))
            for run in runs
            if run["model"] == model and run["arm"] in arms and run["run"]["kind"] == "model"]  # fmt: skip
