"""The case list: each repository's bench periods, the quiet ones, and one case per plant setting in each.

It is built once, after the detector's thresholds are chosen, because the thresholds decide which periods are quiet.
"""

import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

from review_health.agent.causes import CAUSES as RULES
from review_health.agent.causes import WAIT
from review_health.bench.config import BenchConfig, Case
from review_health.bench.history import History
from review_health.bench.plants import CAUSES
from review_health.finding.service import Finding
from review_health.signals.definitions import SIGNALS
from review_health.signals.periods import Period
from review_health.signals.splits import groups
from review_health.store.records import SyncState


def bench_periods(state: SyncState, last_end: date, days: int) -> list[Period]:
    """Periods of `days` that end on `last_end` and every `days` before it, oldest first. They do not overlap, and
    each one's 8 baseline periods lie inside the store's history."""
    assert state.covered_from is not None and state.synced_through is not None
    found, end = [], last_end
    while (period := Period(end - timedelta(days=days), end)).baseline()[0].start_at >= state.covered_from:
        if period.end_at <= state.synced_through:
            found.append(period)
        end -= timedelta(days=days)
    return found[::-1]


FIT_WAITS, FIT_PERIODS = 10, 8
"""A repository fits the bench when at least 8 of its bench periods hold 10 or more first-review waits."""


async def fitness(history: History, config: BenchConfig, repo: str) -> tuple[int, int]:
    """How many of the repository's bench periods hold at least `FIT_WAITS` first-review waits, and how many it has.
    It reads counts only, never a judgment, so it may look at a held-out repository before the freeze."""
    periods = bench_periods(await history.state(repo), config.last_end, config.period_days)
    enough = 0
    for period in periods:
        records, _ = await history.window(repo, period)
        enough += SIGNALS[WAIT](period, records).n >= FIT_WAITS
    return enough, len(periods)


def quiet(finding: Finding) -> bool:
    """No signal is unusual. A plant then shows what the bench planted, not a real event."""
    return all(entry.status != "unusual" for entry in finding.signals)


def own_signals(plant: str) -> set[str]:
    """The wait, and the whole-period signals that the plant's cause expects."""
    rule = RULES.get(CAUSES[plant])
    return {WAIT} | ({signal for signal in rule.signals if signal in SIGNALS} if rule else set())


def usual_for(finding: Finding, plant: str) -> bool:
    """The wait and the plant's own signals are usual: the fallback when a repository has too few quiet periods."""
    return all(entry.status == "usual" for entry in finding.signals if entry.signal in own_signals(plant))


async def build(history: History, config: BenchConfig, repos: list[str]) -> tuple[list[Case], list[str]]:
    """The cases of these repositories, and a note for each repository with too few quiet periods."""
    cases, notes = [], []
    for repo in repos:
        periods = bench_periods(await history.state(repo), config.last_end, config.period_days)
        findings = [await history.untouched(repo, period) for period in periods]
        calm = [period for period, finding in zip(periods, findings, strict=True) if quiet(finding)]
        few = len(calm) < config.min_quiet
        if few:
            notes.append(f"{repo}: {len(calm)} quiet periods of {len(periods)}, so each plant uses the periods where "
                         "the wait and its own signals are usual")  # fmt: skip
        for plant, settings_list in config.plants.items():
            chosen = [p for p, f in zip(periods, findings, strict=True) if usual_for(f, plant)] if few else calm
            for period in chosen:
                for settings in settings_list:
                    if plant == "group_slowed":
                        group = await _group(history, repo, period, settings["split"], config.seed)
                        if group is None:
                            continue  # no group of the split has enough waits to judge
                        settings = {"split": settings["split"], "group": group, "k": settings["k"]}
                    cases.append(Case(repo, period, plant, settings, config.seed))
    return cases, notes


def write(path: Path, cases: list[Case]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(case.to_json()) + "\n" for case in cases))


def read(path: Path) -> list[Case]:
    return [Case.from_json(json.loads(line)) for line in path.read_text().splitlines()]


async def _group(history: History, repo: str, period: Period, split: str, seed: int) -> str | None:
    """A seeded draw among the split's groups that hold enough waits in the period to be judged, or None."""
    records, _ = await history.window(repo, period)
    parts = groups(split, [*period.baseline(), period], records)
    judged = [name for name, part in parts.items() if SIGNALS[WAIT](period, part).n >= history.rules.min_n]
    return Random(f"{seed}/{repo}/{period}/{split}").choice(judged) if judged else None
