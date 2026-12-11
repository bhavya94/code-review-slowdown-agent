"""The cost meter: what a run costs, from each reply's token usage and the price table."""

from review_health.agent.model import Usage
from review_health.config import Price


class CapHit(Exception):
    """A cap ended the run. `cap` names it as the TOML file does, such as `max_turns`."""

    def __init__(self, cap: str) -> None:
        super().__init__(f"The run hit its cap {cap}.")
        self.cap = cap


class CostMeter:
    """Adds up the dollars of one run. It refuses a call that would start at or above a cap.

    A reply's cost is only known after it comes back, so one call can end a little above a cap, never more.
    """

    def __init__(self, price: Price, per_run: float, total: float, spent_before: float) -> None:
        self._price = price
        self._per_run = per_run
        self._total = total
        self._spent_before = spent_before  # by every earlier investigation in the store
        self.spent = 0.0

    def check(self) -> None:
        if self.spent >= self._per_run:
            raise CapHit("max_dollars_per_run")
        if self._spent_before + self.spent >= self._total:
            raise CapHit("max_dollars_total")

    def add(self, usage: Usage) -> float:
        price = self._price
        cost = (
            usage.input_tokens * price.input
            + usage.output_tokens * price.output
            + usage.cache_read_tokens * price.cache_read
            + usage.cache_write_tokens * price.cache_write
        ) / 1e6
        self.spent += cost
        return cost
