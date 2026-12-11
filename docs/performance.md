# Performance

**What is stored, and why.** SQLite, in one file, in WAL mode. The store holds one row per pull request, review and
issue, with no text. It also holds the sync state of each repository, and each investigation with its steps. A finding
reads only the store, so no finding waits on GitHub. After `make demo`, `data/demo.db` holds a year of `astral-sh/uv` in 3,538,944 bytes.

**A finding.** On the demo store, the finding of one 14-day period takes 0.10 s, and the pull request list takes
0.04 s. Each is the median of 5 calls, timed with `curl -w "%{time_total}"`. The service computes a finding
again on each request, from the store.

**A second request for the same period.** It makes no upstream call: only the sync route holds a GitHub client. It
makes no model call either. Once a model wrote a report and the checker passed it, the same investigation POST
replies 200 with that stored run. `tests/test_investigation_routes.py`,
`test_the_same_post_twice_returns_the_stored_run_without_a_second_model_call`, proves it. A run that ended in a
template starts again, so a key that is set later gets a real report.

**A sync.** One GraphQL call reads 50 pull requests, with up to 100 reviews each. A pull request with more reviews gets
one more call for each further 100. One call reads 100 issues. A first sync reaches back 150 days, and a later one
reads only what changed since the last sync, less five minutes. `sync` prints its count of calls, its rate points and
its seconds. On 2026-12-10, a first sync of `astral-sh/uv` saved 2,935 pull requests, 4,867 reviews and 805 issues. It
made 70 GitHub calls for 129 rate points, and took 327 s. The median time from one call to the next was 5.1 s.

**An investigation.** At prompt version 4, the median run of `claude-opus-5-5` on the held-out set takes 2 model turns,
5 read calls and 25.9 s. It costs $0.124, and $0.241 at the 90th percentile. The demo's stored run cost $0.136 in
29.1 s. The bench table above gives the same figures for the two cheaper models. They come from
`uv run review-health bench score --set held-out`.
