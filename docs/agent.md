# How the agent works, and what code refuses

One model in a loop investigates one period. It reads the finding, calls read-only tools, and submits a typed report.
The model proposes; code decides what leaves the service.

```
POST investigation -> first message: the finding as facts with IDs
  -> model asks for a tool -> harness checks the call -> tool reads the store -> facts, saved as a step -> model
  -> submit_report -> checker -> passes: saved, numbers from code
                              -> fails once: one repair turn -> fails again: template report from code
```

## The tools

| Tool | Input | Returns |
|---|---|---|
| `signal_history` | one of the 13 signals | its judged fact for the period, and its 8 baseline facts |
| `breakdown` | a signal and a split | per group: the signal's fact and the group's share, each judged against the group's own past |
| `list_pull_requests` | an order and a limit of 1 to 20 | per pull request: wait, time to merge and size as facts, two flags, state |
| `submit_report` | the report | nothing; it ends the run |

Three splits cut the pull request signals:

- `size_band`, by lines changed, from xs to xl;
- `kind`: docs only, touches tests, or other;
- `author_group`: new, occasional or frequent, by the author's pull requests in the other periods.

The `reviewer` split cuts `reviews_done`. A bad tool call comes back to the model as an error result, and counts as a
call. A call past the cap does not run: its error says to submit the report.

## The report and the cause list

The model writes a summary, cause checks, a likely cause, what it means, and up to three actions. Each check names a
cause, a verdict (`supported`, `ruled_out` or `still_possible`), a reason and its fact IDs. The cause list is fixed,
so the bench can grade an answer.

| Cause | Supported when |
|---|---|
| `more_prs_arrived` | `prs_opened` is unusual and up. |
| `less_review_done` | `active_reviewers` or `reviews_done` is unusual and down. |
| `one_reviewer_stepped_back` | In the reviewer split of `reviews_done`, one group is unusual and down, and another stays usual. |
| `bots_reviewed_instead` | `bot_review_share` is unusual and up. |
| `mix_shifted` | In a split of `share_of_opened`, a group is unusual and up, and its usual wait is above the whole period's. |
| `one_group_got_slower` | In a split of the wait, a group is unusual and up, and another stays usual. |
| `team_did_less_overall` | `prs_merged` or `issues_closed` is unusual and down. |
| `sample_too_small` | The whole period's wait is `too_few`. |
| `none_of_these` | No cause on the list fits; any verdict. |

## What code checks, on every report

- Every fact ID that it cites came from the first message or from a tool in this run.
- No text field holds a digit. The model writes `{{fact:ID}}`, `{{n:ID}}`, `{{center:ID}}` or `{{score:ID}}`. Code
  fills in the number with its unit. The checker refuses a unit right after a placeholder, such as "hours".
- A `supported` check cites a fact that shows what its cause expects. A group cause, `one_group_got_slower` or
  `one_reviewer_stepped_back`, also needs another group of the same split that stays usual. Otherwise the change
  belongs to the whole period, not to one group.
- A `ruled_out` check on a whole-period cause cites the fact of each of its signals. Each of them is usual, or moved
  the other way. A borderline fact neither supports a cause nor rules one out.
- The likely cause rests on a supported check.
- The shape: known causes and verdicts, and one to five sentences of summary. Each reason and the meaning hold one to
  three sentences, and there are at most three actions.

Code adds three parts to a report that passes:

1. The text with its numbers.
2. The evidence chain: each cited fact, its judgment, and the step that returned it.
3. The run record: model turns, tokens, cost, time, model and prompt version, and two counts of tool calls.
   `read_tool_calls` counts the calls that count against the cap. A bad call counts; a call refused at the cap does
   not. `submissions` counts the reports submitted: more than one means that the first did not pass.

## The confidence

The confidence is a lookup in `config/confidence.json`, which the bench fits. It means one thing: of bench reports with
similar evidence, this share named the cause that the bench planted. Code computes the evidence key from the typed
report and its cited facts, never from the model's words. When the table has the run's model and prompt version, the
report says `calibrated_on_planted_problems`. Otherwise, and for every template report, the confidence is `null`,
marked `not_calibrated`.

The figure is weak. The table has three bins, fitted on 30 tuning runs. On the held-out runs it scored worse than a
constant forecast, as How we measure it shows. Planted problems are also simpler than real ones. So the figure does
not say how often a report on a real period is right. Each saved report has a `confidence_note` that code writes,
never the model. It gives the figure as a percent, with the counts behind it and its limit. With no figure, it says
why there is none.

## The caps and the template

The TOML file holds the caps:

| Cap | Value |
|---|---|
| Tool calls before the report | 8 |
| Model turns | 12 |
| Seconds | 90 |
| Dollars per run | 1 |
| Dollars for every investigation in the store | 5 |

A tool call past its cap gets an error, and the run goes on. Any other cap that is hit ends the run with the template
report, which names the cap. So do no model key, a model error, and a report that fails the checker twice. The
template lists the unusual signals and the caveats, all from code.

## What the model cannot do

Each line names the test that proves it.

| The model cannot | Because | Test |
|---|---|---|
| Invent a number | No text field may hold a digit. Code writes each number from a fact. | `tests/test_checker.py`: `test_a_digit_outside_a_placeholder_is_caught`, `test_a_unit_right_after_a_placeholder_is_caught` |
| Cite a fact that no tool returned | The checker knows each fact ID of the run. | `tests/test_checker.py`: `test_an_unknown_fact_id_is_caught_in_a_placeholder_and_in_a_check` |
| Call a verdict that its facts do not support | The cause rules check each verdict against its facts. | `tests/test_checker.py`: `test_a_supported_verdict_needs_a_fact_that_shows_its_cause`, `test_a_ruled_out_verdict_needs_every_signal_of_its_cause`, `test_a_likely_cause_needs_a_supported_check` |
| Name a cause that is not on the list | The report type takes known causes and verdicts only. | `tests/test_report.py`: `test_a_report_takes_known_causes_and_verdicts_only` |
| See a login, or any text from GitHub | The queries ask for no title, description or comment, and the store holds no text. Reviewers appear as `reviewer_a`, `reviewer_b`, ranked by their usual review count. | `tests/test_github_client.py`: `test_queries_ask_for_no_text`; `tests/test_investigation_routes.py`: `test_no_login_reaches_the_model_or_any_reply` |
| Pass a cap | Code counts each call, turn, second and dollar. | `tests/test_investigator.py`: `test_each_cap_ends_the_run_with_a_template_that_names_it` |
| Set its own confidence | Code looks the figure up from the typed report. | `tests/test_confidence.py`: `test_the_evidence_key_comes_from_the_report_and_its_facts` |

What the model can still get wrong: it can name a wrong cause that the rules allow, as How we measure it shows. It can
also put a placeholder in the wrong sentence, such as a sample size given as a wait. The checker reads numbers and
verdicts, not meaning.
