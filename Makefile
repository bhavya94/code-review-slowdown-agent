.PHONY: setup test lint serve bench gate

setup:
	uv sync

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
