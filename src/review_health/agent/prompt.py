"""What the model is told: the system prompt, its version, and the first message, built from the finding alone."""

from pathlib import Path

from review_health.agent.tools import judged_signal
from review_health.finding.facts import Fact, JudgedFact, fact_id
from review_health.finding.service import Finding
from review_health.signals.periods import Period

PROMPT = Path(__file__).with_name("system_prompt.md").read_text()
PROMPT_VERSION = "4"  # part of an investigation's identity: change it with every change to system_prompt.md


def first_facts(finding: Finding, period: Period) -> list[Fact]:
    """The 13 signals as judged facts, then the two caveat counts as facts, so a report can cite them."""
    facts: list[Fact] = [judged_signal(entry) for entry in finding.signals]
    return facts + [Fact(fact_id(name, period), count, "count", count) for name, count in finding.caveats.items()]


def first_message(finding: Finding, facts: list[Fact]) -> str:
    """The repository, the period, and one line per fact. No baseline lists: `signal_history` gives those."""
    lines = [f"Repository: {finding.repo}",
             f"Period: {finding.period}. The baseline is the 8 periods of the same length before it.", "",
             "The finding, one fact per line: ID | value | unit | n | center | score | status | direction"]  # fmt: skip
    lines += [fact_line(fact) for fact in facts]
    lines += ["", "The last two lines are caveats: pull requests that still wait for a first review, and that are "
              "still open. Investigate why the period is unusual, then call submit_report."]  # fmt: skip
    return "\n".join(lines)


def fact_line(fact: Fact) -> str:
    """`ID | value | unit | n`, then `center | score | status | direction` for a judged fact. A dash for a None."""
    cells = [fact.id, fact.value, fact.unit, fact.n]
    if isinstance(fact, JudgedFact):
        cells += [fact.center, fact.score, fact.status, fact.direction]
    return " | ".join("-" if cell is None else str(cell) for cell in cells)
