.PHONY: setup demo test lint serve bench gate

DEMO_DB = data/demo.db

setup:
	uv sync

# The page on the committed snapshot of astral-sh/uv and one stored real report. No token, no key, no network.
demo: setup
	rm -f $(DEMO_DB) $(DEMO_DB)-wal $(DEMO_DB)-shm
	uv run review-health --database $(DEMO_DB) snapshot load bench/snapshots/astral-sh__uv.jsonl.gz
	uv run review-health --database $(DEMO_DB) investigation load demo/investigation.json
	@echo "Open http://127.0.0.1:8000/?repo=astral-sh/uv&from=2026-11-10&to=2026-11-24"
	env -u GITHUB_TOKEN -u ANTHROPIC_API_KEY uv run review-health --database $(DEMO_DB) serve

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

serve:
	uv run review-health serve

bench:
	uv run review-health bench table

gate:
	uv run review-health bench gate
