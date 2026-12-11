# Notes for a reviewer

These notes sit beside the README, and give a short way in. They cover how to run the service, a tour of its design,
what should come next, the trade-offs, and how AI helped to build it.

## 1. How to run

```sh
git clone <the repository> && cd code-review-slowdown-agent
make demo                          # the page on a real snapshot and a stored report: no token, no key
make test && make lint && make bench
```

**You need** [uv](https://docs.astral.sh/uv/), and nothing else. uv fetches Python 3.12 when the machine has none.

**Settings.** The service reads two settings from the environment. Both are optional.

| Setting | What needs it | With no value |
|---|---|---|
| `GITHUB_TOKEN` | A sync of a repository that is not bundled. Use a fine-grained token with read access to public repositories, and nothing more. | The six bundled repositories still load. |
| `ANTHROPIC_API_KEY` | A new report from the model. | The stored reports still show. A new report is a template, and it says so. |

Put them in a `.env` file, which git ignores. Then start the service with `uv run --env-file .env review-health serve`.

The README says what each command shows. `docs/running.md` says how to point the service at your own repository.

## 2. A tour of the architecture

A sync fills the store, and nothing else calls GitHub. `sync` reads a repository through GitHub's GraphQL API. It
parses each page into records with no text, and saves them in SQLite. A request for a finding then reads only the
store. The `signals` layer computes the 13 signals for the period and for each of the 8 periods before it. The
`finding` layer judges each signal against its baseline, and gives each number a fact with a stable ID. The API
returns those facts, each with the strings that the renderer writes for it. A POST for an investigation starts the
agent. Its first message is the finding as facts. Its tools read the same store through the same finding code, and
each tool call is a saved step. The model submits a typed report. Code checks it, writes its numbers in, looks up its
confidence, and saves it. Imports point down only, and `tests/test_layers.py` enforces it.

Three ideas shape the design. First, **facts with IDs**. Every number is a fact such as
`median_first_review_wait_hours/all:all/2026-11-10..2026-11-24`, with its value, unit, count and judgment. The model
cites IDs and writes placeholders, never digits, and the page shows only the renderer's strings. Second, **a typed
report that code checks**. The causes and verdicts are a fixed list. Code rules decide which verdict a fact can carry.
A report that fails gets one repair turn, and then a template from code. The model proposes, and code decides what
leaves the service. Third, **a bench with planted causes**. The bench plants one known problem in a quiet period of
real history. It scores the detector, the cause rules and the agent apart, so each wrong answer has an address.

## 3. What comes next

Ranked by what the bench says each would fix. Each count below comes from `make bench`, or from
`uv run review-health bench score --set tune` and `--set held-out`, all run on 2026-12-10.

1. **Tighten the rule for `one_group_got_slower`.** Of the 31 wrong answers of `claude-opus-5-5` in 67 first runs, 16
   name it. On held-out `slowdown` plants, the rules let it be supported in 20 of 27 judged cases.
2. **Let the cause rules see a reviewer's drop.** The planted cause is supportable in 0 of 7 `reviewer_out` cases, and
   in 4 of 24 `reviews_dropped` cases. 8 of the 12 wrong answers that name no cause come from these two plants.
3. **Put recall into the threshold rule.** The rule looked at the flag rate only. It chose 5.0 over 3.5 for one period
   of 48: 5 flagged against 6. In the tuning sweep, recall at 3× fell from 11 of 42 to 7 of 43. The sweep is the
   `sweep` function of `src/review_health/bench/detection.py`, which `bench tune` ran before the freeze.
4. **Plant a slowdown against the baseline.** The plant multiplies the period's own wait, but the detector compares
   the period with its history. A fair score also plants a wait of k times the usual level.
5. **Make `reviews_dropped` drop what the signal counts.** It removes reviews, but `reviews_done` counts pairs of a
   reviewer and a pull request.
6. **Give the confidence table more runs for each bin, or fewer bins.** Its three bins hold 12, 9 and 9 tuning runs.
   Held out, its Brier score is 0.265, against 0.253 for a constant forecast.
7. **Score a second bench version on new repositories.** After any change above, the held-out set is used once
   already. A clean score needs repositories that no decision has seen.
8. **Give `sync` a resume, and a wait at a rate limit.** A first sync that fails starts again from the newest page.
   A rate limit ends the sync. So a long first sync of a busy repository must finish in one go.
9. **Plant the three causes that have none:** `more_prs_arrived`, `mix_shifted` and `team_did_less_overall`. Today
   the bench does not measure them.
10. **Add a narrow judge of meaning.** Nothing checks whether a sentence claims more than its facts support. The
    checker reads numbers and verdicts only.

## 4. Trade-offs

> Draft for the owner to rewrite.

**An agent with tools, against one model call with every fact in the prompt.**
- Chosen: one model in a loop, with three read-only tools and a cap of 8 tool calls.
- Simpler: one call, with the finding and the likely breakdowns in the prompt.
- The simpler one wins when a few breakdowns decide most answers. The median held-out run of `claude-opus-5-5` reads 5
  tool results in 2 model turns, for $0.124 (`bench score --set held-out`). So one call with those breakdowns may do
  as well, at less cost.

**SQLite, against a server database.**
- Chosen: SQLite, in one file, in WAL mode.
- The other option: a server database, such as Postgres.
- SQLite, the simpler one, wins while one service process writes. A year of `astral-sh/uv` fits in 3,538,944 bytes,
  and a finding reads in 0.10 s (`make demo`, then `curl -w`). A server database wins when several processes write.
  Today two runs at once each check the store's dollar cap against what was spent before they started.

**GraphQL for the sync, against REST.**
- Chosen: GraphQL. One call reads 50 pull requests with their reviews, draft events and file paths.
- Simpler: REST, which the recount uses. It needs one more call for each pull request's reviews.
- REST wins for a small repository, and for a second count that must share no code with the sync. That is why the
  recount uses it.

**A fixed cause list, against free text.**
- Chosen: 9 causes and 3 verdicts, which code checks against the facts.
- Simpler: let the model name a cause in its own words.
- Free text wins when real causes fall outside the list, and a person, not a bench, reads each answer. The list makes
  every answer gradable: held out, `claude-opus-5-5` named the planted cause in 11 of 21 cases.

**Confidence from a bench, against the model's own figure.**
- Chosen: a table fitted on bench runs, looked up by an evidence key that code computes.
- Simpler: ask the model for a figure.
- Neither wins yet. The model's own figure has no check at all. The table is weak: held out, it did worse than a
  constant forecast, 0.265 against 0.253 (`bench score --set held-out`). With 9 to 12 runs a bin, a constant figure
  is as good.

**Python, against TypeScript.**
- Chosen: Python 3.12 with FastAPI, run by uv, and a page in plain JavaScript with no build step.
- The other option: TypeScript for both the service and the page, with types shared across the API.
- TypeScript wins when the page grows. Today the page is 795 lines of JavaScript (`wc -l` on its modules). It formats
  only axis ticks and whole counts; every other number comes as a string from the API.

**A median against the repository's own past, against a fixed limit.**
- Chosen: compare a period with its 8 earlier periods, by their median and spread, at a threshold of 5.0.
- Simpler: a fixed limit, such as 24 hours to a first review.
- A fixed limit wins when a team has its own target, and asks whether it met it. As a detector it misses change. In the
  demo period, the wait is 20.75 hours against a usual 1.76: unusual, yet under a 24-hour limit.

## 5. How AI was used

> Draft for the owner to rewrite.

- The tool was Claude Code. One planning and review session ran on Claude Fable 5.2. Builders ran on Claude Opus 5.5,
  at its highest effort setting, each from a written brief. A helper wrote a private explainer for each pull request.
- The owner made the design decisions. One service serves any public repository, and `astral-sh/uv` shows it. An
  evaluation layer was a must. Draft pull requests are left out. The service uses Python and SQLite, and an agent loop
  written on the provider's SDK, with no agent framework. A hard cap on model spend is set in code.
- The work is a stack of 60 small pull requests, each with a description and proof images. The owner reviewed and
  merged the first 14 one by one. The rest were too many to review one by one in the time. So the agent merged them
  in order, on the owner's request, and wrote one design document of the whole system for the owner to read.
- Before a branch was pushed, the review session checked it itself. It ran the tests and the lint at every branch
  tip, and ran the free bench again. It recounted the numbers from the stored data, and scanned for secrets and for
  real logins. It read the changes. It did not accept a builder's report as proof.
- What the agents got wrong, and how it was found:
  - A builder copied the server's rounding rule into the page's JavaScript. The review caught it. Now the server sends
    the text of every number.
  - The first prompt never said what a "first review" is. Real reports showed the gap. Prompt version 4 adds one line
    for each signal.
  - The planning session fixed a threshold rule in advance that ignored recall. The bench's own results showed the
    cost: item 3 of What comes next.
  - A builder copied the bench data with a scratch loop, not with `sync`. The review then compared the committed
    snapshot with a store that the real `sync` wrote: 26 of 26 numbers were equal.
  - One count in a review note was wrong: 6 where the data gives 5. A second helper's recount caught it.
- The paid model runs of the bench cost $13.97: `bench/runs.jsonl` holds 161 of them, each with its cost. Earlier live
  runs of the agent add to that. The demo's stored run is one of them, at $0.136.

### What I did myself

To be written by the owner.
