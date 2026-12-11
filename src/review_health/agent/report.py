"""The report the model submits. Its answer is typed: a cause from a fixed list and a verdict from three words.

So code can check the answer, and a later bench can grade it. Every number in the text is a placeholder such as
`{{fact:prs_opened/all:all/2026-11-10..2026-11-24}}`, and code fills it in.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CauseId = Literal[
    "more_prs_arrived",
    "less_review_done",
    "one_reviewer_stepped_back",
    "bots_reviewed_instead",
    "mix_shifted",
    "one_group_got_slower",
    "team_did_less_overall",
    "sample_too_small",
]
Verdict = Literal["supported", "ruled_out", "still_possible"]
NO_DIGITS = "No digits: write each number as a placeholder, such as {{fact:ID}}."


class Check(BaseModel):
    """One cause checked against the facts."""

    model_config = ConfigDict(extra="forbid")

    cause: CauseId | Literal["none_of_these"]
    verdict: Verdict
    reason: str = Field(description=f"One to three sentences. {NO_DIGITS}")
    fact_ids: list[str] = Field(description="One or more fact IDs that the tools or the first message returned.")


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(description=f"One to five sentences on what is unusual. {NO_DIGITS}")
    checks: list[Check]
    likely_cause: CauseId | Literal["none"] = Field(description="A cause with a supported check, or none.")
    meaning: str = Field(description=f"One to three sentences on what it means for the team. {NO_DIGITS}")
    actions: list[str] = Field(description=f"Zero to three short suggestions. {NO_DIGITS}")
