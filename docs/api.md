# The two questions it answers

The service answers two questions over HTTP. Run `make demo`, and use a second terminal.

## What changed in this period?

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

## Why, how sure, and on what evidence?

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
