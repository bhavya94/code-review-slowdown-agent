"""A share with its count, and a 90% interval from a seeded bootstrap over cases. Standard library only."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from random import Random

DRAWS = 2000
SEED = 20261209


@dataclass(frozen=True)
class Share:
    """`hits` of `n` cases, with a 90% bootstrap interval. With no cases, the share and its interval are None."""

    hits: int
    n: int
    low: float | None
    high: float | None

    @property
    def value(self) -> float | None:
        return self.hits / self.n if self.n else None

    def __str__(self) -> str:
        if not self.n:
            return "- (0)"
        return f"{self.value:.2f} ({self.hits}/{self.n}) [{self.low:.2f}, {self.high:.2f}]"


@dataclass(frozen=True)
class Product:
    """Two shares multiplied, such as flagged times named right, with a 90% bootstrap interval."""

    first: Share
    second: Share
    low: float | None
    high: float | None

    @property
    def value(self) -> float | None:
        if self.first.value is None or self.second.value is None:
            return None
        return self.first.value * self.second.value

    def __str__(self) -> str:
        counts = f"{self.first.hits}/{self.first.n} x {self.second.hits}/{self.second.n}"
        if self.value is None:
            return f"- ({counts})"
        return f"{self.value:.2f} ({counts}) [{self.low:.2f}, {self.high:.2f}]"


def share(outcomes: Sequence[bool], seed: int = SEED) -> Share:
    """The share of true outcomes. The interval holds the middle 90% of the shares of `DRAWS` resamples."""
    if not outcomes:
        return Share(0, 0, None, None)
    rng = Random(seed)
    low, high = _middle([_mean(rng.choices(outcomes, k=len(outcomes))) for _ in range(DRAWS)])
    return Share(sum(outcomes), len(outcomes), low, high)


def product(first: Sequence[bool], second: Sequence[bool], seed: int = SEED) -> Product:
    """The two shares multiplied. Each draw resamples both lists apart, then multiplies their shares."""
    if not first or not second:
        return Product(share(first), share(second), None, None)
    rng = Random(seed)
    draws = [_mean(rng.choices(first, k=len(first))) * _mean(rng.choices(second, k=len(second))) for _ in range(DRAWS)]
    return Product(share(first), share(second), *_middle(draws))


def mean(values: Sequence[float], seed: int = SEED) -> tuple[float, float, float]:
    """The mean, and the bounds of the middle 90% of the means of `DRAWS` resamples. Such as a Brier score."""
    rng = Random(seed)
    return (_mean(values), *_middle([_mean(rng.choices(values, k=len(values))) for _ in range(DRAWS)]))


def interval[T](items: Sequence[T], statistic: Callable[[Sequence[T]], float | None],
                seed: int = SEED) -> tuple[float, float] | None:  # fmt: skip
    """The bounds of the middle 90% of the statistic over `DRAWS` resamples of the items, such as Cohen's kappa over
    labelled reports. A resample where the statistic is not defined is left out; None when every one is."""
    rng = Random(seed)
    draws = [value for _ in range(DRAWS) if (value := statistic(rng.choices(items, k=len(items)))) is not None]
    return _middle(draws) if draws else None


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _middle(draws: list[float]) -> tuple[float, float]:
    """The bounds of the middle 90% of the draws."""
    ordered = sorted(draws)
    return ordered[int(0.05 * len(ordered))], ordered[int(0.95 * len(ordered)) - 1]
