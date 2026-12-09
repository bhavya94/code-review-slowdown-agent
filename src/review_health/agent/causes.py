"""The fixed cause list, and the evidence each cause expects. The checker compares each verdict with its facts."""

from collections.abc import Mapping
from dataclasses import dataclass

from review_health.finding.facts import Fact, JudgedFact

WAIT = "median_first_review_wait_hours"  # the headline signal


@dataclass(frozen=True)
class Cause:
    """A cause, and the facts it expects: these signals, in this part of the period, moving this way.

    `where` is `all` for the whole period, `split` for any group of any split, or the name of one split.
    `direction` is None for the one cause that expects a status, `too_few`, rather than a move.
    """

    id: str
    expects: str
    signals: frozenset[str]
    where: str
    direction: str | None

    def is_about(self, fact: JudgedFact) -> bool:
        signal, part, _ = fact.id.split("/")
        split = part.split(":")[0]
        in_place = {"all": split == "all", "split": split != "all"}.get(self.where, split == self.where)
        return signal in self.signals and in_place

    def supports(self, fact: JudgedFact, facts: Mapping[str, Fact]) -> bool:
        """The fact shows what this cause expects. `facts` holds the run's other facts, for `mix_shifted`."""
        if not self.is_about(fact):
            return False
        if self.direction is None:
            return fact.status == "too_few"
        moved = fact.status == "unusual" and fact.direction == self.direction
        return moved and (self.id != "mix_shifted" or _slow_group(fact, facts))

    def rules_out(self, fact: JudgedFact) -> bool:
        """The fact is about this cause, and is usual or moved the other way."""
        if not self.is_about(fact):
            return False
        if self.direction is None:
            return fact.status in ("usual", "unusual")
        return fact.status == "usual" or (fact.status == "unusual" and fact.direction != self.direction)


def _slow_group(share: JudgedFact, facts: Mapping[str, Fact]) -> bool:
    """The group's usual wait is above the usual wait of the whole period. Both facts must be in the run."""
    _, part, period = share.id.split("/")
    group, overall = facts.get(f"{WAIT}/{part}/{period}"), facts.get(f"{WAIT}/all:all/{period}")
    if not isinstance(group, JudgedFact) or not isinstance(overall, JudgedFact):
        return False
    return group.center is not None and overall.center is not None and group.center > overall.center


CAUSES = {
    cause.id: cause
    for cause in (
        Cause("more_prs_arrived", "prs_opened unusual and up.", frozenset({"prs_opened"}), "all", "up"),
        Cause("less_review_done", "active_reviewers or reviews_done unusual and down.",
              frozenset({"active_reviewers", "reviews_done"}), "all", "down"),
        Cause("one_reviewer_stepped_back", "In the reviewer split of reviews_done: one group unusual and down.",
              frozenset({"reviews_done"}), "reviewer", "down"),
        Cause("bots_reviewed_instead", "bot_review_share unusual and up.", frozenset({"bot_review_share"}), "all",
              "up"),
        Cause("mix_shifted", "In a split of share_of_opened: a group unusual and up, and that group's usual wait is "
              "above the overall center.", frozenset({"share_of_opened"}), "split", "up"),
        Cause("one_group_got_slower", f"In a split of {WAIT}: a group unusual and up.", frozenset({WAIT}), "split",
              "up"),
        Cause("team_did_less_overall", "prs_merged or issues_closed unusual and down.",
              frozenset({"prs_merged", "issues_closed"}), "all", "down"),
        Cause("sample_too_small", f"The headline fact, {WAIT} for the whole period, has the status too_few.",
              frozenset({WAIT}), "all", None),
    )
}  # fmt: skip
