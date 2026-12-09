# code-review-slowdown-agent

A small Python service that watches how fast a public GitHub repository reviews its pull requests. It copies the
repository's pull requests, reviews and issues into SQLite. For a period you choose, it computes 13 signals and
compares each one with the 8 periods before it. Each signal comes back usual, borderline or unusual, and every number
carries a stable fact ID that a report can cite. An agent can then investigate an unusual period: a model calls
read-only tools, and code checks every word and number of its report before the service saves it.

## Run it

Needs [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you. The tests need no network and no token.

```sh
make setup && make test && make lint
```

The sync reads GitHub with a token from the `GITHUB_TOKEN` environment variable, and from nowhere else. A
fine-grained token with read access to public repositories is enough. Keep it in a `.env` file, which git ignores.

```sh
uv run --env-file .env review-health sync astral-sh/uv            # copy about 150 days of history
uv run --env-file .env review-health serve                         # the API on http://127.0.0.1:8000
curl "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health?from=2026-11-10&to=2026-11-24"
uv run --env-file .env review-health recount astral-sh/uv 2026-11-10 2026-11-24   # check the numbers
```

The API can start a sync too: `POST /v1/repos/{owner}/{repo}/sync`. `GET /v1/repos/{owner}/{repo}/pull-requests`
lists the period's pull requests with their waits, and `/docs` describes every route. The store is
`data/review_health.db`, a copy of GitHub data: to reset it, delete the file, and the next sync rebuilds it.
Settings that are not secret live in `config/review_health.toml`.

## What the headline means, and why

The headline signal is the **median wait for a first review**: for each pull request that opened for review in the
period, the hours from that moment to the first review by another person. It is the stage where an author waits on
someone else and can do nothing about it, so a slowdown there is the one a team feels first.

- **What it counts.** Pull requests by people, not drafts, timed from when they became ready for review. A review
  counts when another person submits it; a self-review or a bot's review does not.
- **What it leaves out.** Pull requests that still wait. A pull request with no review yet has no wait to count, so
  each finding also reports how many still wait: they can only raise the median later.
- **Why a median.** A few pull requests that wait for weeks would swamp a mean. The median says what a typical
  author sees.
- **Why against the repository's own past.** Teams differ: a 4-hour wait is slow for one project and fast for
  another. So the service compares a period with the 8 periods of the same length just before it. It scores the
  distance from their median in units of their spread, with a floor so a very steady past cannot make a tiny change
  look huge. A score of 5.0 or more marks the signal unusual, and 3.5 to 5.0 marks it borderline. A fixed limit would
  be wrong for most repositories.

## Counting rules

| Rule | How it works |
|---|---|
| Period | `[from, to)` in UTC dates, 7 to 31 days long. The baseline is the 8 periods of that length before it. |
| A person | Not a deleted account, not a Bot account, no login ending in `[bot]`, and not in the TOML bot list. |
| Eligible pull request | By a person, not a draft now, and opened for review. |
| Opened for review | The ready-for-review time if it opened as a draft; otherwise its creation time. |
| First review | The earliest review by another person at or after the open time, and not after a merge or close. |
| Which period | A duration belongs to the period its pull request opened in. A count belongs to its event's period. |
| Review pairs | Each reviewer counts once per pull request, on any pull request, whoever wrote it. |
| Later events | Events after the last sync started are ignored, so a finding barely shifts while a sync runs. |
| Text | No title, description, comment or file path is stored. File paths only set two flags, then are dropped. |
| Status | `unusual` at a score of 5.0 or more, either way; `borderline` from 3.5; `usual` below. A median or share of fewer than 10 items is `too_few`, and so is a baseline with fewer than 6 values. Issue signals with issues off are `not_available`. |

The 13 signals: pull requests opened and merged; median time to merge; median wait for a first review; median time
from first review to merge; reviews done; active reviewers; the top-two review share; the unreviewed-merge share;
the bot review share; median change size; issues opened and closed. A repository with issues turned off gets
`not_available` for the two issue signals.

## The agent

One model in a loop investigates one period. It reads the finding, calls read-only tools, and submits a typed report.
The model proposes; code decides what leaves the service.

```
POST investigation -> first message: the finding as facts with IDs
  -> model asks for a tool -> harness checks the call -> tool reads the store -> facts, saved as a step -> model
  -> submit_report -> checker -> passes: saved, numbers from code
                              -> fails once: one repair turn -> fails again: template report from code
```

What code checks, on every report:

- Every fact ID it cites came from the first message or a tool in this run.
- No text field holds a digit. The model writes `{{fact:ID}}`, `{{n:ID}}`, `{{center:ID}}` or `{{score:ID}}`, and
  code fills in the number with its unit. A unit right after a placeholder, such as "hours", is refused.
- A `supported` check cites a fact that shows what its cause expects. A group cause, `one_group_got_slower` or
  `one_reviewer_stepped_back`, also needs another group of the same split that stays usual: otherwise the change is
  the whole period's, not one group's.
- A `ruled_out` check on a whole-period cause cites the fact of each of its signals, and each is usual or moved the
  other way. A borderline fact neither supports a cause nor rules one out.
- The likely cause rests on a supported check. The shape: known causes and verdicts, one to five sentences of
  summary, one to three of each reason and of the meaning, at most three actions.

No title, comment or file path is in the store, so no text from GitHub reaches the model. No login reaches the
model, a report or a reply: reviewers appear as `reviewer_a`, `reviewer_b`, ranked by their usual review count.

### The tools

| Tool | Input | Returns |
|---|---|---|
| `signal_history` | one of the 13 signals | its judged fact for the period, and its 8 baseline facts |
| `breakdown` | a signal and a split | per group: the signal's fact and the group's share, each judged against the group's own past |
| `list_pull_requests` | an order and a limit of 1 to 20 | per pull request: wait, time to merge and size as facts, two flags, state |
| `submit_report` | the report | nothing; it ends the run |

Three splits cut the pull request signals: `size_band` by lines changed, from xs to xl; `kind`, which is docs only,
touches tests, or other; and `author_group`, which is new, occasional or frequent by the author's pull requests in
the other periods. The `reviewer` split cuts `reviews_done`. A bad tool call comes back to the model as an error
result, and counts as a call. A call past the cap does not run: its error says to submit the report.

### The report and the cause list

The model writes a summary, cause checks, a likely cause, what it means, and up to three actions. Each check names a
cause, a verdict (`supported`, `ruled_out` or `still_possible`), a reason and its fact IDs. The causes are fixed, so a
later bench can grade an answer.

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

Code adds three parts. The text with its numbers. The evidence chain: each cited fact, its judgment, and the step
that returned it. The run record: model turns, tokens, cost, time, model and prompt version, and two counts of tool
calls. `read_tool_calls` counts the calls that count against the cap: a bad call does, a call refused at the cap does
not. `submissions` counts the reports submitted: more than one means the first did not pass.

The confidence is a lookup in `config/confidence.json`, which the bench fits. It means one thing: of bench reports with
similar evidence, this share named the cause that the bench planted. Code computes the evidence key from the typed
report and its cited facts, never from the model's words. When the table has the run's model and prompt version, the
report says `calibrated_on_planted_problems`. Otherwise, and for every template report, the confidence is `null`,
marked `not_calibrated`. Planted problems are simpler than real ones, so the figure is not how often a report on a real
period is right. Each saved report also has `confidence_note`, one or two sentences that code writes, never the model:
the figure as a percent, the counts behind it and its limit, or with no figure, why there is none.

### The caps

The TOML file holds them: 8 tool calls before the report, 12 model turns, 90 seconds, 1 dollar per run, and 5 dollars
for every investigation in the store. A tool call past its cap gets an error, and the run goes on. Any other cap that
is hit ends the run with the template report, which names the cap. So do no model key, a model error, and a report
that fails the checker twice. The template lists the unusual signals and the caveats, all from code.

### Run an investigation

The model key comes from `ANTHROPIC_API_KEY` in the environment, and from nowhere else. Put it in `.env` beside the
GitHub token. The default model is `claude-opus-5-5`, with adaptive thinking at medium effort.

```sh
uv run --env-file .env review-health serve
curl -X POST "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health/investigations?from=2026-11-10&to=2026-11-24"
curl http://127.0.0.1:8000/v1/investigations/{id}    # the id from the reply: status, steps, and then the report
```

The POST replies 202 for a new run, or 200 with the stored investigation when the same one exists: the same
repository, period, sync, model and prompt version. A failed or interrupted run starts again. With no key, the run
saves the template report under the model `none`, and costs nothing.

One cache breakpoint sits on the system prompt. It caches the tools and the system prompt, the part that every run
shares. The conversation after it is not cached, because a run of two or three turns never reads it back.

### What a run costs

On 2026-12-08, three fresh runs on `astral-sh/uv`, 2026-11-10 to 2026-11-24, with prompt version 3:

| Run | Turns | Read calls + reports | Output tokens | Cache reads | Cache writes | Cost | Time | Checker |
|---|---|---|---|---|---|---|---|---|
| 1 | 2 | 5 + 1 report | 3,418 | 4,368 | 15,325 | $0.15 | 31 s | passed first time |
| 2 | 2 | 5 + 1 report | 3,236 | 8,736 | 11,143 | $0.12 | 27 s | passed first time |
| 3 | 2 | 5 + 1 report | 3,273 | 8,736 | 10,971 | $0.12 | 28 s | passed first time |

Almost no input misses the cache: 6 tokens a run. Output, thinking included, and cache writes each make about half of
the cost; cache reads cost under a cent. All three runs give the same answer. Bots reviewing instead is supported: bots wrote 84% of
the reviews, against a usual 4%. More arrivals are ruled out. Less review done stays possible, because review pairs
are borderline. A slower group stays possible, because no other group of those splits is usual.

## Layers

Imports point down only. `tests/test_layers.py` parses every import and enforces this order, lowest first:

1. `config`, `logs`: settings, and logging that hides secrets.
2. `store`: the SQLite store.
3. `github`: the GitHub client and the page parser.
4. `signals`: periods, the signal definitions, and the splits.
5. `finding`: facts, the usual-or-unusual decision, the breakdown by a split, and the finding service.
6. `sync`, `recount`, `agent`: the sync job, a second count through another API, and the agent that investigates a
   finding.
7. `api`: the HTTP routes and the one error shape.
8. `cli`: the one entry point, `review-health`. Only the CLI prints.

## Known limits

- A bot account that GitHub types as a user counts as a person unless the TOML file lists it.
- The test flag reads file paths, so a test that lives inside a source file is not seen. It reads at most 100 paths.
- A pull request that still waits can raise a median later, after the period is reported.
- A finding read while a sync runs can see one half-saved page. A pull request that turns into a draft drops out of the finding.
- The recount can miss a pull request that changes while it pages through the REST API.
- The data shows what goes together, not what causes what.
- The checker reads numbers and verdicts, not meaning. A placeholder can sit in the wrong sentence, such as a wait
  given as a sample size. A wording check is future work.
- Two runs at once each check the whole-store dollar cap against what was spent before they started.
