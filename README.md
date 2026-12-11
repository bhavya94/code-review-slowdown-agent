# code-review-slowdown-agent

This service finds when code review slowed down on a public GitHub repository, and what likely caused it. It copies
the repository's pull requests, reviews and issues into SQLite. Then it compares a period with the 8 periods before it.
An agent names a likely cause, and code checks each number and verdict of its report before the service saves it.

![The result on astral-sh/uv, 2026-11-10 to 2026-11-24. The median wait for a first review is 20.75 hours, against a usual 1.76 hours. The likely cause: bots reviewed instead.](docs/page.png)

`NOTES.md` gives a reviewer a short tour of the design, what should come next, and the trade-offs.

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
astral-sh/uv 2026-11-10..2026-11-24: loaded investigation 1ebc8a8b4d0246a79993b172dcec6ddd by claude-opus-5-5, prompt version 4, 8 steps, $0.136
Open http://127.0.0.1:8000/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24
```

The first file is a snapshot of `astral-sh/uv`: a year of pull requests, reviews and issues, with no login. The second
is one stored investigation of the period 2026-11-10 to 2026-11-24. The link opens that period.

The page at `/` starts with a field for a repository. Its chips name the six bundled repositories and the periods to
look at. **Analyze** opens the result, and the address keeps the repository, the period and the tab. A bundled
repository that the store lacks loads from its snapshot first, in about a second. The result has three tabs:

1. **Insights.** The stage plays in a fixed order. First come the status lines, then the headline and the 13 signals,
   then the agent's steps. The cause and what to do come last, once code has checked the report. Here the median wait
   for a first review is 20.75 hours, against a usual 1.76 hours. Bots wrote 84% of the reviews. The stored report
   names bots reviewing instead as the likely cause. Each number in its text is a button that opens the fact behind it.
2. **Agent trace.** Each turn of the stored run: the tools the model asked for, and what each sent back. It
   shows the report with a blank for each number, and the checker's result.
3. **Evals.** The bench figures from `GET /v1/evals`, and what is weak.

`/how` shows how it works: a diagram of the system. A click on a part shows its gist and a longer text.

`tests/test_demo.py` loads the same two files and checks these facts through the API.

The demo server has no model key. So the page replays the newest stored report that a model wrote, and it says so.
For a period with no such report, the server saves a template report. The page says that code wrote it.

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
key, so code writes a template report at once, at no cost. The same POST again replies 200 with the stored run while
it runs, or once it is done with a report that a model wrote. A run that failed, was interrupted or ended in the
template starts again under the same ID, and the store's dollar cap still counts what it cost. A GET on the same path
lists the period's runs, newest first:

```json
[
  {"id": "3fdc89102e9f4463913e356be73440f0", "status": "done", "model": "none", "cost_usd": 0.0, "report_kind": "template"},
  {"id": "1ebc8a8b4d0246a79993b172dcec6ddd", "status": "done", "model": "claude-opus-5-5", "prompt_version": "4",
   "cost_usd": 0.136027, "report_kind": "model", "link": "/v1/investigations/1ebc8a8b4d0246a79993b172dcec6ddd"}
]
```

The second run is the stored report that a model wrote. GET its link:

```sh
curl http://127.0.0.1:8000/v1/investigations/1ebc8a8b4d0246a79993b172dcec6ddd
```

The reply, with one of the 8 checks and one of the 18 evidence items:

```json
{
  "status": "done", "model": "claude-opus-5-5", "prompt_version": "4",
  "report": {
    "rendered": {
      "summary": "The median wait for a first review by a person was 20.75 hours, against a usual 1.76 hours. In the same period, bots wrote 84% of all reviews, against a usual 5%. ...",
      "checks": [{"cause": "bots_reviewed_instead", "verdict": "supported",
                  "reason": "Bots wrote 84% of reviews, far above the usual 5%. That goes with the longer wait for a person's first review.",
                  "fact_ids": ["bot_review_share/all:all/2026-11-10..2026-11-24", "..."]}],
      "likely_cause": "bots_reviewed_instead"
    },
    "confidence": 0.4545,
    "confidence_status": "calibrated_on_planted_problems",
    "confidence_note": "45%: of 9 bench reports with similar evidence, 4 named the planted cause. The bench uses planted problems, which are simpler than real ones.",
    "evidence": [{"id": "median_first_review_wait_hours/all:all/2026-11-10..2026-11-24", "value": 20.7518, "unit": "hours", "n": 36,
                  "judgment": {"center": 1.7606, "score": 18.9913, "status": "unusual", "direction": "up"},
                  "step": 0, "tool": "first_message"}],
    "run": {"kind": "model", "model_turns": 2, "read_tool_calls": 5, "submissions": 1, "cost_usd": 0.136027, "wall_seconds": 29.129}
  },
  "steps": ["8 steps: 2 model turns, 5 tool calls and the report"],
  "transcript": ["one entry per step: what the model wrote, or what came back to it"]
}
```

- **Why:** the likely cause, and a check of each cause on the list with its verdict and its facts.
- **How sure:** the confidence, 45% here. The bench found this figure weak. On held-out runs it scored worse than a
  constant forecast, which gives one fixed share to every report. See How we measure it.
- **On what evidence:** each cited fact with its judgment, and the step and tool that returned it.
- **What the model saw:** the transcript, in step order. A model turn gives the text the model wrote and the tool
  calls it asked for, but not its thinking. A tool call gives the content that went back to the model, as it saw it. A
  report gives the checker's errors, and the repair message when one went back. The investigation file carries the
  transcript from format 2 on, and a file of format 1 still loads, with none.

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
| Period | `[from, to)` in UTC dates, 7 to 31 days long. The baseline is the 8 periods of that length before it. So a first sync of the default 150 days covers a period of up to 16 days that ends at the sync. For a longer or older one, the refusal says how many days of history to sync. |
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
| See a login, or any text from GitHub | The queries ask for no title, description or comment, and the store holds no text. Reviewers appear as `reviewer_a`, `reviewer_b`, ranked by their usual review count. | `tests/test_github_client.py`: `test_queries_ask_for_no_text`; `tests/test_investigation_routes.py`: `test_no_login_reaches_the_model_or_any_reply` |
| Pass a cap | Code counts each call, turn, second and dollar. | `tests/test_investigator.py`: `test_each_cap_ends_the_run_with_a_template_that_names_it` |
| Set its own confidence | Code looks the figure up from the typed report. | `tests/test_confidence.py`: `test_the_evidence_key_comes_from_the_report_and_its_facts` |

What the model can still get wrong: it can name a wrong cause that the rules allow, as How we measure it shows. It can
also put a placeholder in the wrong sentence, such as a sample size given as a wait. The checker reads numbers and
verdicts, not meaning.

## How we measure it

The service says that a period is slow, and names a likely cause. To trust either, we need periods where the right
answer is known. Real history has no known causes, so the bench makes some. It takes a quiet period of a real
repository, and plants one problem of known size and cause in its records. Then it runs the unchanged service, and
scores what comes back.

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

`bench/snapshots/` holds one file per repository: about a year of pull requests, reviews and issues, as gzip of JSON
lines. Each login is a pseudonym such as `user-0001`, and no file holds a title, a comment or a path. So the bench runs
with no token and no key. `review-health snapshot export` writes a snapshot from a synced store, and `snapshot load`
puts one back.

The bench periods are 14 days long and do not overlap. Each has its 8 baseline periods inside the snapshot. The last
one ends 16 days before the sync, so a tripled wait still ends before it. A plant changes the raw records of one period
the way a cause would. Then the same code computes the 13 signals again. A plant goes into a quiet period, where no
signal is unusual, so what the bench sees is what it planted. A repository with fewer than 5 quiet periods uses the
periods where the plant's own signals are usual.

| Plant | What it changes in the period | Planted cause |
|---|---|---|
| `slowdown` | Each first-review wait times 1.5, 2 or 3; later reviews and the merge move by the same shift | none on the list |
| `reviewer_out` | Every review by the reviewer with the most review pairs over the baseline goes | `one_reviewer_stepped_back` |
| `reviews_dropped` | A seeded 60% of the reviews by people goes | `less_review_done` |
| `bots_took_over` | A seeded 70% of the reviews by people becomes a bot's | `bots_reviewed_instead` |
| `group_slowed` | The waits of one size band or one kind, times 3 | `one_group_got_slower` |
| `sample_shrunk` | Only 6 of the pull requests that the wait counts stay | `sample_too_small`, or none |
| `none` | Nothing | none |

Three causes have no plant, so the bench does not measure them: `more_prs_arrived`, `mix_shifted` and
`team_did_less_overall`. Each needs a model of how a team reacts to the change, and we do not have one.

### The split

Three repositories tune: `astral-sh/uv`, `pydantic/pydantic` and `pytest-dev/pytest`. Three are held out:
`scikit-learn/scikit-learn`, `astral-sh/ruff` and `django/django`. One commit froze every tuned value before any
held-out score. From then on, `bench/bench.toml` says `frozen = true`. Before it, the held-out set refuses to load.
After it, the tuning command refuses to run. The tuning command has no held-out option at all.

### The scores

| Layer | Score | What it means |
|---|---|---|
| 1 | Recall at 1.5×, 2× and 3× | Of the planted slowdowns of that size, the share where the wait is `unusual` and up. |
| 1 | Flag rate | Of the untouched periods, quiet or not, the share where the detector flags the wait. Real history holds real events, so this is an upper bound on the false-alarm rate, not the rate itself. Beside it, the share with any signal unusual. |
| 2 | Supportable | Of a plant's flagged cases, the share where the rules let the planted cause be `supported`, given every fact that the tools can return. No model can do better under the checker. |
| 2 | Another too | The share where the rules let both the planted cause and another cause be supported. |
| 2 | No cause | For `slowdown`, `none` and `sample_shrunk`: the share where the rules support no cause, apart from `sample_too_small` on a shrunk sample. The ceiling of restraint. |
| 3 | Cause match | Of the flagged planted-cause cases that ran, the share where `likely_cause` is the planted cause. |
| 3 | Restraint | Of the `slowdown`, `none` and `sample_shrunk` runs, the share that names `none`, or `sample_too_small` for a shrunk sample. |
| 3 | End to end | The share of all planted-cause cases that the detector flags, times the cause match. A detector miss counts. |
| 3 | First-try pass | The share of runs whose first report passed the checker. |
| 3 | Same answer in three runs | Of 10 held-out cases run three times, the share where all three name the same cause. |

Each share has its count, and a 90% interval from a bootstrap over cases with a fixed seed. Cases of one repository
are not independent, so the intervals are too narrow.

### The results

Every number below is from `make bench`, or from `uv run review-health bench score --set tune` and `--set held-out`.
All three ran on 2026-12-10.

The detector's threshold and watch level came from a rule fixed before any score. The rule takes the lowest threshold
whose flag rate on the tuning repositories is 10% or less, else the lowest flag rate. No threshold reached 10%. 5.0
had the lowest rate, 5 of 48 periods. So the threshold is 5.0, and the watch level 3.5.

Layer 1, the detector:

| Score | Tuning | Held out |
|---|---|---|
| Flag rate, untouched periods | 0.10 (5/48) [0.04, 0.17] | 0.02 (1/48) [0.00, 0.06] |
| Any signal unusual, untouched periods | 0.48 (23/48) [0.35, 0.60] | 0.21 (10/48) [0.10, 0.31] |
| Recall at 1.5× | 0.08 (2/25) [0.00, 0.16] | 0.08 (3/38) [0.03, 0.16] |
| Recall at 2× | 0.12 (3/25) [0.04, 0.24] | 0.16 (6/38) [0.08, 0.26] |
| Recall at 3× | 0.16 (4/25) [0.04, 0.28] | 0.47 (18/38) [0.34, 0.61] |

The first targets were 5% false alarms or fewer, and 90% recall or more at 3×. On the held-out repositories, the
flag rate is 2%, and recall at 3× is 47%. A tripled wait often still looks usual. Many repositories' baselines swing
widely, and a quiet period that starts fast stays within that swing.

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

At threshold 5.0, the rules rarely let `one_reviewer_stepped_back` or `less_review_done` be supported. One reviewer's
count swings from period to period, so a top reviewer who stops often stays inside that swing. And
`one_group_got_slower` passes too easily: one group of a split that stays within its own wide past is enough. On the
held-out `slowdown` plants, the rules let it be supported in 20 of 27 judged cases.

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

The agent's most common wrong answer is `one_group_got_slower`, the cause that the rules let through too easily. On the
held-out set, the two cheaper models name the planted cause 10 times in 21, against 11 for `claude-opus-5-5`. Their
median cost is about 29% and 4% of its median. But `claude-haiku-5-5` passes the checker at its first try in only 9
of 37 runs. The default model is still `claude-opus-5-5`, and the choice is open. The paid runs cost $13.97 in all:
161 runs, each stored in `bench/runs.jsonl` with its cost.

The confidence table is weak. Its three bins hold 12, 9 and 9 of the 30 tuning runs. On the held-out runs:

| Evidence key | Stated confidence | Observed share right |
|---|---|---|
| The report names no cause | 0.57 | 0.36 (4/11) [0.09, 0.64] |
| A cause whose strongest fact scores below 10 | 0.64 | 0.54 (7/13) [0.31, 0.77] |
| A cause whose strongest fact scores 10 or more | 0.45 | 0.62 (8/13) [0.38, 0.85] |

Its Brier score is 0.265 [0.239, 0.288]. A constant forecast at the tuning share right scores 0.253 [0.235, 0.271],
and lower is better. So, held out, the table did worse than one fixed share for every report. With about 40 runs a set,
every interval is wide.

### The detector bake-off

**The question.** At the same false-flag rate, does a simpler method find more planted slowdowns than the robust
score? `uv run review-health bench bakeoff` measures it with no model, on layer 1's cases and untouched periods.

Each method reads the same input: the period's wait, and the waits of its 8 baseline periods. The robust score is the
product's method. The other five are classic methods, and the table names them. "Beyond the range" is the distance past
the baseline's highest wait, in units of its range. One rule sets every threshold, on the tuning repositories only. It
takes the threshold that flags the most planted slowdowns, among those that flag 5% of untouched periods or fewer. The
first row keeps the product's own threshold, 5.0. Each share has a 90% Wilson interval. Output of 2026-12-11:

| Method | Threshold | Tuning recall | Tuning false flags | Held out 1.5× | Held out 2× | Held out 3× | Held-out false flags |
|---|---|---|---|---|---|---|---|
| Robust score, the product's 5.0 | 5.00 | 9 of 75 [0.07, 0.20] | 5 of 48 [0.05, 0.20] | 3 of 38 [0.03, 0.18] | 6 of 38 [0.08, 0.28] | 18 of 38 [0.35, 0.60] | 1 of 48 [0.00, 0.09] |
| Robust score | 12.74 | 2 of 75 [0.01, 0.08] | 1 of 48 [0.00, 0.09] | 0 of 38 [0.00, 0.07] | 0 of 38 [0.00, 0.07] | 2 of 38 [0.02, 0.15] | 0 of 48 [0.00, 0.05] |
| Robust score, no floors | 12.74 | 2 of 75 [0.01, 0.08] | 1 of 48 [0.00, 0.09] | 0 of 38 [0.00, 0.07] | 0 of 38 [0.00, 0.07] | 2 of 38 [0.02, 0.15] | 0 of 48 [0.00, 0.05] |
| Z-score | 10.07 | 0 of 75 [0.00, 0.03] | 1 of 48 [0.00, 0.09] | 1 of 38 [0.01, 0.11] | 1 of 38 [0.01, 0.11] | 3 of 38 [0.03, 0.18] | 0 of 48 [0.00, 0.05] |
| Tukey fence | 7.45 | 1 of 75 [0.00, 0.06] | 2 of 48 [0.01, 0.12] | 1 of 38 [0.01, 0.11] | 1 of 38 [0.01, 0.11] | 4 of 38 [0.05, 0.21] | 0 of 48 [0.00, 0.05] |
| Fold change | 7.93 | 4 of 75 [0.02, 0.11] | 2 of 48 [0.01, 0.12] | 0 of 38 [0.00, 0.07] | 1 of 38 [0.01, 0.11] | 1 of 38 [0.01, 0.11] | 0 of 48 [0.00, 0.05] |
| Beyond the range | 2.89 | 0 of 75 [0.00, 0.03] | 1 of 48 [0.00, 0.09] | 1 of 38 [0.01, 0.11] | 1 of 38 [0.01, 0.11] | 3 of 38 [0.03, 0.18] | 0 of 48 [0.00, 0.05] |

A second view is optimistic, so it stays apart. It tunes each threshold on the held-out set itself, to 1 false flag:

| Method | Threshold | Held out 1.5× | Held out 2× | Held out 3× | Held-out false flags |
|---|---|---|---|---|---|
| Robust score | 5.25 | 3 of 38 [0.03, 0.18] | 6 of 38 [0.08, 0.28] | 18 of 38 [0.35, 0.60] | 0 of 48 [0.00, 0.05] |
| Robust score, no floors | 5.25 | 3 of 38 [0.03, 0.18] | 6 of 38 [0.08, 0.28] | 18 of 38 [0.35, 0.60] | 0 of 48 [0.00, 0.05] |
| Z-score | 3.44 | 6 of 38 [0.08, 0.28] | 12 of 38 [0.21, 0.45] | 21 of 38 [0.42, 0.68] | 1 of 48 [0.00, 0.09] |
| Tukey fence | 2.48 | 4 of 38 [0.05, 0.21] | 13 of 38 [0.23, 0.48] | 22 of 38 [0.45, 0.70] | 1 of 48 [0.00, 0.09] |
| Fold change | 2.72 | 3 of 38 [0.03, 0.18] | 8 of 38 [0.12, 0.34] | 18 of 38 [0.35, 0.60] | 1 of 48 [0.00, 0.09] |
| Beyond the range | 0.74 | 4 of 38 [0.05, 0.21] | 10 of 38 [0.16, 0.39] | 20 of 38 [0.40, 0.65] | 1 of 48 [0.00, 0.09] |

**What it means.** On the tuning repositories, no useful threshold meets the 5% limit. Three of their untouched periods
hold real waits 7 to 12 times the usual level. The limit lets at most 2 of 48 be flagged, so each threshold sits high
and misses almost every planted slowdown. Tuned on the held-out set, the z-score and the Tukey fence flag more slowdowns
than the robust score. At 2×, they flag 12 and 13 of 38, against 6. But each such difference is inside the 90%
intervals, so this bake-off alone is too weak to change the product. The held-out set was already used once, for the
first results, so this is its second use.

### The three-way test: does the tool loop earn its cost?

**The question.** The agent reads the finding, asks read-only tools for more facts, and then submits its report. 45 of
67 stored first runs of the largest model take two model turns: one to ask for facts, one to answer. So does the loop
add anything over one plain model call?

Three arms run on the same held-out cases. They share the model, the report schema, the checker and the judge. The
system prompt is the product's, except for its lines about tools.

- `loop`: the agent as it is. Its runs are the stored runs of layer 3.
- `all_facts`: one call. The first message holds the finding, and every fact that the read tools could return for the
  period: about 22,000 to 24,000 tokens. The only tool is `submit_report`.
- `finding_only`: one call. The first message holds the finding alone, as the product's does. The only tool is
  `submit_report`.

A one-call arm gets one repair turn when the checker fails, as the loop does. `uv run review-health bench three-way`
prints the table from the stored runs and grades, with no model call. Each share has a 90% Wilson interval. Output of
2026-12-11, on the 37 held-out cases of each model:

| Model, arm | Cause match | Restraint | First report passed | Ended as a template | Median cost | Median seconds | Median input tokens |
|---|---|---|---|---|---|---|---|
| `claude-sonnet-5-5`, `loop` | 10 of 21 [0.31, 0.65] | 12 of 16 [0.55, 0.88] | 18 of 37 [0.36, 0.62] | 0 of 37 | $0.035 | 12.7 | 17,490 |
| `claude-sonnet-5-5`, `all_facts` | 10 of 21 [0.31, 0.65] | 11 of 16 [0.48, 0.84] | 25 of 37 [0.54, 0.79] | 0 of 37 | $0.059 | 9.4 | 24,168 |
| `claude-sonnet-5-5`, `finding_only` | 8 of 21 [0.23, 0.56] | 15 of 16 [0.76, 0.99] | 32 of 37 [0.75, 0.93] | 0 of 37 | $0.013 | 6.9 | 3,833 |
| `claude-haiku-5-5`, `loop` | 10 of 21 [0.31, 0.65] | 11 of 16 [0.48, 0.84] | 9 of 37 [0.15, 0.37] | 6 of 37 | $0.005 | 22.3 | 38,296 |
| `claude-haiku-5-5`, `all_facts` | 8 of 21 [0.23, 0.56] | 7 of 16 [0.26, 0.64] | 13 of 37 [0.24, 0.49] | 3 of 37 | $0.007 | 21.1 | 49,600 |
| `claude-haiku-5-5`, `finding_only` | 8 of 21 [0.23, 0.56] | 15 of 16 [0.76, 0.99] | 16 of 37 [0.31, 0.57] | 5 of 37 | $0.003 | 16.5 | 10,306 |

The judge's pass count on each rubric line. The judge grades no template, so a Haiku row counts fewer reports:

| Model, arm | Grounded | Reasoned | Calibrated | Actionable | Clear |
|---|---|---|---|---|---|
| `claude-sonnet-5-5`, `loop` | 8 of 37 | 29 of 37 | 28 of 37 | 30 of 37 | 37 of 37 |
| `claude-sonnet-5-5`, `all_facts` | 10 of 37 | 26 of 37 | 29 of 37 | 30 of 37 | 35 of 37 |
| `claude-sonnet-5-5`, `finding_only` | 14 of 37 | 29 of 37 | 35 of 37 | 29 of 37 | 34 of 37 |
| `claude-haiku-5-5`, `loop` | 4 of 31 | 17 of 31 | 20 of 31 | 23 of 31 | 27 of 31 |
| `claude-haiku-5-5`, `all_facts` | 4 of 34 | 20 of 34 | 29 of 34 | 21 of 34 | 29 of 34 |
| `claude-haiku-5-5`, `finding_only` | 4 of 32 | 24 of 32 | 28 of 32 | 27 of 32 | 27 of 32 |

**The paired view.** The arms share their cases, so the test compares each one-call arm with the loop case by case. An
exact McNemar test reads the cases that only one arm got right. No difference from the loop is larger than chance, at p
below 0.05. With `claude-sonnet-5-5`, `all_facts` got the same 10 planted causes right as the loop. The closest call is
`calibrated`, where `finding_only` passes 9 reports that the loop fails, and fails 2 (p 0.065).

**What it means.** With `claude-sonnet-5-5`, one call with every fact named the same causes as the loop, and cost more:
the loop reads only the facts it asks for. One call with the finding alone cost about a third as much, and held back
more often. But it never sees a breakdown, so it named a slower group in 0 of 6 cases, against 2 of 6 for the loop.
With 37 cases, only a large difference can show, so this evidence is too weak to change the product.

### What is not measured

- `more_prs_arrived`, `mix_shifted` and `team_did_less_overall` have no plant.
- Whether a sentence claims more than its facts support. Code checks numbers and verdicts, not meaning.
- Real periods. Planted problems are simpler than real ones, and a real period has no known cause.

### Run it

```sh
make bench    # every score of both sets as one table: no token, no key, no network; 114 s and 137 s on 2026-12-10
make gate     # each score against bench/baseline.json; exits 1 when one is worse by more than 0.02
uv run review-health bench score --set held-out   # one set in full, with the cause table and the confidence check
uv run review-health bench evals                  # write config/evals.json, the held-out figures of GET /v1/evals
uv run review-health bench bakeoff                # the detector bake-off; writes bench/bakeoff.json, about 20 s
uv run review-health bench three-way              # the three-way test, from the stored runs and grades
```

`GET /v1/evals` replies the figures that the page's Evals tab shows, each as text such as `18 of 38`. They come from
`config/evals.json`, which `bench evals` writes with the bench's own code. The service computes nothing for it. A test
checks the file against the stored runs and against `bench/baseline.json`. The reply's `bakeoff` part comes from
`bench/bakeoff.json` in the same way.

To build the bench again, run these in order:

1. `review-health snapshot export`
2. `bench fitness`
3. `bench tune`, which refuses after the freeze
4. `bench cases`
5. `bench confidence`
6. `bench gate --update`
7. `bench evals`

The paid command of layer 3 is
`uv run --env-file .env review-health bench run --budget <dollars> [--model <id>] [--set tune|held-out]`. It prints
its plan and its cost first, and skips each stored run. It starts a run only while the run cannot pass the budget. The
three-way test's paid runs work the same way:
`uv run --env-file .env review-health bench three-way-run --budget <dollars> [--model <id>] [--arm <arm>] [--limit <n>]`.
It then grades each new report with the judge, from the same budget.

## Do the numbers add up?

Four checks compare the service's numbers with a second count.

1. **A recount through a second API.** The sync reads GitHub's GraphQL API. `recount` counts six signals again from
   GitHub's REST API, by the same rules, and prints both counts side by side. It ignores events after the last sync.
   It names each item that differs, and marks the ones that changed after the sync. It exits 0 on a full match.
   It needs a token, so the demo cannot run it:

   ```sh
   uv run --env-file .env review-health recount astral-sh/uv 2026-11-10 2026-11-24
   ```

   On 2026-12-10, on a store that `sync` had just written, all six signals matched. The recount took 51 s:

   ```
   astral-sh/uv 2026-11-10..2026-11-24: the service against a REST recount, ignoring events after 2026-12-10 23:46:13+00:00
   signal                             service   recount  result
   prs_opened                              81        81  match
   prs_merged                              58        58  match
   median_first_review_wait_hours       20.75     20.75  match
   reviews_done                            57        57  match
   issues_opened                           30        30  match
   issues_closed                           21        21  match
   378 REST calls
   ```

   The six signals are pull requests opened and merged, the median wait for a first review, reviews done, and issues
   opened and closed. `tests/test_recount.py` runs the same counts on recorded REST pages, with no network:

   ```
   $ uv run pytest tests/test_recount.py -v
   tests/test_recount.py::test_the_recount_counts_the_rest_pages_by_the_same_rules PASSED [ 33%]
   tests/test_recount.py::test_a_next_link_to_another_host_is_refused PASSED [ 66%]
   tests/test_recount.py::test_compare_names_the_items_that_differ_and_marks_later_changes PASSED [100%]
   ```

2. **The snapshot against its store.** A loaded snapshot gives the same finding as the store that it came from:
   `tests/test_snapshot.py`, `test_a_loaded_snapshot_gives_the_same_finding`.
3. **The page against the API.** Each fact in a reply carries `shown`, the strings that the renderer writes. This
   holds for each signal and baseline fact, each pull request row, and each evidence item. The finding's caveats and
   store counts come as text too. So do a run's time, cost, turns and tokens, and each step's facts. The page writes those
   strings. It formats only calendar days, and the counts of the lists that it shows. `tests/test_finding_routes.py`,
   `test_each_fact_of_the_finding_comes_with_the_renderers_strings`, `tests/test_investigation_routes.py`,
   `test_each_evidence_item_shows_the_text_that_the_renderer_wrote`, and `tests/test_demo.py`,
   `test_the_page_gets_every_figure_of_the_finding_and_the_run_as_text`, check it.
4. **The bench against its baseline.** `make gate` measures every bench score again, and compares each with
   `bench/baseline.json`:

   ```
   $ make gate
   uv run review-health bench gate
   56 scores against the baseline, with a margin of 0.02: none fell.
   ```

## Security

| Risk | What the code does | Test |
|---|---|---|
| A token in a log or an error | The token comes from the environment only, and settings hold it as a hidden secret. The logger hides it and the `Authorization` header. An error from GitHub never echoes it. | `tests/test_config.py`: `test_token_comes_from_the_environment_and_stays_hidden`; `tests/test_logs.py`: `test_log_hides_the_token_and_the_authorization_header`; `tests/test_github_client.py`: `test_failure_is_a_github_error_that_never_echoes_the_token` |
| A token in the repository | Git ignores `.env`. A scan of every commit on every branch finds no real token. Its only match is a fake key that a test held until 2026-12-11. No tracked file matches now. | The scan below; `tests/test_config.py`: `test_no_tracked_file_holds_a_string_that_the_readme_secret_scan_matches` |
| Prompt injection through repository text | The queries ask for no title, description or comment. They read file paths, but the parser only sets two flags from them and drops them. So the store holds no text and no path. The model sees facts with IDs and pseudonyms only. Its tool inputs are typed, and a bad one comes back as an error. | `tests/test_github_client.py`: `test_queries_ask_for_no_text`; `tests/test_github_parse.py`: `test_the_store_holds_no_title_body_or_path`; `tests/test_tools.py`: `test_an_unknown_tool_and_bad_inputs_come_back_as_errors` |
| A login in a reply, a report or a file | Reviewers appear as `reviewer_a`, `reviewer_b`. Snapshots and stored bench runs hold pseudonyms. | `tests/test_investigation_routes.py`: `test_no_login_reaches_the_model_or_any_reply`; `tests/test_snapshot.py`: `test_a_snapshot_holds_no_login`; `tests/test_runner.py`: `test_a_stored_run_holds_labels_and_never_a_login` |
| A request to another host | The service checks a repository name before any call. The GitHub client posts to one fixed host and follows no redirect. The recount refuses a next link to another host. | `tests/test_sync_routes.py`: `test_a_bad_name_gets_422_and_no_call`; `tests/test_github_client.py`: `test_pages_follow_the_cursor_on_one_fixed_host`, `test_redirect_is_not_followed`; `tests/test_recount.py`: `test_a_next_link_to_another_host_is_refused` |
| A page on another site starts work | The service listens on 127.0.0.1, so any page that the user opens can send it a POST. A POST whose `Origin` header is not the service's own gets 403 `foreign_origin`, so no such page can start a sync or a paid run. The service's own page works, and so does a request with no `Origin`, such as curl. | `tests/test_sync_routes.py`: `test_a_post_from_a_page_on_another_site_gets_403_and_starts_no_sync`; `tests/test_investigation_routes.py`: `test_a_post_from_a_page_on_another_site_gets_403_and_starts_no_run` |
| Model prose on the page | The two pages load nothing from another origin, and the service serves their fonts. Their `Content-Security-Policy` header allows no inline script or style. The script builds each node and sets its text, and never parses API text as HTML. | `tests/test_page.py`: `test_the_page_comes_with_its_policy_and_the_docs_stay_as_they_were`, `test_the_page_loads_nothing_from_another_origin_and_runs_no_inline_code`, `test_no_script_parses_text_as_markup` |
| An error reply that leaks a value | Every error has one shape. An unexpected error hides its text, and a bad input names its field without echoing it. | `tests/test_api.py`: `test_unexpected_error_hides_its_text`, `test_invalid_input_names_the_field_without_echoing_it` |
| Spend | Caps per run and for the whole store, in the TOML file. The meter refuses a model call that would start at a cap. The bench runner stops before a run that could pass its budget. `make demo` unsets both keys for its server. | `tests/test_model_meter.py`: `test_the_meter_refuses_a_call_that_would_start_at_a_cap`; `tests/test_investigator.py`: `test_each_cap_ends_the_run_with_a_template_that_names_it`; `tests/test_runner.py`: `test_the_runner_stops_before_a_run_that_could_pass_the_budget` |

The pages are plain HTML, CSS and a few JavaScript modules in `src/review_health/api/page/`. They have no build
step. The three typefaces are in `static/fonts/`, each with its SIL Open Font License.

The secret scan reads every change of every commit, with the token shapes of GitHub, Anthropic, AWS, Google and
Slack, and private keys. It counts the lines that match:

```sh
P='gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}|sk-ant-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
git log --all -p --text | grep -cE "$P"    # 2 on 2026-12-11: a fake key in a test, as added and as removed
```

## Performance

**What is stored, and why.** SQLite, in one file, in WAL mode. The store holds one row per pull request, review and
issue, with no text. It also holds the sync state of each repository, and each investigation with its steps. A finding
reads only the store, so no finding waits on GitHub. After `make demo`, `data/demo.db` holds a year of `astral-sh/uv` in 3,538,944 bytes.

**A finding.** On the demo store, the finding of one 14-day period takes 0.10 s, and the pull request list takes
0.04 s. Each is the median of 5 calls, timed with `curl -w "%{time_total}"`. The service computes a finding
again on each request, from the store.

**A second request for the same period.** It makes no upstream call: only the sync route holds a GitHub client. It
makes no model call either: the same investigation POST replies 200 with the stored run. On the demo, that reply took
0.12 s. `tests/test_investigation_routes.py`, `test_the_same_post_twice_returns_the_stored_run_without_a_second_model_call`,
proves it.

**A sync.** One GraphQL call reads 50 pull requests, with up to 100 reviews each. A pull request with more reviews gets
one more call for each further 100. One call reads 100 issues. A first sync reaches back 150 days, and a later one
reads only what changed since the last sync, less five minutes. `sync` prints its count of calls, its rate points and
its seconds. On 2026-12-10, a first sync of `astral-sh/uv` saved 2,935 pull requests, 4,867 reviews and 805 issues. It
made 70 GitHub calls for 129 rate points, and took 327 s. The median time from one call to the next was 5.1 s.

**An investigation.** At prompt version 4, the median run of `claude-opus-5-5` on the held-out set takes 2 model turns,
5 read calls and 25.9 s. It costs $0.124, and $0.241 at the 90th percentile. The demo's stored run cost $0.136 in
29.1 s. The bench table above gives the same figures for the two cheaper models. They come from
`uv run review-health bench score --set held-out`.

## Use your own repository

The demo reads a committed snapshot. To read any public repository, the service needs a GitHub token, and for the
agent a model key. Each comes from the environment, and from nowhere else.

1. Make a fine-grained GitHub token with read access to public repositories, and nothing more.
2. Put it in a `.env` file as `GITHUB_TOKEN`, which git ignores. For the agent, add `ANTHROPIC_API_KEY` beside it.
3. Copy the repository into the store, start the service, and open the page. `make serve` reads `.env` when it
   exists. On the page, **Analyze** syncs a repository that the store lacks.

```sh
uv run --env-file .env review-health sync astral-sh/uv            # copy about 150 days of history
make serve                                                         # the API and the page on http://127.0.0.1:8000
curl "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health?from=2026-11-10&to=2026-11-24"
curl -X POST "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health/investigations?from=2026-11-10&to=2026-11-24"
curl http://127.0.0.1:8000/v1/investigations/{id}    # the id from the reply: status, steps, and then the report
```

The page is at `/`, and a link such as `/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24` opens a period. The API can
start a sync too: `POST /v1/repos/{owner}/{repo}/sync`. The store is `data/review_health.db`, a copy of GitHub data.
To reset it, delete the file, and the next sync rebuilds it.

With no token, the six bundled repositories still work: a sync of one loads its snapshot from `bench/snapshots/` and
ends `done`. It also loads the repository's stored real run from `demo/`: one run of `claude-opus-5-5` on its first
suggested period, with its transcript. A second sync leaves it as it is. Any other repository needs the token. `GET /v1/setup` says whether a
token and a key are set, as `true` or `false` only. It lists the bundled repositories, and the ones that the store holds.

`GET /v1/repos/{owner}/{repo}/suggestions` offers periods, so nobody types a date. It looks at every 14-day period
that the store covers with its baseline, one day apart. Newest first, it suggests up to two whose wait for a first
review is unusual, no two overlapping, each with the reason in words. Then it offers the last 2 weeks and the last 30
days to the sync, each when the store covers its baseline.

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
- A finding read while a sync runs can see one half-saved page. A pull request that turns into a draft drops out of
  the finding.
- The recount can miss a pull request that changes while it pages through the REST API.
- A sync has no resume. A first sync that fails starts again from the newest page. A rate limit ends a sync with the
  time to try again: the sync does not wait and go on. So a long first sync of a busy repository must finish in one go.
- The data shows what goes together, not what causes what.
- The checker reads numbers and verdicts, not meaning. A placeholder can sit in the wrong sentence, such as a wait
  given as a sample size. A wording check is future work.
- Two runs at once each check the whole-store dollar cap against what was spent before they started.
- The confidence figure is weak. On the held-out runs, it scored worse than a constant forecast.
- The bench has one version, and its held-out set is scored already. A later change scored on the same set gets no
  clean held-out score.
