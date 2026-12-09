"""The one entry point, `review-health`. Only this module parses arguments or prints."""

import argparse
from collections.abc import Sequence

import uvicorn

from review_health import logs
from review_health.api.app import create_app
from review_health.config import Settings


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="review-health")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    settings = Settings.load()
    logs.configure(settings.secrets())
    if args.command == "serve":
        # log_config=None keeps uvicorn's records on the redacting handler.
        uvicorn.run(create_app(), host=args.host, port=args.port, log_config=None)
