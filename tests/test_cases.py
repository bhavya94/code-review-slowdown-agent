"""Cases on conftest.py's flat twelve weeks: the bench periods, the case list, and a planted case in a scratch store."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from review_health.bench import cases
from review_health.bench.config import BenchConfig, Case, HeldOutClosed
from review_health.bench.history import History
from review_health.cli import main
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.signals.periods import Period
from review_health.store.store import Store

RULES = Settings.load({}).detector
REPO = "nordlys-labs/tide"
WEEK = Period(date(2026, 11, 9), date(2026, 11, 16))  # the last of the twelve
EARLIER = Period(date(2026, 11, 2), date(2026, 11, 9))
CONFIG = BenchConfig(seed=1, period_days=7, last_end=date(2026, 11, 16), min_quiet=2, frozen=False,
                     repositories={"tune": [REPO], "held-out": ["selene-io/harbor"]},
                     plants={"slowdown": [{"k": 3.0}], "reviews_dropped": [{"share": 0.6}],
                             "group_slowed": [{"split": "size_band", "k": 3.0}], "none": [{}]})  # fmt: skip


@pytest.fixture
async def history(flat_weeks_db: Path) -> AsyncIterator[History]:
    history = History(await Store.open(flat_weeks_db), RULES)
    yield history
    await history.close()


async def test_the_bench_periods_do_not_overlap_and_each_has_its_baseline(history: History) -> None:
    periods = cases.bench_periods(await history.state(REPO), date(2026, 11, 16), 7)
    # Twelve weeks hold four periods with 8 weeks before them: the weeks to 10-26, 11-02, 11-09 and 11-16.
    assert [str(period) for period in periods] == ["2026-10-19..2026-10-26", "2026-10-26..2026-11-02",
                                                   "2026-11-02..2026-11-09", "2026-11-09..2026-11-16"]  # fmt: skip


async def test_the_case_list_is_the_same_on_two_runs_and_changes_with_the_seed(history: History) -> None:
    first, notes = await cases.build(history, CONFIG, [REPO])
    again, _ = await cases.build(history, CONFIG, [REPO])
    assert [case.to_json() for case in again] == [case.to_json() for case in first]
    assert notes == []  # every week is quiet: four quiet periods, at least the two asked for
    assert len(first) == 4 * 4  # four quiet periods, four plant settings
    assert first[0].id == "tide/2026-10-19/slowdown/k=3.0/s1"
    slowed = [case for case in first if case.plant == "group_slowed"]
    assert {case.settings["group"] for case in slowed} <= {"s", "l"}  # the two bands with 12 waits a week
    other, _ = await cases.build(history, replace(CONFIG, seed=2), [REPO])
    assert other[0].id == "tide/2026-10-19/slowdown/k=3.0/s2"
    # The seed also changes what a random plant draws: another 60% of the week's reviews goes.
    one, two = (next(case for case in found if case.plant == "reviews_dropped") for found in (first, other))
    left = [{review.review_id for review in (await history.planted(case))[0].reviews} for case in (one, two)]
    assert left[0] != left[1] and len(left[0]) == len(left[1])


@pytest.mark.parametrize("week", [EARLIER, WEEK])
async def test_a_scratch_store_gives_the_pure_finding_of_a_planted_case(history: History, week: Period) -> None:
    # The window of the earlier week also reads the reviews of the last week, whose pull requests lie outside it.
    case = Case(REPO, week, "slowdown", {"k": 3.0}, 1)
    pure = await history.finding(case)
    scratch = await history.scratch(case)
    try:
        served = await FindingService(scratch, RULES).finding(REPO, week)
    finally:
        await scratch.close()
    assert served == pure
    wait = next(entry for entry in pure.signals if entry.signal == "median_first_review_wait_hours")
    # Waits of 4, 5 and 6 hours become 12, 15 and 18: a median of 15 against a usual 5, past the floor of 1 hour.
    assert (wait.fact.value, wait.center, wait.score, wait.status) == (15.0, 5.0, 10.0, "unusual")


def test_the_held_out_set_stays_closed_until_the_values_are_frozen() -> None:
    assert CONFIG.repos("tune") == [REPO]
    with pytest.raises(HeldOutClosed):
        CONFIG.repos("held-out")
    assert replace(CONFIG, frozen=True).repos("held-out") == ["selene-io/harbor"]


def test_a_case_list_survives_its_file(tmp_path: Path) -> None:
    listed = [Case(REPO, WEEK, "group_slowed", {"split": "kind", "group": "other", "k": 3.0}, 1)]
    cases.write(tmp_path / "cases" / "tune.jsonl", listed)
    assert cases.read(tmp_path / "cases" / "tune.jsonl") == listed
    assert listed[0].to_json()["cause"] == "one_group_got_slower"


def test_the_cli_will_not_build_held_out_cases_before_the_freeze(capsys: pytest.CaptureFixture[str]) -> None:
    assert not BenchConfig.load().frozen  # bench/bench.toml, as committed before the freeze
    with pytest.raises(SystemExit) as exit_code:
        main(["bench", "cases", "--set", "held-out"])
    assert exit_code.value.code == 2 and "stay closed" in capsys.readouterr().out


async def test_fitness_counts_the_periods_with_enough_waits(history: History) -> None:
    # Each of the four bench periods holds 24 waits, past the 10 that a period needs.
    assert await cases.fitness(history, CONFIG, REPO) == (4, 4)
    shrunk = replace(CONFIG, last_end=date(2026, 11, 9), period_days=7)
    assert await cases.fitness(history, shrunk, REPO) == (3, 3)  # one period fewer: the last week is left out
