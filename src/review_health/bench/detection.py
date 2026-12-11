"""Layer 1, the detector: does the finding flag a planted slowdown, and how often does it flag a period nobody changed?

A flag is the headline signal, the median wait for a first review, `unusual` and `up`. Real history holds real
events, so the flag rate on untouched periods is an upper bound on the false-alarm rate, not the rate itself.
"""

from dataclasses import dataclass, replace

from review_health.agent.causes import WAIT
from review_health.bench.cases import bench_periods
from review_health.bench.config import BenchConfig, Case
from review_health.bench.history import History
from review_health.bench.stats import Share, share
from review_health.config import DetectorRules
from review_health.finding.service import Finding
from review_health.signals.periods import Period

THRESHOLDS = (2.5, 3.0, 3.5, 4.0, 5.0)
WATCH_GAP = 1.5  # the watch level sits this far below the threshold
MOST_FLAGS = 0.10  # the tuning rule: the lowest threshold whose headline flag rate is at most this


def flagged(finding: Finding) -> bool:
    """The headline signal is unusual and up: the service flags a slowdown."""
    wait = next(entry for entry in finding.signals if entry.signal == WAIT)
    return wait.status == "unusual" and wait.direction == "up"


def any_unusual(finding: Finding) -> bool:
    return any(entry.status == "unusual" for entry in finding.signals)


@dataclass(frozen=True)
class DetectorScores:
    threshold: float
    watch: float
    flag_rate: Share  # untouched periods with the headline flagged
    any_rate: Share  # untouched periods with any signal unusual
    recall: dict[float, Share]  # by slowdown size: slowdown cases flagged


async def untouched(history: History, config: BenchConfig, repos: list[str],
                    rules: DetectorRules) -> list[tuple[str, Period, Finding]]:  # fmt: skip
    """Every bench period of these repositories, quiet or not, as it really was."""
    found = []
    for repo in repos:
        for period in bench_periods(await history.state(repo), config.last_end, config.period_days):
            found.append((repo, period, await history.untouched(repo, period, rules)))
    return found


async def scores(history: History, periods: list[tuple[str, Period, Finding]], slowdowns: list[Case],
                 rules: DetectorRules) -> DetectorScores:  # fmt: skip
    """The flag rates over the untouched findings, and the recall over the slowdown cases, by size."""
    hits: dict[float, list[bool]] = {}
    for case in slowdowns:
        hits.setdefault(case.settings["k"], []).append(flagged(await history.finding(case, rules)))
    return DetectorScores(rules.threshold, rules.watch, share([flagged(f) for _, _, f in periods]),
                          share([any_unusual(f) for _, _, f in periods]),
                          {k: share(outcomes) for k, outcomes in sorted(hits.items())})  # fmt: skip


async def sweep(history: History, config: BenchConfig, repos: list[str], rules: DetectorRules) -> list[DetectorScores]:
    """Each candidate threshold, with its watch level 1.5 below. Under each one, the slowdowns go into every period
    whose wait is not unusual."""
    table = []
    for threshold in THRESHOLDS:
        candidate = replace(rules, threshold=threshold, watch=threshold - WATCH_GAP)
        periods = await untouched(history, config, repos, candidate)
        open_periods = [(repo, period) for repo, period, finding in periods if not _wait_unusual(finding)]
        slowdowns = [Case(repo, period, "slowdown", settings, config.seed) for repo, period in open_periods
                     for settings in config.plants["slowdown"]]  # fmt: skip
        table.append(await scores(history, periods, slowdowns, candidate))
    return table


def choose(table: list[DetectorScores]) -> DetectorScores:
    """The rule, fixed before any score was seen: the lowest threshold whose headline flag rate is 10% or less. If
    none qualifies, the one with the lowest flag rate."""
    qualified = [row for row in table if (row.flag_rate.value or 0.0) <= MOST_FLAGS]
    if qualified:
        return min(qualified, key=lambda row: row.threshold)
    return min(table, key=lambda row: (row.flag_rate.value or 0.0, row.threshold))


def _wait_unusual(finding: Finding) -> bool:
    return next(entry for entry in finding.signals if entry.signal == WAIT).status == "unusual"
