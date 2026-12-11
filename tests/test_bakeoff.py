"""The bake-off: each method on small baselines with a known answer, the threshold rule on a tiny made-up set, the
command on three cases of conftest.py's flat twelve weeks, and the committed file against the bench's baseline."""

import json
import math
from dataclasses import replace
from datetime import date
from pathlib import Path

import httpx
import pytest

from review_health.api.app import create_app
from review_health.bench import bakeoff, cases
from review_health.bench.bakeoff import (
    Sample,
    beyond_range,
    choose,
    fold_change,
    robust,
    robust_no_floor,
    tukey,
    wilson,
    z_score,
)
from review_health.bench.config import BenchConfig, Case
from review_health.bench.history import History
from review_health.cli import main
from review_health.config import Settings
from review_health.finding.detector import judge
from review_health.signals.definitions import Reading
from review_health.signals.periods import Period
from review_health.store.store import Store

RULES = Settings.load({}).detector  # floors: 10% of the center, and 1 hour
REPO = "nordlys-labs/tide"
SPREAD = Sample(20.0, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0], "hours")
FLAT = [5.0] * 8


def test_each_method_on_a_spread_baseline() -> None:
    # Median 4.5; the absolute deviations have median 2, so the spread is 2.9652, above the 1-hour floor.
    assert robust(SPREAD, RULES) == pytest.approx(15.5 / 2.9652)
    assert robust_no_floor(SPREAD, RULES) == pytest.approx(15.5 / 2.9652)
    assert z_score(SPREAD, RULES) == pytest.approx(15.5 / math.sqrt(6))  # mean 4.5, sample variance 42 / 7
    assert tukey(SPREAD, RULES) == pytest.approx((20 - 6.25) / 3.5)  # quartiles 2.75 and 6.25
    assert fold_change(SPREAD, RULES) == pytest.approx(20 / 4.5)
    assert beyond_range(SPREAD, RULES) == pytest.approx(12 / 7)


def test_the_robust_score_is_the_products() -> None:
    for value, baseline in [(20.0, SPREAD.baseline), (12.0, [10.0, 10.1, 9.9, 10.0, 10.2, 9.8, 10.0, 10.0]),
                            (3.0, [40.0, 2.0, 7.5, 3.3, 12.0, 0.5, 9.0]), (50.0, FLAT)]:  # fmt: skip
        verdict = judge(Reading(value, 20, "hours"), [Reading(past, 20, "hours") for past in baseline], RULES)
        assert round(robust(Sample(value, baseline, "hours"), RULES), 4) == verdict.score


def test_the_floor_holds_a_steady_baseline_back() -> None:
    steady = Sample(12.0, [10.0, 10.1, 9.9, 10.0, 10.2, 9.8, 10.0, 10.0], "hours")
    assert robust(steady, RULES) == pytest.approx(2.0)  # 2 hours over the 1-hour floor
    assert robust_no_floor(steady, RULES) == pytest.approx(2.0 / (1.4826 * 0.05))  # the MAD is 0.05


def test_a_flat_baseline_gives_infinity_where_nothing_floors_the_spread() -> None:
    up, level, down = Sample(50.0, FLAT, "hours"), Sample(5.0, FLAT, "hours"), Sample(4.0, FLAT, "hours")
    assert (robust(up, RULES), z_score(up, RULES), fold_change(up, RULES)) == (45.0, 45.0, 10.0)
    assert robust_no_floor(up, RULES) == tukey(up, RULES) == beyond_range(up, RULES) == math.inf
    assert [method(level, RULES) for _, method in bakeoff.METHODS.values()] == [0.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    assert robust_no_floor(down, RULES) == tukey(down, RULES) == beyond_range(down, RULES) == -math.inf


def test_the_rule_takes_the_most_planted_flags_within_the_false_flag_limit() -> None:
    planted, untouched = [1.0, 2.0, 3.0, 4.0], [5.0, 2.5, *[0.0] * 18]  # 5% of 20 untouched periods: 1 flag
    # 2.0 would flag 3 planted cases but 2 untouched ones. 3.0 flags 2 and 1: the most within the limit. The
    # threshold sits halfway down to the next score, 2.5.
    assert choose(planted, untouched, 0.05 * 20) == 2.75
    # 4.0 and 3.0 both flag the two planted cases; 4.0 flags no untouched period, so it wins the tie.
    assert choose([4.0, 5.0], [3.0, *[0.0] * 19], 1) == 3.5
    # No threshold qualifies: the fewest untouched flags, then the most planted ones.
    assert choose([1.0], [2.0, 2.0, 2.0], 0) == 1.0
    # A case that scores +inf is flagged at every threshold, so the rule may choose +inf.
    assert choose([math.inf, math.inf], [0.0] * 20, 1) == math.inf
    # A case that is not judged scores -inf and is never flagged.
    assert choose([-math.inf, 3.0], [0.0] * 20, 1) == 1.5


async def test_a_sample_is_judged_only_where_the_product_judges(flat_weeks_db: Path) -> None:
    history = History(await Store.open(flat_weeks_db), RULES)
    week = Period(date(2026, 11, 9), date(2026, 11, 16))
    try:
        slower, _ = await history.planted(Case(REPO, week, "slowdown", {"k": 10.0}, 1))
        shrunk, _ = await history.planted(Case(REPO, week, "sample_shrunk", {"keep": 6}, 1))
    finally:
        await history.close()
    assert bakeoff.sample(week, slower, RULES) == Sample(50.0, FLAT, "hours")  # 24 waits of 40, 50 and 60 hours
    assert bakeoff.sample(week, shrunk, RULES) is None  # 6 waits, fewer than the 10 a median needs: too few


def test_the_wilson_interval() -> None:
    low, high = wilson(18, 38)
    assert (round(low, 2), round(high, 2)) == (0.35, 0.60)
    assert wilson(0, 48)[0] == 0.0 and wilson(48, 48)[1] == pytest.approx(1.0) and wilson(0, 0) == (0.0, 1.0)


def test_the_command_on_three_cases(
    flat_weeks_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "bench"
    config = BenchConfig(seed=1, period_days=7, last_end=date(2026, 11, 16), min_quiet=2, frozen=True,
                         repositories={"tune": [REPO], "held-out": [REPO]}, plants={}, root=root)  # fmt: skip
    config.snapshot(REPO).parent.mkdir(parents=True)
    with pytest.raises(SystemExit):
        main(["--database", str(flat_weeks_db), "snapshot", "export", REPO, str(config.snapshot(REPO))])
    weeks = [Period(date(2026, 11, day), date(2026, 11, day + 7)) for day in (2, 9)]
    listed = [Case(REPO, weeks[0], "slowdown", {"k": 3.0}, 1), Case(REPO, weeks[0], "slowdown", {"k": 10.0}, 1),
              Case(REPO, weeks[1], "slowdown", {"k": 10.0}, 1), Case(REPO, weeks[1], "none", {}, 1)]  # fmt: skip
    for name in ("tune", "held-out"):
        cases.write(config.cases_file(name), listed)
    monkeypatch.setattr(BenchConfig, "load", lambda: config)
    capsys.readouterr()
    with pytest.raises(SystemExit) as exit_code:
        main(["bench", "bakeoff"])
    out = capsys.readouterr().out
    assert exit_code.value.code == 0 and "The rule, the same for every method." in out
    summary = json.loads((root / "bakeoff.json").read_text())
    # Four flat bench periods, each a copy of the weeks before it, so every wait is 5 hours. Tripled, it is 15: a
    # robust score of 10 over the 1-hour floor. Times 10, it is 50.
    rows = {(row["method"], row["chosen_by"]): row for row in summary["rows"]}
    product = rows["robust", "the product"]
    assert (product["threshold"], product["recall"], product["false_flags"]) == (5.0, {"3": [1, 1], "10": [2, 2]},
                                                                                 [0, 4])  # fmt: skip
    assert product["tune"] == {"recall": [3, 3], "false_flags": [0, 4]}
    # 5% of 4 periods allows no false flag. The lowest planted score, 10, then sits halfway to the untouched 0.
    assert rows["robust", "the rule"]["threshold"] == rows["z_score", "the rule"]["threshold"] == 5.0
    assert rows["fold_change", "the rule"]["threshold"] == 2.0  # halfway between 3 times and 1 time the usual wait
    # A flat baseline has no spread: what rises past it scores +inf, so the rule's threshold is +inf too.
    assert {rows[name, "the rule"]["threshold"] for name in ("robust_no_floor", "tukey", "beyond_range")} == {"inf"}
    assert all(row["recall"] == {"3": [1, 1], "10": [2, 2]} for row in summary["rows"] + summary["budget"])
    assert summary["apart"] == {"rule": [], "budget": []}
    assert bakeoff.read(root / "bakeoff.json") == summary


def test_the_committed_file_matches_the_baseline_that_make_gate_checks() -> None:
    """The product's row replays layer 1 at 5.0, so it must equal layer 1's shares in `bench/baseline.json`."""
    summary, baseline = bakeoff.read(), json.loads((BenchConfig.load().root / "baseline.json").read_text())["scores"]
    assert summary is not None
    product = summary["rows"][0]
    assert (product["method"], product["chosen_by"], product["threshold"]) == ("robust", "the product", 5.0)
    shares = {f"held-out/layer1/recall_at_{k}x": counts for k, counts in product["recall"].items()}
    shares |= {
        "held-out/layer1/flag_rate": product["false_flags"],
        "tune/layer1/flag_rate": product["tune"]["false_flags"],
    }
    assert {name: hits / n for name, (hits, n) in shares.items()} == {name: baseline[name] for name in shares}
    assert len(summary["rows"]) == 7 and len(summary["budget"]) == 6


async def test_the_evals_reply_carries_the_bakeoff(tmp_path: Path) -> None:
    app = create_app(replace(Settings.load({}), database_path=tmp_path / "empty.db"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            body = (await client.get("/v1/evals")).json()["bakeoff"]
    recall = {"1.5x": "3 of 38", "2x": "6 of 38", "3x": "18 of 38"}
    assert body["methods"][0] == {"method": "robust", "label": "robust score", "chosen_by": "the product",
                                  "threshold": "5.00", "recall": recall, "false_flags": "1 of 48"}  # fmt: skip
    assert [row["method"] for row in body["methods"][1:]] == list(bakeoff.METHODS)
    assert body["reading"].startswith("The rule allows 5% false flags on the tuning set")
    assert bakeoff.shown(None) == {"status": "pending"}
