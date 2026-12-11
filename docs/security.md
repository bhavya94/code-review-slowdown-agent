# Security

| Risk | What the code does | Test |
|---|---|---|
| A token in a log or an error | The token comes from the environment only, and settings hold it as a hidden secret. The logger hides it and the `Authorization` header. An error from GitHub never echoes it. | `tests/test_config.py`: `test_token_comes_from_the_environment_and_stays_hidden`; `tests/test_logs.py`: `test_log_hides_the_token_and_the_authorization_header`; `tests/test_github_client.py`: `test_failure_is_a_github_error_that_never_echoes_the_token` |
| A token in the repository | Git ignores `.env`. A scan of every commit on every branch finds no real token. Its only match is a fake key that a test held until 2026-12-11. No tracked file matches now. | The scan below; `tests/test_config.py`: `test_no_tracked_file_holds_a_string_that_the_readme_secret_scan_matches` |
| Prompt injection through repository text | The queries ask for no title, description or comment. They read file paths, but the parser only sets two flags from them and drops them. So the store holds no text and no path. The model sees facts with IDs and pseudonyms only. Its tool inputs are typed, and a bad one comes back as an error. | `tests/test_github_client.py`: `test_queries_ask_for_no_text`; `tests/test_github_parse.py`: `test_the_store_holds_no_title_body_or_path`; `tests/test_tools.py`: `test_an_unknown_tool_and_bad_inputs_come_back_as_errors` |
| A login in a reply, a report or a file | Reviewers appear as `reviewer_a`, `reviewer_b`. Snapshots and stored bench runs hold pseudonyms. | `tests/test_investigation_routes.py`: `test_no_login_reaches_the_model_or_any_reply`; `tests/test_snapshot.py`: `test_a_snapshot_holds_no_login`; `tests/test_runner.py`: `test_a_stored_run_holds_labels_and_never_a_login` |
| A request to another host | The service checks a repository name before any call. The GitHub client posts to one fixed host and follows no redirect. The recount refuses a next link to another host. | `tests/test_sync_routes.py`: `test_a_bad_name_gets_422_and_no_call`; `tests/test_github_client.py`: `test_pages_follow_the_cursor_on_one_fixed_host`, `test_redirect_is_not_followed`; `tests/test_recount.py`: `test_a_next_link_to_another_host_is_refused` |
| A page on another site starts work | The service listens on 127.0.0.1, so any page that the user opens can send it a POST. A POST whose `Origin` header is not the service's own gets 403 `foreign_origin`, so no such page can start a sync or a paid run. The service's own page works, and so does a request with no `Origin`, such as curl. | `tests/test_sync_routes.py`: `test_a_post_from_a_page_on_another_site_gets_403_and_starts_no_sync`; `tests/test_investigation_routes.py`: `test_a_post_from_a_page_on_another_site_gets_403_and_starts_no_run` |
| Model prose on the page | The two pages load nothing from another origin, and the service serves their fonts. Their `Content-Security-Policy` header allows no inline script or style. The script builds each node and sets its text, and never parses API text as HTML. | `tests/test_page.py`: `test_the_page_comes_with_its_policy_and_the_docs_stay_as_they_were`, `test_the_page_loads_nothing_from_another_origin_and_runs_no_inline_code`, `test_no_script_parses_text_as_markup` |
| An error reply that leaks a value | Every error has one shape. An unexpected error hides its text, and a bad input names its field without echoing it. | `tests/test_api.py`: `test_unexpected_error_hides_its_text`, `test_invalid_input_names_the_field_without_echoing_it` |
| Spend | Caps per run and for the whole store, in the TOML file. The meter refuses a model call that would start at a cap. The bench runner stops before a run that could pass its budget. `make demo` unsets both keys for its server. | `tests/test_model_meter.py`: `test_the_meter_refuses_a_call_that_would_start_at_a_cap`; `tests/test_investigator.py`: `test_each_cap_ends_the_run_with_a_template_that_names_it`; `tests/test_runner.py`: `test_the_runner_stops_before_a_run_that_could_pass_the_budget` |

The pages are plain HTML, CSS and a few JavaScript modules in `src/review_health/api/page/`. They have no build
step. The three typefaces are in `static/fonts/`, each with its SIL Open Font License.

The secret scan reads every change of every commit, with the token shapes of GitHub, Anthropic, AWS, Google and
Slack, and private keys. It counts the lines that match:

```sh
P='gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}|sk-ant-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
git log --all -p --text | grep -cE "$P"    # 2 on 2026-12-11: a fake key in a test, as added and as removed
```
