# code-review-slowdown-agent

A small Python service that watches how fast a public GitHub repository reviews its pull requests. It copies the
repository's pull requests, reviews and issues into SQLite. For a period you choose, it computes 13 signals and
compares each one with the 8 periods before it. Each signal comes back usual, borderline or unusual, and every number
carries a stable fact ID that a report can cite. An agent can then investigate an unusual period: a model calls
read-only tools, and code checks every word and number of its report before the service saves it.

## Run it

Needs [uv](https://docs.astral.sh/uv/), and nothing else. uv reads `.python-version` and fetches CPython 3.12 when the
machine has none: 3.12.15, with uv 0.12.23. The demo needs no token, no model key, and no network after the install.

```sh
git clone <the repository> && cd code-review-slowdown-agent
make demo        # then open the link that it prints
```

`make demo` installs with `uv sync`. Then it loads two committed files into `data/demo.db`, and serves the page:

```
astral-sh/uv: loaded 5187 pull requests, 8533 reviews and 2346 issues; 197056 bytes
covered from 2025-12-09 15:35:17+00:00 to 2026-12-09 15:35:17+00:00; issues on GitHub: True
astral-sh/uv 2026-11-10..2026-11-24: loaded investigation e3c07d0acf0045d597b7cc4d9abaf05f by claude-opus-5-5, prompt version 4, 8 steps, $0.136
Open http://127.0.0.1:8000/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24
```

The first file is a snapshot of `astral-sh/uv`: a year of pull requests, reviews and issues, with no login. The second
is one stored investigation of the period 2026-11-10 to 2026-11-24. The link opens that period. There, the median wait
for a first review is 20.75 hours, against a usual 1.76 hours. Bots wrote 84% of the reviews, against a usual 5%.
Below the pull requests is the stored report. A real model wrote it, and code checked it before the service saved it. It
names bots reviewing instead as the likely cause. `tests/test_demo.py` loads the same two files and checks these facts
through the API.

The demo server has no model key, so the button saves a template report beside the stored one. The first line of
each report says who wrote it: a model, or code from a template. The page opens the newest report that a model wrote,
and a template only when the period has no model report.

How long it takes: in a fresh clone, from the start of `make demo` to the first 200 from `/healthz`. Measured on
2026-12-09 on a MacBook Pro with an M1 chip and 8 GB of memory:

| uv cache | Python 3.12 | Seconds |
|---|---|---|
| warm | installed | 5.7 |
| empty, through `UV_CACHE_DIR` | installed | 6.8 |
| empty, through `UV_CACHE_DIR` | none, through `UV_PYTHON_INSTALL_DIR`: uv fetched it | 9.0 |

With an empty cache, uv downloads every package, and in the last case Python too. A slower network adds time there.

The tests need no network and no token.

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

## The page

`GET /` serves one page. Choose a repository that the store holds and a period of 7 to 31 days. A link such as
`/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24` opens that period. The page has three parts:

1. **The period.** The headline signal in words, and one signal as bars over the 8 baseline periods and this one.
   Then the 13 signals as tiles. Each status is a word; colour only adds to it.
2. **The pull requests** of the selected bar: lines changed against hours to a first review, both on log scales. A
   pull request that still waits is a hollow dot on the top line. Each number links to the pull request on GitHub.
3. **The investigation.** The stored report of the period, or a new run with its steps as they come. Each number in
   the report's text is a button that lights its fact in the evidence table. That row names the step and the tool
   that returned the fact.

To see the page with real data and no token or model key, run `make demo`, as Run it says.

The page is plain HTML, one CSS file and a few JavaScript modules in `src/review_health/api/page/`, with no build step.
It loads nothing from another origin, and its own `Content-Security-Policy` header allows no inline script. A model
writes the report's prose. So the script builds each node and sets its text, and never parses API text as HTML. Tests
check both. Every number comes from the API. Each fact in a reply carries `shown`: the strings that the renderer writes
for it. This holds for each signal and baseline fact of the finding, each pull request row, and each evidence item of a
report. So the page formats no fact, and it agrees with the rendered text. It writes only axis ticks and whole counts
itself. A route lists a period's stored investigations, newest first and without their reports:
`GET /v1/repos/{owner}/{repo}/review-health/investigations?from=&to=`.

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

### What a run costs, at prompt version 3

On 2026-12-08, three fresh runs on `astral-sh/uv`, 2026-11-10 to 2026-11-24, with prompt version 3 and the cache
breakpoint of that time, on the whole conversation. The bench's own runs, at version 4, are in How we measure it.

| Run | Turns | Read calls + reports | Output tokens | Cache reads | Cache writes | Cost | Time | Checker |
|---|---|---|---|---|---|---|---|---|
| 1 | 2 | 5 + 1 report | 3,418 | 4,368 | 15,325 | $0.15 | 31 s | passed first time |
| 2 | 2 | 5 + 1 report | 3,236 | 8,736 | 11,143 | $0.12 | 27 s | passed first time |
| 3 | 2 | 5 + 1 report | 3,273 | 8,736 | 10,971 | $0.12 | 28 s | passed first time |

Almost no input misses the cache: 6 tokens a run. Output, thinking included, and cache writes each make about half of
the cost; cache reads cost under a cent. All three runs give the same answer. Bots reviewing instead is supported: bots wrote 84% of
the reviews, against a usual 4%. More arrivals are ruled out. Less review done stays possible, because review pairs
are borderline. A slower group stays possible, because no other group of those splits is usual.

## How we measure it

The service says a period is slow and names a likely cause. To trust either, we need periods where the right answer is
known. Real history has no known causes, so the bench makes some. It takes a quiet period of a real repository, plants
one problem of known size and cause in its records, runs the unchanged service, and scores what comes back.

```
snapshot of real history (6 repositories, no logins, no text)
  -> a quiet period -> one planted problem (size, cause, seed) -> the unchanged service
       -> layer 1, the detector: is the slow wait flagged?           free
       -> layer 2, the cause rules: can code support the cause?      free
       -> layer 3, the agent: which cause does the model name?       paid once, then stored
  -> scores, against what was planted
```

Each layer answers its own question, so a wrong answer has an address. A slowdown that the detector misses is the
detector's. A cause that code cannot support from any fact the tools return is the rules'; no model can fix it. What is
left is the agent's.

### The data and the plants

`bench/snapshots/` holds one file per repository, about a year of pull requests, reviews and issues as gzip of JSON
lines. Each login is a pseudonym such as `user-0001`, and no file holds a title, a comment or a path. So the bench runs
with no token and no key. `review-health snapshot export` writes a snapshot from a synced store, and `snapshot load`
puts one back. The bench periods are 14 days long and do not overlap. Each has its 8 baseline periods inside the
snapshot. The last one ends 16 days before the sync, so a tripled wait still ends before it.

A plant changes the raw records of one period the way a cause would, and the same code computes the 13 signals again.
A plant goes into a quiet period, where no signal is unusual, so what the bench sees is what it planted.

| Plant | What it changes in the period | Planted cause |
|---|---|---|
| `slowdown` | Each first-review wait times 1.5, 2 or 3; later reviews and the merge move by the same shift | none on the list |
| `reviewer_out` | Every review by the reviewer with the most review pairs over the baseline goes | `one_reviewer_stepped_back` |
| `reviews_dropped` | A seeded 60% of the reviews by people goes | `less_review_done` |
| `bots_took_over` | A seeded 70% of the reviews by people becomes a bot's | `bots_reviewed_instead` |
| `group_slowed` | The waits of one size band or one kind, times 3 | `one_group_got_slower` |
| `sample_shrunk` | Only 6 of the pull requests that the wait counts stay | `sample_too_small`, or none |
| `none` | Nothing | none |

Three causes are not planted, so they are not measured: `more_prs_arrived`, `mix_shifted` and
`team_did_less_overall`. Each needs a model of how a team reacts to the change, and we do not have one.

### The split

Three repositories tune: `astral-sh/uv`, `pydantic/pydantic` and `pytest-dev/pytest`. Three are held out:
`scikit-learn/scikit-learn`, `astral-sh/ruff` and `django/django`. Every tuned value was frozen in one commit before
any held-out score. `bench/bench.toml` says `frozen = true` from then on: before it, the held-out set refuses to load,
and after it the tuning command refuses to run. The tuning command has no held-out option at all.

### The scores

| Layer | Score | What it means |
|---|---|---|
| 1 | Recall at 1.5×, 2× and 3× | Of the planted slowdowns of that size, the share where the wait is `unusual` and up. |
| 1 | Flag rate | Of the untouched periods, quiet or not, the share where the wait is flagged. Real history holds real events, so this is an upper bound on the false-alarm rate, not the rate itself. Beside it, the share with any signal unusual. |
| 2 | Supportable | Of a plant's flagged cases, the share where the rules let the planted cause be `supported`, given every fact the tools can return. No model can do better under the checker. |
| 2 | Another too | The share where the planted cause and another cause may both be supported. |
| 2 | No cause | For `slowdown`, `none` and `sample_shrunk`: the share where no cause may be supported, apart from `sample_too_small` on a shrunk sample. The ceiling of restraint. |
| 3 | Cause match | Of the flagged planted-cause cases that ran, the share where `likely_cause` is the planted cause. |
| 3 | Restraint | Of the `slowdown`, `none` and `sample_shrunk` runs, the share that names `none`, or `sample_too_small` for a shrunk sample. |
| 3 | End to end | The share of all planted-cause cases that the detector flags, times the cause match. A detector miss counts. |
| 3 | First-try pass | The share of runs whose first report passed the checker. |
| 3 | Same answer in three runs | Of 10 held-out cases run three times, the share where all three name the same cause. |

Each share has its count and a 90% interval from a bootstrap over cases, with a fixed seed. Cases of one repository
are not independent, so the intervals are too narrow.

### The results

The detector's threshold and watch level came from a rule fixed before any score: the lowest threshold whose flag rate
on the tuning repositories is 10% or less, else the lowest flag rate. No threshold reached 10%; 5.0 had the lowest
rate, 5 of 48 periods. So the threshold is 5.0 and the watch level 3.5.

Layer 1, the detector:

| Score | Tuning | Held out |
|---|---|---|
| Flag rate, untouched periods | 0.10 (5/48) [0.04, 0.17] | 0.02 (1/48) [0.00, 0.06] |
| Any signal unusual, untouched periods | 0.48 (23/48) [0.35, 0.60] | 0.21 (10/48) [0.10, 0.31] |
| Recall at 1.5× | 0.08 (2/25) [0.00, 0.16] | 0.08 (3/38) [0.03, 0.16] |
| Recall at 2× | 0.12 (3/25) [0.04, 0.24] | 0.16 (6/38) [0.08, 0.26] |
| Recall at 3× | 0.16 (4/25) [0.04, 0.28] | 0.47 (18/38) [0.34, 0.61] |

The first targets were 5% false alarms or fewer, and 90% recall or more at 3×. On the held-out repositories the flag
rate is 2%, and recall at 3× is 47%. A tripled wait often still looks usual: many repositories' baselines swing widely,
and a quiet period that starts fast stays within that swing.

Layer 2, the cause rules, on each plant's judged cases:

| Plant | Planted cause supportable: tuning, held out | Another cause too | No cause supportable |
|---|---|---|---|
| `reviewer_out` | 0/4, 0/3 | 0/4, 0/3 | |
| `reviews_dropped` | 0/5, 4/19 | 0/5, 2/19 | |
| `bots_took_over` | 5/5, 27/27 | 2/5, 18/27 | |
| `group_slowed` | 1/2, 5/9 | 0/2, 0/9 | |
| `sample_shrunk` | 25/25, 38/38 | 4/25, 14/38 | 21/25, 24/38 |
| `slowdown` | | | 5/9, 7/27 |
| `none` | | | 17/25, 27/38 |

At threshold 5.0 the rules rarely let `one_reviewer_stepped_back` or `less_review_done` be supported. A top reviewer
who stops entirely scores only -2 to -5, because one reviewer's count swings from period to period. And
`one_group_got_slower` passes too easily: one group of a split that stays within its own wide past is enough.

Layer 3, the agent, at prompt version 4:

| Score | `claude-opus-5-5`, tuning | `claude-opus-5-5`, held out | `claude-sonnet-5-5`, held out | `claude-haiku-5-5`, held out |
|---|---|---|---|---|
| Runs | 30 | 37 | 37 | 37 |
| Cause match | 0.31 (5/16) [0.12, 0.50] | 0.52 (11/21) [0.33, 0.71] | 0.48 (10/21) [0.29, 0.67] | 0.48 (10/21) [0.29, 0.67] |
| Restraint | 0.86 (12/14) [0.71, 1.00] | 0.50 (8/16) [0.31, 0.69] | 0.75 (12/16) [0.56, 0.94] | 0.69 (11/16) [0.50, 0.88] |
| End to end | 0.05 [0.02, 0.09] | 0.16 [0.10, 0.23] | 0.15 [0.09, 0.21] | 0.15 [0.09, 0.21] |
| First-try pass | 0.80 (24/30) | 0.78 (29/37) | 0.49 (18/37) | 0.24 (9/37) |
| Ended as a template | none | none | none | 6, the checker failed twice |
| Same answer in three runs | | 1.00 (10/10) | | |
| Median turns and read calls | 2 and 5 | 2 and 5 | 2 and 2 | 3 and 5 |
| Median seconds, 90th percentile | 25.5, 39.9 | 25.9, 40.8 | 12.7, 16.7 | 22.3, 27.8 |
| Median dollars, 90th percentile | $0.113, $0.207 | $0.124, $0.241 | $0.035, $0.069 | $0.005, $0.008 |

The agent's most common wrong answer is `one_group_got_slower`, the cause that the rules let through too easily. On
the held-out set the cheaper models name the planted cause about as often as `claude-opus-5-5`, at a fraction of the
cost; `claude-haiku-5-5` fails the checker far more often. The paid runs of the milestone cost $13.97: 161 runs in
`bench/runs.jsonl`.

The confidence table, fitted on the 30 tuning runs, is a weak guide. On the held-out runs:

| Evidence key | Stated confidence | Observed share right |
|---|---|---|
| The report names no cause | 0.57 | 0.36 (4/11) [0.09, 0.64] |
| A cause whose strongest fact scores below 10 | 0.64 | 0.54 (7/13) [0.31, 0.77] |
| A cause whose strongest fact scores 10 or more | 0.45 | 0.62 (8/13) [0.38, 0.85] |

Its Brier score is 0.265 [0.239, 0.288], against 0.253 [0.235, 0.271] for a constant forecast at the tuning share
right. With about 40 runs a set, every interval is wide.

### What is not measured

- `more_prs_arrived`, `mix_shifted` and `team_did_less_overall` have no plant.
- Whether a sentence claims more than its facts support. Code checks numbers and verdicts, not meaning.
- Real periods. Planted problems are simpler than real ones, and a real period has no known cause.

### Run it

```sh
make bench    # every score of both sets as one table: no token, no key, no network, under two minutes
make gate     # each score against bench/baseline.json; exits 1 when one is worse by more than 0.02
uv run review-health bench score --set held-out   # one set in full, with the cause table and the confidence check
```

To build the bench again: `review-health snapshot export`, `bench fitness`, `bench tune` (it refuses after the
freeze), `bench cases`, `bench confidence`, and `bench gate --update`. The only paid command is
`uv run --env-file .env review-health bench run --budget <dollars> [--model <id>] [--set tune|held-out]`. It prints
its plan and its cost first, skips each stored run, and starts a run only while the budget cannot be passed.

## Layers

Imports point down only. `tests/test_layers.py` parses every import and enforces this order, lowest first:

1. `config`, `logs`: settings, and logging that hides secrets.
2. `store`: the SQLite store.
3. `github`: the GitHub client and the page parser.
4. `signals`: periods, the signal definitions, and the splits.
5. `finding`: facts, the usual-or-unusual decision, the breakdown by a split, and the finding service.
6. `sync`, `recount`, `agent`: the sync job, a second count through another API, and the agent that investigates a
   finding.
7. `bench`: snapshots, plants, cases, and the three layers of scores.
8. `api`: the HTTP routes, the one error shape, and the page with its static files.
9. `cli`: the one entry point, `review-health`. Only the CLI prints.

## Known limits

- A bot account that GitHub types as a user counts as a person unless the TOML file lists it.
- A sync sets the person-or-bot flag of each record when it saves it. A later sync reads only what changed since the
  last one. So after a change to the TOML bot list, older records keep the old flag until a full sync: delete the
  store, and sync again.
- The test flag reads file paths, so a test that lives inside a source file is not seen. It reads at most 100 paths.
- A pull request that still waits can raise a median later, after the period is reported.
- A finding read while a sync runs can see one half-saved page. A pull request that turns into a draft drops out of the finding.
- The recount can miss a pull request that changes while it pages through the REST API.
- The data shows what goes together, not what causes what.
- The checker reads numbers and verdicts, not meaning. A placeholder can sit in the wrong sentence, such as a wait
  given as a sample size. A wording check is future work.
- Two runs at once each check the whole-store dollar cap against what was spent before they started.
