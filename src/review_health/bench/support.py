"""Layer 2, the cause rules: given every fact the tools can return, may the planted cause be `supported`?

This is the best any model can do under the checker, and it needs no model. The full ledger is the first message's
facts and every valid `breakdown` call. Each cause is asked with every judged fact about it.
"""

from collections import Counter
from dataclasses import dataclass

from review_health.agent.causes import CAUSES
from review_health.agent.prompt import first_facts
from review_health.bench.config import Case
from review_health.bench.detection import flagged
from review_health.bench.history import History
from review_health.bench.stats import Share, share
from review_health.config import DetectorRules
from review_health.finding.breakdown import breakdown
from review_health.finding.facts import Fact, JudgedFact
from review_health.finding.service import Finding, judge_period
from review_health.signals.definitions import Records
from review_health.signals.periods import Period
from review_health.signals.splits import SPLITS

RESTRAINT = {"slowdown": set(), "none": set(), "sample_shrunk": {"sample_too_small"}}
"""The plants with no cause on the list to find, and the causes that may still be supported in each."""
ALL_CASES = ("none", "sample_shrunk")  # judged whether or not the detector flags them


@dataclass(frozen=True)
class RuleResult:
    case: Case
    flagged: bool
    supportable: frozenset[str]  # empty when the case was not judged


def supportable(finding: Finding, records: Records, period: Period, rules: DetectorRules) -> frozenset[str]:
    """Each cause that the rules let be supported on the full ledger of this finding and its records."""
    facts: dict[str, Fact] = {fact.id: fact for fact in first_facts(finding, period)}
    for split, signals in SPLITS.items():
        for signal in signals:
            facts |= {fact.id: fact for fact in breakdown(signal, split, period, records, rules)}
    judged = [fact for fact in facts.values() if isinstance(fact, JudgedFact)]
    about = {cause.id: [fact for fact in judged if cause.is_about(fact)] for cause in CAUSES.values()}
    return frozenset(cause.id for cause in CAUSES.values() if cause.support_gap(about[cause.id], facts) is None)


async def judge(history: History, cases: list[Case], rules: DetectorRules) -> list[RuleResult]:
    """Each case, flagged or not. A flagged one, and any `none` or `sample_shrunk` one, gets its supportable causes."""
    results = []
    for case in cases:
        records, synced_through = await history.planted(case)
        finding = judge_period(case.repo, case.period, records, synced_through, rules)
        hit = flagged(finding)
        causes = supportable(finding, records, case.period, rules) if hit or case.plant in ALL_CASES else frozenset()
        results.append(RuleResult(case, hit, causes))
    return results


@dataclass(frozen=True)
class RuleScores:
    plant: str
    cases: int
    judged: int
    supportable: Share  # the planted cause may be supported
    ambiguous: Share  # and so may another cause
    restraint: Share  # no cause may be supported, apart from those RESTRAINT allows
    others: Counter[str]  # how often each other cause may be supported


def scores(results: list[RuleResult]) -> list[RuleScores]:
    """Per plant, over its judged cases."""
    table = []
    for plant in dict.fromkeys(result.case.plant for result in results):
        mine = [result for result in results if result.case.plant == plant]
        judged = [result for result in mine if result.flagged or plant in ALL_CASES]
        cause = mine[0].case.cause
        found = [cause in result.supportable for result in judged] if cause in CAUSES else []
        also = [cause in result.supportable and len(result.supportable) > 1 for result in judged] if found else []
        held = [result.supportable <= RESTRAINT[plant] for result in judged] if plant in RESTRAINT else []
        others = Counter(other for result in judged for other in result.supportable if other != cause)
        table.append(RuleScores(plant, len(mine), len(judged), share(found), share(also), share(held), others))
    return table
