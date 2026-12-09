# code-review-slowdown-agent

A small Python service. It reads a public GitHub repository's pull requests, reviews and issues, stores them in
SQLite, and computes review health signals for a period. It compares each signal with earlier periods and marks it
usual or unusual.

## Quickstart

Needs [uv](https://docs.astral.sh/uv/). It installs Python 3.12 for you.

```sh
make setup   # install the dependencies
make test    # run the tests; they need no network
make lint    # ruff check, ruff format check, mypy
make serve   # serve the API on http://127.0.0.1:8000
curl http://127.0.0.1:8000/healthz
```

`review-health sync astral-sh/uv` copies a repository's pull requests, reviews and issues into the SQLite file
`data/review_health.db`. The file is a copy of GitHub data: to reset it, delete it, and the next sync rebuilds it.

The GitHub token comes from the `GITHUB_TOKEN` environment variable only. Rules that are not secret, such as extra
bot logins and the file path patterns, live in `config/review_health.toml`.

## Layers

Imports point down only. `tests/test_layers.py` parses every import and enforces this order, lowest first:

1. `config`, `logs`: settings, and logging that hides secrets.
2. `store`: the SQLite store.
3. `github`: the GitHub client and the page parser.
4. `signals`: the signal definitions.
5. `finding`: the usual-or-unusual decision.
6. `sync`, `recount`: the sync job, and a second count through another API.
7. `api`: the HTTP routes and the one error shape.
8. `cli`: the one entry point, `review-health`. Only the CLI prints.
