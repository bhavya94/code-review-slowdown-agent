# How we measure it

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

## The data and the plants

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

## The split

Three repositories tune: `astral-sh/uv`, `pydantic/pydantic` and `pytest-dev/pytest`. Three are held out:
`scikit-learn/scikit-learn`, `astral-sh/ruff` and `django/django`. One commit froze every tuned value before any
held-out score. From then on, `bench/bench.toml` says `frozen = true`. Before it, the held-out set refuses to load.
After it, the tuning command refuses to run. The tuning command has no held-out option at all.

## The scores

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

## The results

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

## The detector bake-off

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

## The three-way test: does the tool loop earn its cost?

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

The judge's pass count on each rubric line, at judge prompt version 2. The judge grades no template, so a Haiku row
counts fewer reports:

| Model, arm | Grounded | Reasoned | Calibrated | Actionable | Clear |
|---|---|---|---|---|---|
| `claude-sonnet-5-5`, `loop` | 13 of 37 | 34 of 37 | 34 of 37 | 30 of 37 | 37 of 37 |
| `claude-sonnet-5-5`, `all_facts` | 14 of 37 | 31 of 37 | 33 of 37 | 31 of 37 | 36 of 37 |
| `claude-sonnet-5-5`, `finding_only` | 18 of 37 | 33 of 37 | 36 of 37 | 32 of 37 | 36 of 37 |
| `claude-haiku-5-5`, `loop` | 9 of 31 | 25 of 31 | 25 of 31 | 22 of 31 | 31 of 31 |
| `claude-haiku-5-5`, `all_facts` | 15 of 34 | 24 of 34 | 33 of 34 | 23 of 34 | 31 of 34 |
| `claude-haiku-5-5`, `finding_only` | 8 of 32 | 30 of 32 | 31 of 32 | 25 of 32 | 27 of 32 |

**The paired view.** The arms share their cases, so the test compares each one-call arm with the loop case by case. An
exact McNemar test reads the cases that only one arm got right. No difference from the loop is larger than chance, at p
below 0.05. With `claude-sonnet-5-5`, `all_facts` got the same 10 planted causes right as the loop. The closest call is
`calibrated`, where `finding_only` passes 9 reports that the loop fails, and fails 2 (p 0.065).

**What it means.** With `claude-sonnet-5-5`, one call with every fact named the same causes as the loop, and cost more:
the loop reads only the facts it asks for. One call with the finding alone cost about a third as much, and held back
more often. But it never sees a breakdown, so it named a slower group in 0 of 6 cases, against 2 of 6 for the loop.
With 37 cases, only a large difference can show, so this evidence is too weak to change the product.

## What is not measured

- `more_prs_arrived`, `mix_shifted` and `team_did_less_overall` have no plant.
- Whether a sentence claims more than its facts support. Code checks numbers and verdicts, not meaning.
- Real periods. Planted problems are simpler than real ones, and a real period has no known cause.

## Run it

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
