"""The four tools the model may call, and the ledger of every fact a run has seen. The tools read the store only.

Each tool has a typed input. The harness validates every call before it runs, and a bad call comes back to the model
as an error result, never as an exception.
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from review_health.agent.report import Report
from review_health.finding.detector import Verdict
from review_health.finding.facts import Fact, JudgedFact, fact_id, judged
from review_health.finding.service import Finding, FindingService, PullRequestRow, SignalFinding
from review_health.signals.periods import Period
from review_health.signals.splits import SPLITS

SignalName = Literal[
    "prs_opened", "prs_merged", "median_time_to_merge_hours", "median_first_review_wait_hours",
    "median_review_to_merge_hours", "reviews_done", "active_reviewers", "top_two_review_share",
    "unreviewed_merge_share", "bot_review_share", "median_change_size_lines", "issues_opened", "issues_closed",
]  # fmt: skip
SplitSignal = Literal[
    "prs_opened", "median_first_review_wait_hours", "median_time_to_merge_hours", "median_review_to_merge_hours",
    "reviews_done",
]  # fmt: skip


class SignalHistoryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signal: SignalName


class BreakdownInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    signal: SplitSignal
    split: Literal["size_band", "kind", "author_group", "reviewer"]

    @model_validator(mode="after")
    def _applies(self) -> "BreakdownInput":
        if self.signal not in SPLITS[self.split]:
            raise ValueError(f"the split {self.split} applies to {', '.join(SPLITS[self.split])} only")
        return self


class ListPullRequestsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order: Literal["longest_wait", "largest", "newest"]
    limit: int = Field(description="1 to 20.", ge=1, le=20)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]


SPECS = (
    ToolSpec("signal_history", "One signal's judged fact for the period, and its fact in each of the 8 baseline "
             "periods. Call it to see whether a change is a spike or a slow drift.", SignalHistoryInput),
    ToolSpec("breakdown", "One signal cut into groups by one split. Per group: the signal's fact, and the group's "
             "share of the period's items (share_of_opened, or share_of_reviews for the reviewer split), each judged "
             "against the group's own 8 baseline values. size_band, kind and author_group apply to prs_opened and the "
             "three median duration signals; reviewer applies to reviews_done only. Call it to see whether the mix "
             "shifted, one group got slower, or one reviewer stepped back.", BreakdownInput),
    ToolSpec("list_pull_requests", "The period's pull requests in one order, at most 20. Per pull request: its wait "
             "for a first review, time to merge and size as facts, its two kind flags, its state, and whether it "
             "still waits. Call it to see which items are affected.", ListPullRequestsInput),
    ToolSpec("submit_report", "Submit the final report; it ends the run. Code checks it: every fact ID must come from "
             "the first message or a tool, and no text may hold a digit outside a placeholder.", Report),
)  # fmt: skip
BY_NAME = {spec.name: spec for spec in SPECS}


class Ledger:
    """Every fact that a run has seen, and where each one came from: the step and the tool that first returned it."""

    def __init__(self) -> None:
        self.facts: dict[str, Fact] = {}
        self.sources: dict[str, tuple[int, str]] = {}

    def add(self, facts: Iterable[Fact], step: int, tool: str) -> None:
        for fact in facts:
            if fact.id not in self.facts:
                self.facts[fact.id], self.sources[fact.id] = fact, (step, tool)


@dataclass(frozen=True)
class ToolResult:
    """What goes back to the model: `content` as JSON, or `error`. A valid `submit_report` call carries `report`."""

    content: str = ""
    fact_ids: tuple[str, ...] = ()
    error: str | None = None
    report: Report | None = None


def judged_signal(entry: SignalFinding) -> JudgedFact:
    return judged(entry.fact, Verdict(entry.center, entry.score, entry.status, entry.direction))


class Tools:
    """The tools of one run: one repository and one period, read through the finding service.

    `specs` are the tools offered to the model, and the only ones a call may name. The product offers all four; the
    bench's one-call arms offer `submit_report` alone.
    """

    def __init__(self, findings: FindingService, finding: Finding, period: Period, ledger: Ledger,
                 specs: Sequence[ToolSpec] = SPECS) -> None:  # fmt: skip
        self._findings = findings
        self._finding = finding
        self._period = period
        self.ledger = ledger
        self.specs = tuple(specs)
        self._by_name = {spec.name: spec for spec in self.specs}

    async def call(self, name: str, raw: dict[str, Any], step: int) -> ToolResult:
        spec = self._by_name.get(name)
        if spec is None:
            return ToolResult(error=f"There is no tool {name!r}. The tools are {', '.join(self._by_name)}.")
        try:
            args = spec.input_model.model_validate(raw)
        except ValidationError as invalid:
            reasons = [f"{'.'.join(map(str, error['loc'])) or 'input'}: {error['msg']}" for error in invalid.errors()]
            return ToolResult(error=f"The input of {name} is not valid. " + "; ".join(reasons))
        if isinstance(args, Report):
            return ToolResult(report=args)
        facts, content = await self._run(args)
        self.ledger.add(facts, step, name)
        return ToolResult(json.dumps(content, separators=(",", ":")), tuple(fact.id for fact in facts))

    async def _run(self, args: BaseModel) -> tuple[list[Fact], Any]:
        if isinstance(args, SignalHistoryInput):
            entry = next(entry for entry in self._finding.signals if entry.signal == args.signal)
            facts = [judged_signal(entry), *entry.baseline]
            return facts, [asdict(fact) for fact in facts]
        if isinstance(args, BreakdownInput):
            judged_facts = await self._findings.breakdown(self._finding.repo, self._period, args.signal, args.split)
            return list(judged_facts), [asdict(fact) for fact in judged_facts]
        assert isinstance(args, ListPullRequestsInput)
        rows = await self._findings.pull_requests(self._finding.repo, self._period)
        rows = sorted(rows, key=ORDERS[args.order])[: args.limit]
        facts, content = [], []
        for row in rows:
            numbers = [self._pr_fact(row, "first_review_wait_hours", row.first_review_wait_hours, "hours"),
                       self._pr_fact(row, "time_to_merge_hours", _time_to_merge(row), "hours"),
                       self._pr_fact(row, "size_lines", row.size, "lines")]  # fmt: skip
            facts += numbers
            still_waits = row.first_review_wait_hours is None and row.closed_at is None
            content.append({"facts": [asdict(fact) for fact in numbers], "state": row.state,
                            "docs_only": row.docs_only, "touches_tests": row.touches_tests,
                            "still_waits": still_waits})  # fmt: skip
        return facts, content

    def _pr_fact(self, row: PullRequestRow, name: str, value: float | None, unit: str) -> Fact:
        return Fact(fact_id(name, self._period, "pr", str(row.number)), value, unit, 1)


def _time_to_merge(row: PullRequestRow) -> float | None:
    if row.opened_for_review_at is None or row.merged_at is None:
        return None
    return round((row.merged_at - row.opened_for_review_at).total_seconds() / 3600, 2)


ORDERS = {
    "longest_wait": lambda row: (row.first_review_wait_hours is None, -(row.first_review_wait_hours or 0), row.number),
    "largest": lambda row: (-row.size, row.number),
    "newest": lambda row: (-(row.opened_for_review_at or row.created_at).timestamp(), row.number),
}
