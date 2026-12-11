# Do the numbers add up?

Four checks compare the service's numbers with a second count.

1. **A recount through a second API.** The sync reads GitHub's GraphQL API. `recount` counts six signals again from
   GitHub's REST API, by the same rules, and prints both counts side by side. It ignores events after the last sync.
   It names each item that differs, and marks the ones that changed after the sync. It exits 0 on a full match.
   It needs a token, so the demo cannot run it:

   ```sh
   uv run --env-file .env review-health recount astral-sh/uv 2026-11-10 2026-11-24
   ```

   On 2026-12-10, on a store that `sync` had just written, all six signals matched. The recount took 51 s:

   ```
   astral-sh/uv 2026-11-10..2026-11-24: the service against a REST recount, ignoring events after 2026-12-10 23:46:13+00:00
   signal                             service   recount  result
   prs_opened                              81        81  match
   prs_merged                              58        58  match
   median_first_review_wait_hours       20.75     20.75  match
   reviews_done                            57        57  match
   issues_opened                           30        30  match
   issues_closed                           21        21  match
   378 REST calls
   ```

   The six signals are pull requests opened and merged, the median wait for a first review, reviews done, and issues
   opened and closed. `tests/test_recount.py` runs the same counts on recorded REST pages, with no network:

   ```
   $ uv run pytest tests/test_recount.py -v
   tests/test_recount.py::test_the_recount_counts_the_rest_pages_by_the_same_rules PASSED [ 33%]
   tests/test_recount.py::test_a_next_link_to_another_host_is_refused PASSED [ 66%]
   tests/test_recount.py::test_compare_names_the_items_that_differ_and_marks_later_changes PASSED [100%]
   ```

2. **The snapshot against its store.** A loaded snapshot gives the same finding as the store that it came from:
   `tests/test_snapshot.py`, `test_a_loaded_snapshot_gives_the_same_finding`.
3. **The page against the API.** Each fact in a reply carries `shown`, the strings that the renderer writes. This
   holds for each signal and baseline fact, each pull request row, and each evidence item. The finding's caveats and
   store counts come as text too. So do a run's time, cost, turns and tokens, and each step's facts. The page writes those
   strings. It formats only calendar days, and the counts of the lists that it shows. `tests/test_finding_routes.py`,
   `test_each_fact_of_the_finding_comes_with_the_renderers_strings`, `tests/test_investigation_routes.py`,
   `test_each_evidence_item_shows_the_text_that_the_renderer_wrote`, and `tests/test_demo.py`,
   `test_the_page_gets_every_figure_of_the_finding_and_the_run_as_text`, check it.
4. **The bench against its baseline.** `make gate` measures every bench score again, and compares each with
   `bench/baseline.json`:

   ```
   $ make gate
   uv run review-health bench gate
   56 scores against the baseline, with a margin of 0.02: none fell.
   ```
