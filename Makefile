.PHONY: setup demo test lint serve bench gate help
.DEFAULT_GOAL := help

DEMO_DB = data/demo.db
PORT = 8000

setup: ## install the dependencies with uv, and Python 3.12 if the machine has none
	uv sync

demo: setup ## serve the page on the snapshot of astral-sh/uv and its stored report: no token, no key, no network; PORT=8010 serves on another port
	rm -f $(DEMO_DB) $(DEMO_DB)-wal $(DEMO_DB)-shm
	uv run review-health --database $(DEMO_DB) snapshot load bench/snapshots/astral-sh__uv.jsonl.gz
	uv run review-health --database $(DEMO_DB) investigation load demo/investigation.json
	@echo "Open http://127.0.0.1:$(PORT)/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24"
	env -u GITHUB_TOKEN -u ANTHROPIC_API_KEY uv run review-health --database $(DEMO_DB) serve --port $(PORT)

test: ## run the tests: no network, no token, no key
	uv run pytest

lint: ## check with ruff, ruff format and mypy (strict)
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

serve: ## serve the API and the page on the store that the TOML file names, with the secrets in .env if it exists
	uv run $(if $(wildcard .env),--env-file .env) review-health serve

bench: ## print every bench score as one table: no token, no key, about two minutes
	uv run review-health bench table

gate: ## compare every bench score with bench/baseline.json; exit 1 when one fell
	uv run review-health bench gate

help: ## list these targets
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/^([a-z]+):.*## /\1\t/' | expand -t 8
