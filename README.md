# code-review-slowdown-agent

A small Python service that watches how fast a public GitHub repository reviews its pull requests. It copies the
repository's pull requests, reviews and issues into SQLite. For a period you choose, it computes 13 signals and
compares each one with the 8 periods before it. Each signal comes back usual, borderline or unusual, and every number
carries a stable fact ID that a report can cite.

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
  look huge. A score of 3.5 or more marks the signal unusual, and 2.0 to 3.5 marks it borderline. A fixed limit would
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
| Status | `unusual` at a score of 3.5 or more, either way; `borderline` from 2.0; `usual` below. A median or share of fewer than 10 items is `too_few`, and so is a baseline with fewer than 6 values. Issue signals with issues off are `not_available`. |

The 13 signals: pull requests opened and merged; median time to merge; median wait for a first review; median time
from first review to merge; reviews done; active reviewers; the top-two review share; the unreviewed-merge share;
the bot review share; median change size; issues opened and closed. A repository with issues turned off gets
`not_available` for the two issue signals.

## Layers

Imports point down only. `tests/test_layers.py` parses every import and enforces this order, lowest first:

1. `config`, `logs`: settings, and logging that hides secrets.
2. `store`: the SQLite store.
3. `github`: the GitHub client and the page parser.
4. `signals`: periods and the signal definitions.
5. `finding`: facts, the usual-or-unusual decision, and the finding service.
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
