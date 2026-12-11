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
    `concentrated` asks that another group of the same split stays usual, so a group effect is not the whole period's.
    `slow_group` asks that the group's usual wait is above the whole period's usual wait, so its rise can slow it.
    A borderline fact neither supports a cause nor rules one out.
    """

    id: str
    expects: str
    signals: frozenset[str]
    where: str
    direction: str | None
    concentrated: bool = False
    slow_group: bool = False

    def is_about(self, fact: JudgedFact) -> bool:
        signal, part, _ = fact.id.split("/")
        split = part.split(":")[0]
        in_place = {"all": split == "all", "split": split != "all"}.get(self.where, split == self.where)
        return signal in self.signals and in_place

    def support_gap(self, cited: list[JudgedFact], facts: Mapping[str, Fact]) -> str | None:
        """None when the cited facts support the cause; otherwise what is missing, for the model to read.

        `facts` holds every fact of the run: the groups that a cited fact is compared with.
        """
        shown = [fact for fact in cited if self.is_about(fact) and self.shows(fact, facts)]
        if not shown:
            return f"no fact it cites shows: {self.expects}"
        if self.concentrated and not any(_usual_sibling(fact, facts) for fact in shown):
            return (f"no other group of the same split and signal as {shown[0].id} is usual in this run, so the change "
                    "is not shown to sit in one group. Cite a split where another group is usual, or say "
                    "still_possible")  # fmt: skip
        return None

    def rule_out_gap(self, cited: list[JudgedFact]) -> str | None:
        """None when the cited facts rule the cause out; otherwise what is missing.

        A whole-period cause needs each of its signals cited, and each usual or moved the other way.
        """
        about = [fact for fact in cited if self.is_about(fact)]
        if self.where != "all":
            if any(self._against(fact) for fact in about):
                return None
            return "no fact it cites is of a signal it expects and usual, or moved the other way"
        gaps = []
        for signal in sorted(self.signals):
            fact = next((fact for fact in about if fact.id.startswith(f"{signal}/")), None)
            if fact is None:
                gaps.append(f"it must cite the whole-period fact of {signal}")
            elif not self._against(fact):
                gaps.append(f"{fact.id} is {fact.status}, not usual or moved the other way")
        return "; ".join(gaps) or None

    def shows(self, fact: JudgedFact, facts: Mapping[str, Fact]) -> bool:
        """The fact moved the way the cause expects. It may still need a usual sibling to support the cause."""
        if self.direction is None:
            return fact.status == "too_few"
        moved = fact.status == "unusual" and fact.direction == self.direction
        return moved and (not self.slow_group or _slow_group(fact, facts))

    def _against(self, fact: JudgedFact) -> bool:
        if self.direction is None:
            return fact.status in ("usual", "unusual")
        return fact.status == "usual" or (fact.status == "unusual" and fact.direction != self.direction)


def _usual_sibling(fact: JudgedFact, facts: Mapping[str, Fact]) -> bool:
    """Another group of the same split and signal, in the same period, is usual: not too_few, not borderline."""
    signal, part, period = fact.id.split("/")
    split = part.split(":")[0]
    return any(isinstance(other, JudgedFact) and other.status == "usual" and other.id != fact.id
               and other.id.startswith(f"{signal}/{split}:") and other.id.endswith(f"/{period}")
               for other in facts.values())  # fmt: skip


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
        Cause("one_reviewer_stepped_back", "In the reviewer split of reviews_done: one group unusual and down, "
              "while another group stays usual.", frozenset({"reviews_done"}), "reviewer", "down", concentrated=True),
        Cause("bots_reviewed_instead", "bot_review_share unusual and up.", frozenset({"bot_review_share"}), "all",
              "up"),
        Cause("mix_shifted", "In a split of share_of_opened: a group unusual and up, and that group's usual wait is "
              "above the overall center.", frozenset({"share_of_opened"}), "split", "up", slow_group=True),
        Cause("one_group_got_slower", f"In a split of {WAIT}: a group unusual and up, while another group of that "
              "split stays usual.", frozenset({WAIT}), "split", "up", concentrated=True),
        Cause("team_did_less_overall", "prs_merged or issues_closed unusual and down.",
              frozenset({"prs_merged", "issues_closed"}), "all", "down"),
        Cause("sample_too_small", f"The headline fact, {WAIT} for the whole period, has the status too_few.",
              frozenset({WAIT}), "all", None),
    )
}  # fmt: skip
