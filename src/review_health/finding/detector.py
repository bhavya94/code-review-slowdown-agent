"""The detector: is one signal's value usual against its baseline? Pure math on the readings."""

from dataclasses import dataclass
from statistics import median

from review_health.config import DetectorRules
from review_health.signals.definitions import Reading

FEWEST_BASELINE_VALUES = 6
MAD_TO_SIGMA = 1.4826  # scales the median absolute deviation to a standard deviation for normal data


@dataclass(frozen=True)
class Verdict:
    center: float | None
    score: float | None
    status: str  # usual, borderline, unusual, too_few or not_available
    direction: str | None  # up or down; None when the value equals the center or cannot be judged


def judge(reading: Reading, baseline: list[Reading], rules: DetectorRules) -> Verdict:
    """Score the value against the median of the baseline, in units of a robust spread with a floor.

    The floor keeps a baseline with zero spread from giving an infinite score.
    """
    if reading.status == "not_available":
        return Verdict(None, None, "not_available", None)
    values = [past.value for past in baseline if past.value is not None]
    if len(values) < FEWEST_BASELINE_VALUES:
        return Verdict(None, None, "too_few", None)
    center = median(values)
    if reading.value is None:
        return Verdict(round(center, 4), None, "too_few", None)
    spread = MAD_TO_SIGMA * median(abs(value - center) for value in values)
    floor = max(rules.relative_floor * abs(center), rules.absolute_floors[reading.unit])
    score = (reading.value - center) / max(spread, floor)
    direction = "up" if score > 0 else "down" if score < 0 else None
    if reading.unit != "count" and reading.n < rules.min_n:
        status = "too_few"
    else:
        status = "unusual" if abs(score) >= rules.threshold else "borderline" if abs(score) >= rules.watch else "usual"
    return Verdict(round(center, 4), round(score, 4), status, direction)  # the same 4 places as a fact's value
