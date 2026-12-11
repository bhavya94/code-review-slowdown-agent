"""Layer 1 on conftest.py's flat twelve weeks, the tuning rule, and the seeded bootstrap."""

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest

from review_health.bench.config import BenchConfig, Case
from review_health.bench.detection import DetectorScores, choose, scores, sweep, untouched
from review_health.bench.history import History
from review_health.bench.stats import Share, share
from review_health.cli import main
from review_health.config import Settings
from review_health.store.store import Store

RULES = Settings.load({}).detector
REPO = "nordlys-labs/tide"
CONFIG = BenchConfig(seed=1, period_days=7, last_end=date(2026, 11, 16), min_quiet=2, frozen=False,
                     repositories={"tune": [REPO], "held-out": []}, plants={"slowdown": [{"k": 10.0}]})  # fmt: skip


@pytest.fixture
async def history(flat_weeks_db: Path) -> AsyncIterator[History]:
    history = History(await Store.open(flat_weeks_db), RULES)
    yield history
    await history.close()


async def test_a_flat_history_is_never_flagged_and_a_huge_slowdown_always_is(history: History) -> None:
    periods = await untouched(history, CONFIG, [REPO], RULES)
    slowdowns = [Case(REPO, period, "slowdown", {"k": 10.0}, 1) for _, period, _ in periods]
    found = await scores(history, periods, slowdowns, RULES)
    # Four bench periods, each a copy of the weeks before it: no flag, and no unusual signal at all.
    assert (found.flag_rate.hits, found.flag_rate.n, found.any_rate.hits) == (0, 4, 0)
    # Waits of 4 to 6 hours times 10 give a median of 50 against 5: each of the four is flagged.
    assert (found.recall[10.0].hits, found.recall[10.0].n, found.recall[10.0].value) == (4, 4, 1.0)


async def test_the_sweep_tries_five_thresholds_and_the_rule_takes_the_lowest_that_qualifies(history: History) -> None:
    table = await sweep(history, CONFIG, [REPO], RULES)
    assert [(row.threshold, row.watch) for row in table] == [(2.5, 1.0), (3.0, 1.5), (3.5, 2.0), (4.0, 2.5),
                                                             (5.0, 3.5)]  # fmt: skip
    assert all(row.flag_rate.hits == 0 and row.recall[10.0].hits == 4 for row in table)
    assert choose(table).threshold == 2.5  # every row flags 0%: the lowest threshold wins


def row(threshold: float, flags: int) -> DetectorScores:
    return DetectorScores(threshold, threshold - 1.5, Share(flags, 40, None, None), Share(0, 40, None, None), {})


def test_the_rule_falls_back_to_the_lowest_flag_rate() -> None:
    # 2.5 flags 8 of 40 (20%), 3.0 flags 5 (12.5%), 3.5 flags 4 (10%): 3.5 is the lowest at 10% or less.
    assert choose([row(2.5, 8), row(3.0, 5), row(3.5, 4), row(4.0, 2)]).threshold == 3.5
    # None at 10% or less: the lowest flag rate wins, here 4.0 with 6 of 40 (15%).
    assert choose([row(2.5, 9), row(3.0, 8), row(4.0, 6), row(5.0, 7)]).threshold == 4.0


def test_a_share_has_a_seeded_interval() -> None:
    assert (share([True] * 5).value, share([True] * 5).low, share([True] * 5).high) == (1.0, 1.0, 1.0)
    mixed = [True, False, False, True, False, True, False, False, False, False]  # 3 of 10
    assert share(mixed) == share(mixed) and share(mixed).value == 0.3
    low, high = share(mixed).low, share(mixed).high
    assert low is not None and high is not None and low < 0.3 < high
    assert share([]) == Share(0, 0, None, None) and str(share([])) == "- (0)"


def test_the_tuning_command_takes_no_held_out_option(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_code:
        main(["bench", "tune", "--held-out"])
    assert exit_code.value.code == 2 and "unrecognized arguments: --held-out" in capsys.readouterr().err
