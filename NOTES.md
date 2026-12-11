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
   The bake-off (`bench bakeoff`) later showed that no rule of this kind works here: three real slowdowns of 7 to 12
   times sit inside the tuning periods.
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
10. **Show the judge the baseline of each cited fact.** 29 of 135 first reports remark on the baseline's history, and
    the judge sees only the usual value and the score.
11. **Check a count that is written as a word.** 13 of 135 first reports write one, such as "Ten pull requests". The
    code check reads digits only. The judge found this gap.
12. **Label new reports, with a second person.** Version 2 of the judge's prompt is tuned on the 30 labels, so a clean
    kappa needs reports that it has not seen.

## 4. Trade-offs

The choices I would look at again, each with what I measured.

**An agent with tools, against one model call.** I ran the same 37 held-out cases three ways (`bench three-way`). The
tool loop and one call with every fact named the same 10 of 21 planted causes, and the loop cost less ($0.035 against
$0.059 a run). One call with the finding alone costs a third of the loop, but it named none of the 6 causes that need
a breakdown. No gap is larger than chance at 37 cases, hence I keep the loop and I do not claim more for it.

**A fixed list of causes, against free text.** The model picks from 8 causes, and code checks each verdict against
the facts. The list makes every answer gradable (11 of 21 planted causes named, held out), and the price is that the
model cannot bring its own hypothesis. Free text wins when the real cause is outside the list.

**An LLM judge, against my own reading.** A judge is one more model that can be wrong, so I tested it before I trusted
it. It caught the reports that code broke, but against my own labels on 30 reports its kappa on "grounded" was 0.10.
I wrote version 2 of its prompt from the disagreements, and kappa rose to 0.30 while it still caught 11 or 12 of 12
broken reports of each kind. Version 2 is tuned on my labels, so a pass from this judge holds and a fail needs a
second look.

**The repository's own past, against a fixed limit.** A fixed limit (24 hours to a first review) is simpler, and it
wins when a team has its own target. As a detector it misses change: the demo period is 20.75 hours against a usual
1.76, which is unusual and still under 24. Five classic methods, scored against the robust score that this tool uses
(`bench bakeoff`), did not beat it by more than chance.

**Size.** The bench and the judge are 37% of the Python. The evaluation is the point of this build, so it stays in
the repo.

The smaller choices: SQLite in one file while one process writes, GraphQL for the sync and REST for the recount (so
the second count shares no code with the first), and Python with a page in plain JavaScript.

## 5. How AI was used

- The tool was Claude Code: one planning and review session on Claude Fable 5.2, and builders on Claude Opus 5.5 that
  each worked from a written brief. The agents wrote the code and the tests. I directed what to build and how to
  measure it.
- The codebase is broken into small pull requests on purpose (over 90 of them), so that it is easy to review one
  specific part of the codebase at a time. Each description says what the pull request adds and how it was checked.
- Nothing merged on a builder's word. Before each merge the review session ran the tests and the lint at every branch
  tip, ran the free bench again, recounted the numbers from the stored data, and scanned for secrets and real logins.
- What the agents got wrong, and how it was found:
  - A builder copied the server's rounding rule into the page. The review caught it, and now the server sends the
    text of every number.
  - The planning session fixed a threshold rule in advance that ignored recall. The bake-off showed that the rule
    cannot work on these repositories.
  - The first judge prompt failed most good reports on "grounded". My own labels showed it, and version 2 came from
    them.
- The paid model runs cost about $28 in all, and every paid command takes a spend cap. `bench/runs.jsonl` holds the
  161 bench runs with the cost of each ($13.97 together).

### What I did myself

What I did myself was direct the idea, make the core evaluation-based, and ensure that human grading is taken into
account to create stronger evals.

Most of my recent work has been the evaluation side of LLM systems (rubrics, ground-truth sets, inter-rater
reliability, LLM judges calibrated against human labels) and agents that run in production, and that experience
decided the shape of this repo. Finding an outlier outside of the usual distribution doesn't need a generative model,
it's an overkill to be honest, so that part is plain statistics and the ingestion is a "pre-processing" step. Where
an LLM adds value is how those outliers are explained, hence the agent and its evaluation are the core.

The setup also follows what I have been building in the open with coding agents. `llm-judge-vs-expert-labels`
measures how well an LLM judge reproduces an expert's labels, and here I graded 30 reports blind with the judge's own
rubric, which is what led to version 2 of the judge. `reflection-agent-for-paper-qa` measures a reflection loop
against one-shot answering, and the three-way test asks the same of the tool loop. The small pull requests (one
concept each) come from `python-concurrency`, and the layout is the one I ask for in every project: an
object-oriented approach and a clear modular division of where each logic lives.
