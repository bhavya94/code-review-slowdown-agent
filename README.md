# code-review-slowdown-agent

This service finds when code review slowed down on a public GitHub repository, and what likely caused it. It copies
the repository's pull requests, reviews and issues into SQLite. Then it compares a period with the 8 periods before it.
An agent names a likely cause, and code checks each number and verdict of its report before the service saves it.

![The page on astral-sh/uv, 2026-11-10 to 2026-11-24. The median wait for a first review is 20.75 hours, against a usual 1.76 hours.](docs/page.png)

## Run it in 60 seconds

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
is one stored investigation of the period 2026-11-10 to 2026-11-24. The link opens that period. The page has three
parts:

1. **The period.** The headline signal in words, and one signal as bars over the 8 baseline periods and this one.
   Here the median wait for a first review is 20.75 hours, against a usual 1.76 hours. Below come the 13 signals as
   tiles. Bots wrote 84% of the reviews, against a usual 5%. Each status is a word; colour only adds to it.
2. **The pull requests** of the selected bar: lines changed against hours to a first review, both on log scales. A
   pull request that still waits is a hollow dot on the top line. Each number links to the pull request on GitHub.
3. **The investigation.** The stored report. A real model wrote it, and code checked it before the service saved it.
   It names bots reviewing instead as the likely cause. Each number in its text is a button. It lights the number's
   fact in the evidence table, and that row names the step and the tool that returned the fact.

`tests/test_demo.py` loads the same two files and checks these facts through the API.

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

`make help` lists every target. The tests and the lint need no network, no token and no key:

```sh
make test && make lint
```

## The two questions it answers

The service answers two questions over HTTP. Run `make demo`, and use a second terminal.

### What changed in this period?

```sh
curl "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health?from=2026-11-10&to=2026-11-24"
```

The reply holds the 13 signals. Here is one of them, with its 8 baseline facts cut:

```json
{
  "repo": "astral-sh/uv",
  "period": "2026-11-10..2026-11-24",
  "headline": "median_first_review_wait_hours",
  "synced_through": "2026-12-09T15:35:17Z",
  "caveats": {"still_waiting_for_first_review": 13, "still_open": 15},
  "signals": [
    {
      "signal": "median_first_review_wait_hours",
      "fact": {"id": "median_first_review_wait_hours/all:all/2026-11-10..2026-11-24", "value": 20.7518, "unit": "hours", "n": 36},
      "baseline": ["8 facts like the one above, one for each earlier period"],
      "center": 1.7606, "score": 18.9913, "status": "unusual", "direction": "up",
      "shown": {"fact": "20.75 hours", "n": "36", "center": "1.76 hours", "score": "18.99"}
    }
  ]
}
```

Each signal has a fact with a stable ID, and the 8 baseline facts. The `center` is the median of the baseline. The
`score` says how far the period sits from it, and the `status` is `usual`, `borderline` or `unusual`. `shown` holds
the strings that the renderer writes, so the page formats no number. In this period two signals are unusual: this
wait, and the bot review share. `GET /v1/repos/{owner}/{repo}/pull-requests` lists the period's pull requests with
their waits. `/docs` describes every route.

### Why, how sure, and on what evidence?

```sh
curl -X POST "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health/investigations?from=2026-11-10&to=2026-11-24"
```

```json
{"id":"3fdc89102e9f4463913e356be73440f0","status":"running","link":"/v1/investigations/3fdc89102e9f4463913e356be73440f0"}
```

The POST replies 202 and starts a run. With a model key, the run is the agent of the next sections. The demo has no
key, so code writes a template report at once, at no cost. The same POST again replies 200 with the stored run. A GET
on the same path lists the period's runs, newest first:

```json
[
  {"id": "3fdc89102e9f4463913e356be73440f0", "status": "done", "model": "none", "cost_usd": 0.0, "report_kind": "template"},
  {"id": "e3c07d0acf0045d597b7cc4d9abaf05f", "status": "done", "model": "claude-opus-5-5", "prompt_version": "4",
   "cost_usd": 0.136115, "report_kind": "model", "link": "/v1/investigations/e3c07d0acf0045d597b7cc4d9abaf05f"}
]
```

The second run is the stored report that a model wrote. GET its link:

```sh
curl http://127.0.0.1:8000/v1/investigations/e3c07d0acf0045d597b7cc4d9abaf05f
```

The reply, with one of the 8 checks and one of the 20 evidence items:

```json
{
  "status": "done", "model": "claude-opus-5-5", "prompt_version": "4",
  "report": {
    "rendered": {
      "summary": "The median wait for a first review from a person was 20.75 hours, against a usual 1.76 hours. Over the same period, bots wrote 84% of all reviews, against a usual 5%. ...",
      "checks": [{"cause": "bots_reviewed_instead", "verdict": "supported",
                  "reason": "The bot share of reviews was 84%, unusual and up from a usual 5%. This rise goes together with the longer wait for a person's first review.",
                  "fact_ids": ["bot_review_share/all:all/2026-11-10..2026-11-24", "..."]}],
      "likely_cause": "bots_reviewed_instead"
    },
    "confidence": 0.4545,
    "confidence_status": "calibrated_on_planted_problems",
    "confidence_note": "45%: of 9 bench reports with similar evidence, 4 named the planted cause. The bench uses planted problems, which are simpler than real ones.",
    "evidence": [{"id": "median_first_review_wait_hours/all:all/2026-11-10..2026-11-24", "value": 20.7518, "unit": "hours", "n": 36,
                  "judgment": {"center": 1.7606, "score": 18.9913, "status": "unusual", "direction": "up"},
                  "step": 0, "tool": "first_message"}],
    "run": {"kind": "model", "model_turns": 2, "read_tool_calls": 5, "submissions": 1, "cost_usd": 0.136115, "wall_seconds": 27.293}
  },
  "steps": ["8 steps: 2 model turns, 5 tool calls and the report"]
}
```

- **Why:** the likely cause, and a check of each cause on the list with its verdict and its facts.
- **How sure:** the confidence, 45% here. The bench found this figure weak. On held-out runs it scored worse than a
  constant forecast, which gives one fixed share to every report. See How we measure it.
- **On what evidence:** each cited fact with its judgment, and the step and tool that returned it.

## What the headline number means, and why this one

The headline signal is the **median wait for a first review**. For each pull request that opened for review in the
period, it takes the hours from that moment to the first review by another person. At this stage the author waits on
someone else and can do nothing about it. So a slowdown there is the one a team feels first.

- **What it counts.** Pull requests by people, not drafts, timed from when they became ready for review. A review
  counts when another person submits it. A self-review or a bot's review does not count.
- **What it leaves out.** Pull requests that still wait. Such a pull request has no wait to count yet. So each finding
  also reports how many still wait, because they can only raise the median later.
- **Why a median.** A few pull requests that wait for weeks would swamp a mean. The median says what a typical author
  sees.
- **Why against the repository's own past.** Teams differ: a 4-hour wait is slow for one project and fast for
  another. A fixed limit would be wrong for most repositories. So the service compares a period with the 8 periods of
  the same length just before it. The score is the distance from their median, in units of their spread. A floor on
  the spread stops a very steady past from making a tiny change look huge. A score of 5.0 or more marks the signal
  unusual, and 3.5 to 5.0 marks it borderline.

### Counting rules

| Rule | How it works |
|---|---|
| Period | `[from, to)` in UTC dates, 7 to 31 days long. The baseline is the 8 periods of that length before it. |
| A person | Not a deleted account, not a Bot account, no login ending in `[bot]`, and not in the TOML bot list. |
| Eligible pull request | By a person, not a draft now, and opened for review. |
| Opened for review | The ready-for-review time if it opened as a draft; otherwise its creation time. |
| First review | The earliest review by another person at or after the open time, and not after a merge or close. |
| Which period | A duration belongs to the period its pull request opened in. A count belongs to its event's period. |
| Review pairs | Each reviewer counts once per pull request, on any pull request, whoever wrote it. |
| Later events | The finding ignores events after the last sync started. So a finding barely shifts while a sync runs. |
| Text | The store holds no title, description, comment or file path. File paths set two flags, and then go. |
| Status | `unusual` at a score of 5.0 or more, either way. `borderline` from 3.5, and `usual` below. A median or a share of fewer than 10 items is `too_few`. So is a baseline with fewer than 6 values. With issues turned off, the two issue signals are `not_available`. |

The 13 signals:

- pull requests opened, and pull requests merged;
- the median time to merge, the median wait for a first review, and the median time from first review to merge;
- reviews done, active reviewers, and the share of review pairs by the two busiest reviewers;
- the share of merges with no review before them, and the share of reviews by bots;
- the median change size;
- issues opened, and issues closed.

## How the agent works, and what code refuses

One model in a loop investigates one period. It reads the finding, calls read-only tools, and submits a typed report.
The model proposes; code decides what leaves the service.

```
POST investigation -> first message: the finding as facts with IDs
  -> model asks for a tool -> harness checks the call -> tool reads the store -> facts, saved as a step -> model
  -> submit_report -> checker -> passes: saved, numbers from code
                              -> fails once: one repair turn -> fails again: template report from code
```

### The tools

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

### The report and the cause list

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

### What code checks, on every report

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

### The confidence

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

### The caps and the template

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

### What the model cannot do

Each line names the test that proves it.

| The model cannot | Because | Test |
|---|---|---|
| Invent a number | No text field may hold a digit. Code writes each number from a fact. | `tests/test_checker.py`: `test_a_digit_outside_a_placeholder_is_caught`, `test_a_unit_right_after_a_placeholder_is_caught` |
| Cite a fact that no tool returned | The checker knows each fact ID of the run. | `tests/test_checker.py`: `test_an_unknown_fact_id_is_caught_in_a_placeholder_and_in_a_check` |
| Call a verdict that its facts do not support | The cause rules check each verdict against its facts. | `tests/test_checker.py`: `test_a_supported_verdict_needs_a_fact_that_shows_its_cause`, `test_a_ruled_out_verdict_needs_every_signal_of_its_cause`, `test_a_likely_cause_needs_a_supported_check` |
| Name a cause that is not on the list | The report type takes known causes and verdicts only. | `tests/test_report.py`: `test_a_report_takes_known_causes_and_verdicts_only` |
| See a login, or any text from GitHub | The queries ask for no text, and the store holds none. Reviewers appear as `reviewer_a`, `reviewer_b`, ranked by their usual review count. | `tests/test_github_client.py`: `test_queries_ask_for_no_text`; `tests/test_investigation_routes.py`: `test_no_login_reaches_the_model_or_any_reply` |
| Pass a cap | Code counts each call, turn, second and dollar. | `tests/test_investigator.py`: `test_each_cap_ends_the_run_with_a_template_that_names_it` |
| Set its own confidence | Code looks the figure up from the typed report. | `tests/test_confidence.py`: `test_the_evidence_key_comes_from_the_report_and_its_facts` |

What the model can still get wrong: it can name a wrong cause that the rules allow, as How we measure it shows. It can
also put a placeholder in the wrong sentence, such as a sample size given as a wait. The checker reads numbers and
verdicts, not meaning.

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

The detector's threshold and watch level came from a rule fixed before any score. The rule takes the lowest threshold
whose flag rate on the tuning repositories is 10% or less, else the lowest flag rate. No threshold reached 10%; 5.0 had the lowest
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

## Use your own repository

The demo reads a committed snapshot. To read any public repository, the service needs a GitHub token, and for the
agent a model key. Each comes from the environment, and from nowhere else.

1. Make a fine-grained GitHub token with read access to public repositories, and nothing more.
2. Put it in a `.env` file as `GITHUB_TOKEN`, which git ignores. For the agent, add `ANTHROPIC_API_KEY` beside it.
3. Copy the repository into the store, start the service, and open the page:

```sh
uv run --env-file .env review-health sync astral-sh/uv            # copy about 150 days of history
uv run --env-file .env review-health serve                         # the API and the page on http://127.0.0.1:8000
curl "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health?from=2026-11-10&to=2026-11-24"
curl -X POST "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health/investigations?from=2026-11-10&to=2026-11-24"
curl http://127.0.0.1:8000/v1/investigations/{id}    # the id from the reply: status, steps, and then the report
```

The page is at `/`, and a link such as `/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24` opens a period. The API can
start a sync too: `POST /v1/repos/{owner}/{repo}/sync`. The store is `data/review_health.db`, a copy of GitHub data.
To reset it, delete the file, and the next sync rebuilds it.

The investigation POST replies 202 for a new run. It replies 200 with the stored investigation when the same one
exists: the same repository, period, sync, model and prompt version. A failed or interrupted run starts again. With
no key, the run saves the template report under the model `none`, and costs nothing.

`config/review_health.toml` holds every setting that is not secret:

- the bot list, for bot accounts that GitHub types as users;
- the file path patterns that set the docs and test flags;
- the store's path, and how far back a first sync reaches;
- the detector's threshold, watch level and floors;
- the model, its effort and its caps, and the price of each model.

The default model is `claude-opus-5-5`, with adaptive thinking at medium effort. The bench measured two cheaper models
too, in How we measure it. Which model should be the default is still open.

One cache breakpoint sits on the system prompt. It caches the tools and the system prompt, the part that every run
shares. The conversation after it is not cached, because a run of two or three turns never reads it back.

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
