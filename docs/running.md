# Run it, and use your own repository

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

### Use your own repository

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
