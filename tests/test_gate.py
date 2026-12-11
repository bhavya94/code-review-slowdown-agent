"""The gate on conftest.py's flat twelve weeks: it passes when nothing changed, and fails when a score falls."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from review_health.agent.causes import CAUSES
from review_health.bench import gate
from review_health.bench.config import BenchConfig, Case
from review_health.bench.history import History
from review_health.config import DetectorRules, Settings
from review_health.signals.periods import Period
from review_health.store.store import Store

RULES = replace(Settings.load({}).detector, threshold=3.5, watch=2.0)  # the toy history's numbers assume these
REPO = "nordlys-labs/tide"
WEEK = Period(date(2026, 11, 9), date(2026, 11, 16))
CONFIG = BenchConfig(seed=1, period_days=7, last_end=date(2026, 11, 16), min_quiet=2, frozen=False,
                     repositories={"tune": [REPO], "held-out": []}, plants={})  # fmt: skip
# Small changes wait 4 to 6 hours times 3: the median of all 24 is (6 + 12) / 2 = 9 against 5, a score of 4. Flagged,
# and one size band slowed while the other stays usual: one_group_got_slower may be supported.
LISTED = [Case(REPO, WEEK, "group_slowed", {"split": "size_band", "group": "s", "k": 3.0}, 1),
          Case(REPO, WEEK, "slowdown", {"k": 10.0}, 1), Case(REPO, WEEK, "none", {}, 1)]  # fmt: skip


@pytest.fixture
async def history(flat_weeks_db: Path) -> AsyncIterator[History]:
    history = History(await Store.open(flat_weeks_db), RULES)
    yield history
    await history.close()


async def values(history: History, rules: DetectorRules) -> dict[str, float | None]:
    found = await gate.measure(history, CONFIG, [REPO], LISTED, [], rules, None)
    return {name: value.value for name, value in gate.flat(found).items()}


async def test_the_gate_passes_when_nothing_changed(history: History) -> None:
    baseline = await values(history, RULES)
    assert baseline["layer2/group_slowed/supportable"] == 1.0 and baseline["layer1/any_unusual_rate"] == 0.0
    assert gate.fallen(baseline, await values(history, RULES), margin=0.02) == []


async def test_a_lowered_threshold_makes_the_gate_fail(history: History) -> None:
    baseline = await values(history, RULES)
    lowered = await values(history, replace(RULES, threshold=0.0, watch=0.0))  # every judged signal is unusual
    assert "layer1/any_unusual_rate: 0.000 before, 1.000 now" in gate.fallen(baseline, lowered, margin=0.02)


async def test_a_broken_cause_rule_makes_the_gate_fail(history: History, monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = await values(history, RULES)
    monkeypatch.setitem(CAUSES, "one_group_got_slower", replace(CAUSES["one_group_got_slower"], direction="down"))
    fell = gate.fallen(baseline, await values(history, RULES), margin=0.02)
    assert fell == ["layer2/group_slowed/supportable: 1.000 before, 0.000 now"]


def test_a_fall_past_the_margin_by_hand() -> None:
    baseline = {"layer1/flag_rate": 0.05, "layer3/m 4/cause_match": 0.5, "layer3/m 4/agreement": 0.8}
    # A flag rate falls by rising. 0.49 is within 0.02 of 0.5. The agreement score is gone.
    now: dict[str, float | None] = {"layer1/flag_rate": 0.10, "layer3/m 4/cause_match": 0.49}
    assert gate.fallen(baseline, now, margin=0.02) == ["layer1/flag_rate: 0.050 before, 0.100 now",
                                                       "layer3/m 4/agreement: 0.800 before, none now"]  # fmt: skip
