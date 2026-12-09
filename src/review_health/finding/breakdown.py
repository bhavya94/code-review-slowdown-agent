"""The breakdown: one signal cut by one split, each group judged against its own 8 baseline values."""

from review_health.config import DetectorRules
from review_health.finding.detector import judge
from review_health.finding.facts import JudgedFact, fact, judged
from review_health.signals.definitions import SIGNALS, Reading, Records
from review_health.signals.periods import Period
from review_health.signals.splits import SPLITS, groups


def breakdown(signal: str, split: str, period: Period, records: Records, rules: DetectorRules) -> list[JudgedFact]:
    """Two judged facts per group: the signal for the group, and the group's share of the period's items.

    The share is its own signal: `share_of_reviews` for the reviewer split, `share_of_opened` for the others.
    """
    if signal not in SPLITS.get(split, ()):
        raise ValueError(f"The split {split!r} does not apply to {signal!r}.")
    window = [*period.baseline(), period]
    share, counted = ("share_of_reviews", "reviews_done") if split == "reviewer" else ("share_of_opened", "prs_opened")
    totals = [SIGNALS[counted](each, records).n for each in window]
    facts = []
    for group, part in groups(split, window, records).items():
        readings = [SIGNALS[signal](each, part) for each in window]
        shares = [_share(SIGNALS[counted](each, part).n, total) for each, total in zip(window, totals, strict=True)]
        for name, values in ((signal, readings), (share, shares)):
            verdict = judge(values[-1], values[:-1], rules)
            facts.append(judged(fact(name, period, values[-1], split, group), verdict))
    return facts


def _share(part: int, whole: int) -> Reading:
    return Reading(part / whole if whole else None, whole, "share")
