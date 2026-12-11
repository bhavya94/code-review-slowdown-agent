"""A share with its count, and a 90% interval from a seeded bootstrap over cases. Standard library only."""

from collections.abc import Sequence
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


def share(outcomes: Sequence[bool], seed: int = SEED) -> Share:
    """The share of true outcomes. The interval holds the middle 90% of the shares of `DRAWS` resamples."""
    n = len(outcomes)
    if not n:
        return Share(0, 0, None, None)
    rng = Random(seed)
    draws = sorted(sum(rng.choices(outcomes, k=n)) / n for _ in range(DRAWS))
    return Share(sum(outcomes), n, draws[int(0.05 * DRAWS)], draws[int(0.95 * DRAWS) - 1])
