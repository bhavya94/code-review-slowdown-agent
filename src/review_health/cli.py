"""The one entry point, `review-health`. Only this module parses arguments or prints."""

import argparse
import asyncio
import time
from collections.abc import Sequence

import uvicorn

from review_health import logs
from review_health.api.app import create_app
from review_health.config import Settings
from review_health.github.client import GitHubClient
from review_health.github.names import InvalidRepoName, RepoName
from review_health.github.parse import PageParser
from review_health.store.store import Store
from review_health.sync.job import SyncJob


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="review-health")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    sync = commands.add_parser("sync", help="copy one repository from GitHub into the store, as the API does")
    sync.add_argument("repo", help="owner/name, such as astral-sh/uv")
    args = parser.parse_args(argv)

    settings = Settings.load()
    logs.configure(settings.secrets())
    if args.command == "serve":
        # log_config=None keeps uvicorn's records on the redacting handler.
        uvicorn.run(create_app(settings), host=args.host, port=args.port, log_config=None)
    elif args.command == "sync":
        raise SystemExit(asyncio.run(_sync(settings, args.repo)))


async def _sync(settings: Settings, full_name: str) -> int:
    """Run one sync in this process. The exit code is 0 when it is done."""
    owner, _, name = full_name.partition("/")
    try:
        repo = RepoName(owner, name)
    except InvalidRepoName as error:
        print(f"{full_name!r} is not a repository name. {error}")
        return 2
    if settings.github_token is None:
        print("Set GITHUB_TOKEN first: the sync reads GitHub with it.")
        return 2
    store = await Store.open(settings.database_path)
    client = GitHubClient(settings.github_token)
    job = SyncJob(repo, store, client, PageParser(settings), settings.history_days)
    started = time.monotonic()
    try:
        state = await job.run()
    finally:
        await client.aclose()
        await store.close()
    print(f"{repo}: {state.status} in {time.monotonic() - started:.1f} s, error code {state.error_code}")
    print(f"saved {job.saved} with {client.calls} GitHub calls and {client.points} rate points")
    print(f"covered from {state.covered_from} to {state.synced_through}; issues on GitHub: {state.has_issues}")
    return 0 if state.status == "done" else 1
