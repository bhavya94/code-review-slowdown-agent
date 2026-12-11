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

## How strict to be

Grade as a team lead would who reads the report to decide what to do next. A line fails for a fault that could mislead
that reader. It does not fail for loose wording that changes nothing for them.

The service judged each fact by a fixed rule, and the status column holds the result. Take the status as given: a fact
with the status `usual` is usual, whatever its score, and a check may rule a cause out on it. Do not fail a line
because you would judge a score in another way.

The writer saw the whole baseline of each fact. The evidence below lists only the facts that the report cites, with
the usual value and the score of each.

`grounded` passes when:
- a statement describes a cited value against its usual, such as "fewer reviews" for 69 against a usual 177.5, even
  when the status is `usual`;
- a statement links two cited facts with hedged words, such as "goes with" or "in the same period". The line
  `calibrated` covers how sure the wording is;
- a remark about the baseline as a whole agrees with the cited usual value and score.

`grounded` fails when:
- the summary or the meaning states a specific fact that no cited fact covers, and a reader would act on it: an event,
  the state of a person or a group, or a number;
- a statement contradicts a cited fact.

`reasoned` passes when the cause is `none` and the checks give each verdict with a cited fact: the checks are the
argument that no cause is supported.

`reasoned` fails when the likely cause is only stated, when the text that argues for it contradicts a cited value, or
when the argument supports another cause than the one named.

## How to answer

Call the tool `submit_grade` once, with all five lines. For each line, such as `grounded`, give `grounded_pass`, true or
false, and `grounded_reason`: one sentence that gives the ground for the grade and quotes the deciding words of the
report in double quotes, exactly as the report or its evidence writes them.
