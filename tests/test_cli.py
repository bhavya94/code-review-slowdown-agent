"""The entry point: each command that the parser accepts has exactly one handler, and nothing else has one."""

import argparse

from review_health.cli import HANDLERS, _parser


def subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    found = [action for action in parser._actions if isinstance(action, argparse._SubParsersAction)]
    return dict(found[0].choices) if found else {}


def test_every_command_has_one_handler() -> None:
    accepted: set[tuple[str, str | None]] = set()
    for command, parser in subcommands(_parser()).items():
        actions: list[str | None] = [*subcommands(parser)] or [None]
        accepted |= {(command, action) for action in actions}
    assert accepted == set(HANDLERS)
