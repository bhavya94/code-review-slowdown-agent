"""The bake-off: the product's robust score against five classic ways to find an outlier, on layer 1's slowdowns.

Each method scores one value against its baseline values, and a higher score is more unusual and up. One rule picks
every method's threshold, on the tuning repositories only. The cases, the untouched periods and the split are layer
1's. Nothing here changes the product: its detector, its threshold and the case lists stay as they are.
"""

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from statistics import NormalDist, fmean, median, quantiles, stdev
from typing import Any

from review_health.agent.causes import WAIT
from review_health.bench.cases import bench_periods
from review_health.bench.config import BENCH, BenchConfig, Case
from review_health.bench.history import History
from review_health.config import DetectorRules
from review_health.finding.detector import FEWEST_BASELINE_VALUES, MAD_TO_SIGMA
from review_health.signals.definitions import SIGNALS, Records
from review_health.signals.periods import Period

BAKEOFF = BENCH / "bakeoff.json"
MOST_FALSE = 0.05  # the rule: a threshold qualifies when it flags at most this share of untouched periods
BUDGET = 1  # the optimistic view: the threshold flags at most this many held-out untouched periods
Z90 = NormalDist().inv_cdf(0.95)  # the z of a two-sided 90% interval
RULE = (
    "On the tuning repositories only: the threshold that flags the most planted slowdowns, all sizes together, among "
    f"the thresholds that flag at most {MOST_FALSE:.0%} of untouched periods. A tie goes to fewer false flags. The "
    "threshold sits halfway between the lowest score that it flags and the next score below."
)
BUDGET_RULE = (
    f"On the held-out repositories: the same rule, with at most {BUDGET} false flag in the held-out untouched periods. "
    "It is tuned on the held-out set itself, so its recall is optimistic."
)


@dataclass(frozen=True)
class Sample:
    """What every method reads: the period's value, the values of its baseline, and the unit, for the floors."""

    value: float
    baseline: list[float]
    unit: str


type Method = Callable[[Sample, DetectorRules], float]


def robust(sample: Sample, rules: DetectorRules) -> float:
    """As the product has it: (value - median) / max(1.4826 x MAD, the floors)."""
    center = median(sample.baseline)
    spread = MAD_TO_SIGMA * median(abs(value - center) for value in sample.baseline)
    return (sample.value - center) / max(spread, _floor(center, sample.unit, rules))


def robust_no_floor(sample: Sample, rules: DetectorRules) -> float:
    """(value - median) / (1.4826 x MAD), with no floor."""
    center = median(sample.baseline)
    return _ratio(sample.value - center, MAD_TO_SIGMA * median(abs(value - center) for value in sample.baseline))


def z_score(sample: Sample, rules: DetectorRules) -> float:
    """(value - mean) / max(standard deviation, the floors). The deviation is the sample one, over n - 1."""
    center = fmean(sample.baseline)
    return (sample.value - center) / max(stdev(sample.baseline), _floor(center, sample.unit, rules))


def tukey(sample: Sample, rules: DetectorRules) -> float:
    """(value - upper quartile) / interquartile range. Quartiles by linear interpolation, as numpy's default."""
    low, _, high = quantiles(sample.baseline, n=4, method="inclusive")
    return _ratio(sample.value - high, high - low)


def fold_change(sample: Sample, rules: DetectorRules) -> float:
    """value / median: 2.0 is twice the usual wait."""
    return _ratio(sample.value, median(sample.baseline))


def beyond_range(sample: Sample, rules: DetectorRules) -> float:
    """(value - max) / (max - min): how far past the highest baseline value, in units of the baseline's range."""
    return _ratio(sample.value - max(sample.baseline), max(sample.baseline) - min(sample.baseline))


METHODS: dict[str, tuple[str, Method]] = {
    "robust": ("robust score", robust),
    "robust_no_floor": ("robust score, no floors", robust_no_floor),
    "z_score": ("z-score", z_score),
    "tukey": ("Tukey fence", tukey),
    "fold_change": ("fold change", fold_change),
    "beyond_range": ("beyond the range", beyond_range),
}
FLAT = "Where a spread is zero, a value above the baseline scores +inf, so each threshold flags it; one at it scores 0."


def _floor(center: float, unit: str, rules: DetectorRules) -> float:
    """The product's floor on the spread: the larger of a share of the center and the unit's absolute floor."""
    return max(rules.relative_floor * abs(center), rules.absolute_floors[unit])


def _ratio(above: float, spread: float) -> float:
    """above / spread. A spread of zero gives +inf above, -inf below and 0 at the baseline."""
    if spread > 0:
        return above / spread
    return math.inf if above > 0 else -math.inf if above < 0 else 0.0


def sample(period: Period, records: Records, rules: DetectorRules) -> Sample | None:
    """The headline wait of the period and of its baseline periods. None where the product's detector would not judge
    it: no value, fewer than 6 baseline values, or fewer than `min_n` waits. No method flags a None."""
    reading = SIGNALS[WAIT](period, records)
    past = [SIGNALS[WAIT](earlier, records).value for earlier in period.baseline()]
    values = [value for value in past if value is not None]
    if reading.status == "not_available" or reading.value is None or len(values) < FEWEST_BASELINE_VALUES:
        return None
    if reading.unit != "count" and reading.n < rules.min_n:
        return None
    return Sample(reading.value, values, reading.unit)


@dataclass(frozen=True)
class Samples:
    """One set: every bench period as it really was, and the planted slowdowns by size, as layer 1 has them."""

    untouched: list[Sample | None]
    planted: dict[float, list[Sample | None]]

    def pooled(self) -> list[Sample | None]:
        return [found for size in self.planted.values() for found in size]


async def gather(history: History, config: BenchConfig, repos: list[str], slowdowns: list[Case],
                 rules: DetectorRules) -> Samples:  # fmt: skip
    """The samples of one set: the same periods as layer 1's `untouched`, and the same plants as its `scores`."""
    untouched = []
    for repo in repos:
        for period in bench_periods(await history.state(repo), config.last_end, config.period_days):
            records, _ = await history.window(repo, period)
            untouched.append(sample(period, records, rules))
    planted: dict[float, list[Sample | None]] = {}
    for case in slowdowns:
        records, _ = await history.planted(case)
        planted.setdefault(case.settings["k"], []).append(sample(case.period, records, rules))
    return Samples(untouched, dict(sorted(planted.items())))


def scored(samples: Sequence[Sample | None], method: Method, rules: DetectorRules) -> list[float]:
    """Each sample's score. A sample that is not judged scores -inf, below every threshold."""
    return [-math.inf if found is None else method(found, rules) for found in samples]


def flags(scores: Sequence[float], threshold: float) -> int:
    return sum(score >= threshold for score in scores)


def choose(planted: Sequence[float], untouched: Sequence[float], most: float) -> float:
    """The threshold that flags the most planted cases, among those that flag at most `most` untouched periods. A tie
    goes to fewer untouched flags. With none that qualifies, the fewest untouched flags, then the most planted.

    The candidates are the scores seen: between two of them, every threshold flags the same cases. The threshold then
    sits halfway between the chosen score and the next score below it, so it lies on no case.
    """
    seen = sorted({score for score in [*planted, *untouched] if score > -math.inf})
    table = [(flags(planted, t), flags(untouched, t), t) for t in seen or [math.inf]]
    qualified = [row for row in table if row[1] <= most]
    if qualified:
        chosen = max(qualified, key=lambda row: (row[0], -row[1]))[2]
    else:
        chosen = min(table, key=lambda row: (row[1], -row[0]))[2]
    below = [score for score in seen if score < chosen]
    return (chosen + below[-1]) / 2 if below and math.isfinite(chosen) else chosen


def wilson(hits: int, n: int, z: float = Z90) -> tuple[float, float]:
    """The Wilson score interval of hits / n: 90% by default. With no cases, [0, 1]."""
    if n == 0:
        return 0.0, 1.0
    p, z2 = hits / n, z * z
    center = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, center - half), min(1.0, center + half)


def summary(tune: Samples, held: Samples, rules: DetectorRules) -> dict[str, Any]:
    """The counts of every row: the product at its own threshold, then each method at the rule's threshold. Then the
    optimistic view, and which held-out differences are larger than their intervals."""
    rows = [_row("robust", "the product", rules.threshold, tune, held, rules)]
    budget, most = list[dict[str, Any]](), MOST_FALSE * len(tune.untouched)
    for name, (_, method) in METHODS.items():
        threshold = choose(scored(tune.pooled(), method, rules), scored(tune.untouched, method, rules), most)
        rows.append(_row(name, "the rule", threshold, tune, held, rules))
        best = choose(scored(held.pooled(), method, rules), scored(held.untouched, method, rules), BUDGET)
        budget.append(_held_out(name, best, held, rules) | {"chosen_by": "the held-out budget"})
    return {"rule": RULE, "flat": FLAT, "budget_rule": BUDGET_RULE, "rows": rows, "budget": budget,
            "apart": {"rule": apart(rows), "budget": apart(budget)}, "reading": reading(rows, budget)}  # fmt: skip


def _row(name: str, chosen_by: str, threshold: float, tune: Samples, held: Samples,
         rules: DetectorRules) -> dict[str, Any]:  # fmt: skip
    method = METHODS[name][1]
    tuned = {"recall": [flags(scored(tune.pooled(), method, rules), threshold), len(tune.pooled())],
             "false_flags": [flags(scored(tune.untouched, method, rules), threshold), len(tune.untouched)]}  # fmt: skip
    return _held_out(name, threshold, held, rules) | {"chosen_by": chosen_by, "tune": tuned}


def _held_out(name: str, threshold: float, held: Samples, rules: DetectorRules) -> dict[str, Any]:
    """One method at one threshold on the held-out set: recall by plant size, and false flags."""
    label, method = METHODS[name]
    recall = {f"{k:g}": [flags(scored(found, method, rules), threshold), len(found)]
              for k, found in held.planted.items()}  # fmt: skip
    false = [flags(scored(held.untouched, method, rules), threshold), len(held.untouched)]
    return {"method": name, "label": label, "threshold": _number(threshold), "recall": recall, "false_flags": false}


def columns(row: dict[str, Any]) -> dict[str, list[int]]:
    """The held-out shares of a row, by column name: recall at each size, then false flags."""
    return {f"recall at {k}x": counts for k, counts in row["recall"].items()} | {"false flags": row["false_flags"]}


def name_of(row: dict[str, Any]) -> str:
    """A row's name: the method, and `(product)` for the product's own threshold."""
    return f"{row['label']} (product)" if row["chosen_by"] == "the product" else str(row["label"])


def separated(first: list[int], second: list[int]) -> bool:
    """The two shares' 90% Wilson intervals do not overlap."""
    (low, high), (other_low, other_high) = wilson(*first), wilson(*second)
    return high < other_low or other_high < low


def apart(rows: list[dict[str, Any]]) -> list[str]:
    """Each held-out difference between two rows that is larger than the intervals, by column."""
    found = []
    for column in columns(rows[0]):
        for first, second in combinations(rows, 2):
            a, b = columns(first)[column], columns(second)[column]
            if separated(a, b):
                found.append(f"{column}: {name_of(first)} {a[0]} of {a[1]}, {name_of(second)} {b[0]} of {b[1]}")
    return found


def reading(rows: list[dict[str, Any]], budget: list[dict[str, Any]]) -> str:
    """One line: what the rule allowed, the product against the best method under it on the largest held-out
    slowdowns, and the same comparison in the optimistic view."""
    product = rows[0]
    size = max(product["recall"], key=float)
    top, best, robust_row = _best(rows[1:], size), _best(budget, size), budget[0]
    (hits, n), base = top["recall"][size], product["recall"][size]
    false, untouched = product["tune"]["false_flags"]
    mine, theirs = robust_row["recall"][size], best["recall"][size]
    optimistic = f"no method flags more than the robust score's {mine[0]} of {n}."
    if best is not robust_row:
        optimistic = (f"{best['label']} flags {theirs[0]} of {n}, and the robust score {mine[0]} of {n}: "
                      f"{_verdict(theirs, mine)}.")  # fmt: skip
    return (f"The rule allows {MOST_FALSE:.0%} false flags on the tuning set, where the product at "
            f"{product['threshold']:.1f} has {false} of {untouched}. Under the rule, the best method held out, "
            f"{top['label']}, flags {hits} of {n} slowdowns of {size}x, against {base[0]} of {n} for the product: "
            f"{_verdict(top['recall'][size], base)}. Tuned on the held-out set to at most {BUDGET} false flag, "
            f"{optimistic}")  # fmt: skip


def _best(rows: list[dict[str, Any]], size: str) -> dict[str, Any]:
    """The first row with the most flags at this size, then the fewest false flags."""
    return max(rows, key=lambda row: (row["recall"][size][0], -row["false_flags"][0]))


def _verdict(first: list[int], second: list[int]) -> str:
    return "a difference larger than the 90% intervals" if separated(first, second) else "within the 90% intervals"


def _number(value: float) -> float | str:
    """A threshold for the file, in full so that it flags the same cases again, or "inf"."""
    return value if math.isfinite(value) else "inf"


def write(summary: dict[str, Any], path: Path = BAKEOFF) -> None:
    path.write_text(json.dumps(summary, indent=2) + "\n")


def read(path: Path = BAKEOFF) -> dict[str, Any] | None:
    """The summary, or None when no file was written."""
    return json.loads(path.read_text()) if path.exists() else None


def shown(summary: dict[str, Any] | None) -> dict[str, Any]:
    """The reply's `bakeoff` part: each row's name, threshold, held-out recall and false flags as text, and the
    reading. Pending while no file is written."""
    if summary is None:
        return {"status": "pending"}
    return {
        "methods": [{"method": row["method"], "label": row["label"], "chosen_by": row["chosen_by"],
                     "threshold": threshold_text(row["threshold"]),
                     "recall": {f"{k}x": f"{hits} of {n}" for k, (hits, n) in row["recall"].items()},
                     "false_flags": "{} of {}".format(*row["false_flags"])} for row in summary["rows"]],
        "reading": summary["reading"],
    }  # fmt: skip


def threshold_text(value: float | str) -> str:
    """A threshold as text: 2 places, or `inf`."""
    return value if isinstance(value, str) else f"{value:.2f}"
