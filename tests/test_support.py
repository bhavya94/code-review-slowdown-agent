"""Layer 2 on conftest.py's toy histories, and its scores on a small hand-made set of results."""

from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

from review_health.bench.config import Case
from review_health.bench.history import History
from review_health.bench.support import RuleResult, judge, scores, supportable
from review_health.config import Settings
from review_health.finding.service import judge_period
from review_health.signals.periods import Period
from review_health.store.store import Store

RULES = replace(Settings.load({}).detector, threshold=3.5, watch=2.0)  # the toy histories' numbers assume these
REPO = "nordlys-labs/tide"
FLAT_WEEK = Period(date(2026, 11, 9), date(2026, 11, 16))  # the last of conftest.py's flat twelve weeks
NINE_WEEK = Period(date(2026, 11, 9), date(2026, 11, 16))  # the slow last week of conftest.py's nine weeks


async def causes(db: Path, case: Case) -> frozenset[str]:
    history = History(await Store.open(db), RULES)
    try:
        records, synced_through = await history.planted(case)
        return supportable(judge_period(REPO, case.period, records, synced_through, RULES), records, case.period, RULES)
    finally:
        await history.close()


async def test_bots_taking_over_may_be_supported(flat_weeks_db: Path) -> None:
    # 17 of the week's 24 reviews by people become a bot's: a bot share of 71% against a usual 0%.
    found = await causes(flat_weeks_db, Case(REPO, FLAT_WEEK, "bots_took_over", {"share": 0.7}, 1))
    assert "bots_reviewed_instead" in found


async def test_one_reviewer_stepping_back_may_not_be_supported_with_no_other_reviewer(nine_weeks_db: Path) -> None:
    # ben-osei reviews everything. With his reviews gone, the reviewer split holds no other group that stays usual,
    # so the rules cannot place the change in one reviewer. Less review done, for the whole period, they can.
    found = await causes(nine_weeks_db, Case(REPO, NINE_WEEK, "reviewer_out", {}, 1))
    assert "one_reviewer_stepped_back" not in found and "less_review_done" in found


async def test_only_flagged_cases_and_restraint_plants_are_judged(flat_weeks_db: Path) -> None:
    history = History(await Store.open(flat_weeks_db), RULES)
    try:
        planted: list[tuple[str, dict[str, float]]] = [
            ("slowdown", {"k": 10.0}),
            ("slowdown", {"k": 1.0}),
            ("none", {}),
        ]
        results = await judge(
            history, [Case(REPO, FLAT_WEEK, plant, settings, 1) for plant, settings in planted], RULES
        )
    finally:
        await history.close()
    # A tenfold slowdown is flagged, and a flat week supports no cause. A slowdown of 1 is not flagged, so it is not
    # judged; a none case is judged anyway.
    assert [(result.flagged, result.supportable) for result in results] == [
        (True, frozenset()), (False, frozenset()), (False, frozenset())]  # fmt: skip


def result(plant: str, flagged: bool, *found: str) -> RuleResult:
    return RuleResult(Case(REPO, FLAT_WEEK, plant, {}, 1), flagged, frozenset(found))


def test_the_scores_per_plant_by_hand() -> None:
    table = {row.plant: row for row in scores([
        result("bots_took_over", True, "bots_reviewed_instead"),
        result("bots_took_over", True, "bots_reviewed_instead", "less_review_done"),
        result("bots_took_over", False),
        result("sample_shrunk", False, "sample_too_small"),
        result("sample_shrunk", False, "sample_too_small", "team_did_less_overall"),
        result("slowdown", True),
        result("slowdown", True, "one_group_got_slower"),
    ])}  # fmt: skip
    bots = table["bots_took_over"]
    # Two of three are flagged. Both may support the planted cause; one may also support another.
    assert (bots.cases, bots.judged, bots.supportable.hits, bots.ambiguous.hits, bots.ambiguous.n) == (3, 2, 2, 1, 2)
    assert bots.others == Counter({"less_review_done": 1}) and bots.restraint.n == 0
    shrunk = table["sample_shrunk"]
    # Judged though not flagged. Both may support sample_too_small; one also lets team_did_less_overall through.
    assert (shrunk.judged, shrunk.supportable.hits, shrunk.restraint.hits, shrunk.restraint.n) == (2, 2, 1, 2)
    slowdown = table["slowdown"]
    # No cause on the list to find: no supportable share. One of two holds back.
    assert (slowdown.supportable.n, slowdown.restraint.hits, slowdown.restraint.n) == (0, 1, 2)
