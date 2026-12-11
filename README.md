# code-review-slowdown-agent

In this repo, I built a small service that reads a public GitHub repository and tells you when code review slowed
down, and what likely caused it. The idea is simple: statistics find the period that stands out (no model is needed
for that), an agent explains it, and code checks every number in the explanation before you see it. Then an
evaluation harness measures how often all of this is right, and I report those numbers as they are, including the
weak ones.

![A 28-second tour of the page: the result on astral-sh/uv, the agent's trace, the evals and the diagram of how it works.](docs/tour.gif)

This is a 28-second tour of the page (a sharper copy is [docs/tour.mp4](docs/tour.mp4)). You can also try the page
without installing anything: [a read-only copy of it](https://claude.ai/artifact/ESLp9QR5Lft5wb9dYHZiWz) replays
stored results for six repositories (nothing runs live there).

`NOTES.md` has a short tour for a reviewer, what I would do next and the trade-offs.

## Run it in 60 seconds

Needs [uv](https://docs.astral.sh/uv/), and nothing else (uv fetches Python 3.12 if the machine has none).

```sh
git clone https://github.com/bhavya94/code-review-slowdown-agent.git && cd code-review-slowdown-agent
make demo        # then open the link that it prints (make demo PORT=8010 for another port)
```

`make demo` needs no token, no model key and no network after the install. It loads a committed snapshot of
`astral-sh/uv` (a year of pull requests, reviews and issues, with every login replaced by a made-up name) and one
stored report that a real model wrote, and then it serves the page. From a fresh clone it took 5.7 to 9.0 seconds on
an 8 GB MacBook Pro, depending on what uv had cached.

```sh
make test && make lint      # no network, no token, no key
make                        # lists every target
```

## What you get

The service answers two questions over HTTP. Run `make demo`, and use a second terminal.

### What changed in this period?

```sh
curl "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health?from=2026-11-10&to=2026-11-24"
```

It returns 13 signals for the period. Each one comes with its value, its usual value (from the 8 periods before), a
score and a status. In the demo period the median wait for a first review is 20.75 hours against a usual 1.76 hours,
and that is "unusual".

### Why, how sure, and on what evidence?

```sh
curl -X POST "http://127.0.0.1:8000/v1/repos/astral-sh/uv/review-health/investigations?from=2026-11-10&to=2026-11-24"
curl http://127.0.0.1:8000/v1/investigations/1ebc8a8b4d0246a79993b172dcec6ddd
```

The POST starts an investigation and returns its link. The second line reads the stored report that
`claude-opus-5-5` wrote for this period: a short summary, a likely cause ("bots reviewed instead"), a verdict for
each of the 8 causes it checked, a confidence figure and the evidence. Each number in the text points to a fact with
an ID, its value and the step of the run that returned it.

With no model key, a POST for a period that has no stored report returns a plain report that code wrote, and the
report says so. `/docs` describes every route.

### The page

The page at `/` does the same in a browser: one field for the repository, suggested periods, and a result with three
tabs (Insights, Agent trace and Evals). `/how` is a diagram of the whole system, and each part of it opens the detail
behind it.

![The result on astral-sh/uv, 2026-11-10 to 2026-11-24. The median wait for a first review is 20.75 hours, against a usual 1.76 hours. The likely cause: bots reviewed instead.](docs/page.png)

## How it works

```
GitHub ──sync──▶ SQLite ──▶ 13 signals ──▶ statistics ──▶ the finding ──▶ agent ──▶ code check ──▶ report
        └────── pre-processing ──────┘     (no model)    (facts with IDs)  (tools)   (last word)
```

The whole flow is basically three steps, and only one of them needs an LLM.

First comes the pre-processing. A sync copies the repository's pull requests, reviews and issues into one SQLite file
(no title, no comment and no file path is stored), and from that file I compute 13 signals for the period you pick
and for each of the 8 periods before it. Every later step reads this file, so no answer waits on GitHub.

Then statistics find the outlier. Finding an outlier outside of the usual distribution doesn't need a generative
model, so each signal is simply compared with its own past, and the distance is measured in units of how much that
past typically moves (a median and its MAD, with floors). The result is "the finding", where every number is a fact
with a stable ID.

The agent comes last, and this is where an LLM adds value. The model reads the finding, asks read-only tools for more
facts (a signal's history, a breakdown, the pull requests of the period) and then submits a typed report in which it
never writes a number, it writes a blank that names a fact. Code has the last word: a checker refuses a report with a
typed digit, with a fact that the run never saw, or with a verdict that its facts do not show. A report that fails
gets one repair turn, and after that code writes a plain report itself.

Around the agent there is a small harness. A run has caps on turns, tool calls, seconds and dollars. It also has an
identity (repository, period, data version, model and prompt version) which works as an idempotency key, hence the
same request again returns the stored report and costs nothing. Each run stores its steps, its transcript, its tokens
and its cost.

For more depth, open `/how` in the running service, or read [docs/agent.md](docs/agent.md).

## What the headline number means, and why this one

The headline signal is the median wait for a first review. For each pull request that opened for review in the
period, I take the hours from that moment to the first review by another person. At this stage the author waits on
someone else and can do nothing about it, so a slowdown there is the one a team feels first.

It counts pull requests by people (not drafts), timed from when they became ready for review, and a review counts
only when another person submits it (so a self-review or a bot's review does not count). Pull requests that still
wait have no wait to count yet, hence each finding also reports how many still wait, because they can only raise the
median later. I use a median because a few pull requests that wait for weeks would swamp a mean.

The comparison is against the repository's own past instead of a fixed limit. A 4-hour wait is slow for one project
and fast for another, so a fixed limit would be wrong for most repositories. The service compares a period with the 8
periods of the same length just before it, and a score of 5.0 or more marks the signal "unusual" (3.5 to 5.0 is
"borderline").

The other 12 signals cover volume, time to merge, who reviews, how reviews happen and change size. The counting
rules (what a person is, which period an event belongs to, when a number is "too few" to judge) are in
[docs/counting-rules.md](docs/counting-rules.md).

## How I measure it

Real history has no answer key. So the bench takes a quiet period of a real repository and "plants" one problem with
a known cause (a slowdown, a reviewer who stops, bots that take over), and then runs the same code on it, unchanged.
It uses six repositories: three for tuning, and three "held out" that no setting was tuned on. It scores three
layers apart, so a wrong answer has an address: the statistics, the cause rules or the agent.

Held-out results, from `make bench` (no token, no key):

| Model | Names the planted cause | Holds back on a quiet period | First report passes the check | Median cost | Median time |
|---|---|---|---|---|---|
| `claude-opus-5-5` | 11 of 21 | 8 of 16 | 29 of 37 | $0.124 | 25.9 s |
| `claude-sonnet-5-5` | 10 of 21 | 12 of 16 | 18 of 37 | $0.035 | 12.7 s |
| `claude-haiku-5-5` | 10 of 21 | 11 of 16 | 9 of 37 | $0.005 | 22.3 s |

The statistics flag 18 of 38 planted slowdowns of 3 times, and 1 of 48 quiet periods by mistake.

### A judge for the explanation

A cause label is not enough, because the wording is what a reader acts on. So a
second model (the "judge") grades each report on a rubric of five lines, each pass or fail: grounded, reasoned,
calibrated, actionable and clear. A judge is one more model that can be wrong, hence I test it first. Code breaks
good reports in known ways, and I count how many the judge fails on the line the break should fail:

| The break | Line | Caught | The same reports, before the break |
|---|---|---|---|
| A claim with no fact behind it | grounded | 12 of 12 | 5 of 12 failed already |
| A wrong cause swapped in | reasoned | 12 of 12 | 8 of 12 |
| Hedges turned into certainty | calibrated | 11 of 12 | 2 of 12 |
| Generic advice as the actions | actionable | 12 of 12 | 2 of 12 |
| The first two sentences moved to the end | clear | 11 of 12 | 1 of 12 |

The last column matters: where a line fails on the good report already, a catch proves little. The first version of
the judge's prompt failed 9 of 12 good reports on "grounded" before any break, so I graded 30 reports blind with the
same rubric and compared my labels with the judge's (`bench judge-scores` prints Cohen's kappa, the agreement beyond
chance, where 1 is full agreement):

| Line | I pass | Judge, version 1 | Judge, version 2 | Kappa, version 1 | Kappa, version 2 |
|---|---|---|---|---|---|
| grounded | 25 of 30 | 6 of 30 | 14 of 30 | 0.10 | 0.30 |
| reasoned | 29 of 30 | 13 of 30 | 19 of 30 | 0.05 | 0.11 |
| calibrated | 28 of 30 | 18 of 30 | 22 of 30 | 0.19 | 0.10 |
| actionable | 27 of 30 | 22 of 30 | 25 of 30 | 0.26 | 0.43 |
| clear | 27 of 30 | 25 of 30 | 27 of 30 | 0.43 | 0.63 |

Version 1 was much stricter than I am (of the 66 marks that it failed I failed only 12). I read each disagreement, and
most of them came from the judge doubting the service's own "usual" status, or failing a hedged link between two
cited facts. Version 2 of the prompt says how strict to be on those, while the rubric's words stay the same. Kappa on
"grounded" rose from 0.10 to 0.30 and the breaks in the first table are still caught, but that is still low, and
version 2 is tuned on my labels, so it is not a clean test (on the other four lines I gave fewer than 5 fails, so
kappa means little there). Hence I trust a pass from this judge (I passed 104 of the 107 marks that it passed) and a
fail needs a second look. I am one person and not always right (on the 10 reports that code broke, I failed the
broken line on 7 and the judge on all 10), so new reports and a second person come next.

### A bake-off for the detector

One could find the outlier with a simpler classic method too, so I scored five of
them (z-score, Tukey fence, fold change and two more) against the robust score that this tool uses. Nothing here
beats it. The threshold rule I had planned could not work at all: three real slowdowns of 7 to 12 times sit inside
the "untouched" tuning periods, and they push every threshold too high.

### A three-way test of the agent loop

45 of 67 stored runs of the largest model take exactly two model turns (one to ask for facts and one to answer), so I
wanted to know if the tool loop adds anything over one plain call. I ran the same 37 held-out cases three ways with
`claude-sonnet-5-5`: the agent with its tools, one call with every fact the tools could return, and one call with the
finding alone.

| Arm | Names the planted cause | Holds back on a quiet period | Median cost |
|---|---|---|---|
| The agent with tools | 10 of 21 | 12 of 16 | $0.035 |
| One call, every fact | 10 of 21 | 11 of 16 | $0.059 |
| One call, the finding alone | 8 of 21 | 15 of 16 | $0.013 |

No difference here is larger than chance at 37 cases, so this test alone does not change the product. One call with
every fact names the same 10 causes as the loop and costs more, because the loop reads only the facts it asks for. One
call with the finding alone is the cheapest, but it can never name a cause that needs a breakdown (0 of 6 such cases,
against 2 for the loop).

### What is weak, said plainly

- The detector misses 20 of 38 planted slowdowns of 3 times.
- The agent names the planted cause in about half of the cases, and the cheapest model does about as well as the
  dearest one.
- The confidence figure did no better than one fixed number (a Brier score of 0.265 against 0.253).
- The judge is stricter than a person (kappa 0.30 on "grounded", and that after tuning on the same labels), so its
  fails need a second look.
- The held-out set has been used more than once now, so a clean score needs new repositories.

Every table, the plants, the split and what is not measured are in [docs/evals.md](docs/evals.md).

```sh
make bench                                # every bench score as one table, about two minutes
make gate                                 # fails if any score fell below its baseline
uv run review-health bench judge-scores   # the judge's scores, from stored grades
uv run review-health bench bakeoff        # the detector bake-off
uv run review-health bench three-way      # the three-way test of the agent loop
```

## Do the numbers add up?

The sync reads GitHub's GraphQL API. `review-health recount` counts six signals again through GitHub's REST API, by
the same rules, and prints both counts side by side. On 2026-12-10, on a store that a sync had just written, all six
matched (378 REST calls, 51 s). It needs a token, so the demo cannot run it:

```sh
uv run --env-file .env review-health recount astral-sh/uv 2026-11-10 2026-11-24
```

## Security

| Risk | What the code does |
|---|---|
| A token in a log, an error or the repository | The token comes from the environment only and settings hold it as a hidden value. The logger hides it, and git ignores `.env`. |
| Prompt injection through repository text | The store holds no title, description, comment or path. The model sees facts with IDs and made-up names only. |
| A login in a reply or a file | Reviewers appear as `reviewer_a`, `reviewer_b`. Snapshots and stored runs hold made-up names. |
| A request to another host | A repository name is checked before any call. The GitHub client posts to one fixed host and follows no redirect. |
| Model prose on the page | The page loads nothing from another origin, allows no inline script, and never parses API text as HTML. |
| An error that leaks a value | Every error has one shape. An unexpected error hides its text. |
| Spend | Caps for each run and for the whole store. The meter refuses a model call that would start at a cap. |

The test behind each row is in [docs/security.md](docs/security.md).

## Performance

| What | How it does |
|---|---|
| A finding | It reads only the store. On the demo store it takes 0.10 s (the median of 5 calls). |
| A second request for the same period | It makes no upstream call and no model call, the same POST returns the stored report. |
| A sync | One GraphQL call reads 50 pull requests, with up to 100 reviews each. On 2026-12-10 a first sync of `astral-sh/uv` saved 2,935 pull requests and 4,867 reviews in 70 calls and 327 s. A later sync reads only what changed. |
| An investigation | `claude-opus-5-5` takes 2 model turns, 5 tool reads, 25.9 s and $0.124 (medians on the held-out set). |
| The store | One SQLite file in WAL mode. A year of `astral-sh/uv` is 3.5 MB. |

The timings in detail are in [docs/performance.md](docs/performance.md).

## Use your own repository

1. Make a fine-grained GitHub token with read access to public repositories, and nothing more.
2. Put it in a `.env` file as `GITHUB_TOKEN` (git ignores the file). For the agent, add `ANTHROPIC_API_KEY`.
3. Copy the repository into the store, and start the service:

```sh
uv run --env-file .env review-health sync astral-sh/uv            # copies about 150 days of history
uv run --env-file .env review-health serve                         # the API and the page on http://127.0.0.1:8000
```

With no token, the six bundled repositories still work.

## Known limits

- The data shows what goes together, not what causes what.
- The checker reads numbers and verdicts, not meaning. The judge is my first step towards checking the wording.
- A bot account that GitHub types as a user counts as a person, unless the TOML file lists it.
- A pull request that still waits can raise a median later, after the period is reported.
- A sync has no resume, and a rate limit ends it instead of waiting. So a long first sync must finish in one go.
- Two runs at once each check the whole-store dollar cap against what was spent before they started.

The full list is in [docs/limits.md](docs/limits.md).

## More

| Read | For |
|---|---|
| [docs/running.md](docs/running.md) | the demo in detail, and your own repository |
| [docs/api.md](docs/api.md) | the two questions, with full replies |
| [docs/agent.md](docs/agent.md) | the tools, the report, the checker, the caps |
| [docs/evals.md](docs/evals.md) | the bench, every table, and what is not measured |
| [docs/counting-rules.md](docs/counting-rules.md) | the counting rules and the 13 signals |
| [docs/correctness.md](docs/correctness.md) | four checks that the numbers add up |
| [docs/security.md](docs/security.md), [docs/performance.md](docs/performance.md) | each risk with its test, and the timings |
| [docs/layers.md](docs/layers.md), [docs/limits.md](docs/limits.md) | the code's layers, and every known limit |
