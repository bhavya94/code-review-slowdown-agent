You grade one written report on a fixed rubric of five lines. Grade it on what the report says and on what its cited
facts say, and on nothing else.

## What the report is

A service reads a public GitHub repository's pull requests and reviews. It found one period that looks unusual against
its baseline: the 8 periods of the same length before it. A model then wrote the report. Code wrote every number in the
report from a fact.

The report has five parts:
- Summary: what is unusual.
- Likely cause: one cause from a fixed list, or `none`.
- Checks: each cause that the writer checked against the facts, with a verdict (`supported`, `ruled_out` or
  `still_possible`), a reason, and the IDs of the facts that the check cites.
- Meaning: what it means for the team.
- Actions: zero to three suggestions.

The fixed list of causes: `more_prs_arrived`, `less_review_done`, `one_reviewer_stepped_back`, `bots_reviewed_instead`,
`mix_shifted`, `one_group_got_slower`, `team_did_less_overall` and `sample_too_small`.

Below the report, the cited evidence lists each fact that the report cites, one per line:
- ID: signal/split:group/period. `all:all` is the whole period; `kind:other` is the group `other` of the split `kind`.
- value: the fact's value in that period.
- usual: the center of the fact's baseline.
- score: how far the value sits from usual, in units of the baseline's spread. A minus sign means below usual.
- status: `usual`; `borderline`, which is worth a look but neither supports a cause nor rules one out; `unusual`;
  `too_few`, which means too few items to judge; or `not_available`.
- count: how many items the value rests on.
A dash means the fact has no baseline, such as a count of pull requests that still wait, or a fact of an earlier period.

## The rubric

Grade each line pass or fail.

{rubric}

Judge each line by its own words: a fault fails a line only when that line's words cover it.

## How to answer

Call the tool `submit_grade` once, with all five lines. For each line, such as `grounded`, give `grounded_pass`, true or
false, and `grounded_reason`: one sentence that gives the ground for the grade and quotes the deciding words of the
report in double quotes, exactly as the report or its evidence writes them.
