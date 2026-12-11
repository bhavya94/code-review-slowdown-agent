# Layers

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
