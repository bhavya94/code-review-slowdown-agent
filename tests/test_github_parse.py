import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from review_health.config import Settings
from review_health.github.client import Page
from review_health.github.names import RepoName
from review_health.github.parse import PageParser
from review_health.store.records import Issue, PullRequest, Review
from review_health.store.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
UV = RepoName("astral-sh", "uv")
PARSER = PageParser(replace(Settings.load({}), bot_logins=frozenset({"release-train"})))


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text)


def page(fixture: str, field: str) -> tuple[list[dict[str, Any]], Page]:
    """The fixture's nodes, and the Page the client would make of them."""
    connection = json.loads((FIXTURES / fixture).read_text())["data"]["repository"][field]
    info = connection["pageInfo"]
    return connection["nodes"], Page(connection["nodes"], info["endCursor"], info["hasNextPage"], True)


def pull_requests() -> dict[int, PullRequest]:
    return {pr.number: pr for pr in PARSER.pull_requests(UV, page("pull_request_page.json", "pullRequests")[1])[0]}


def test_a_merged_pull_request_keeps_every_field() -> None:
    assert pull_requests()[23558] == PullRequest(
        repo="astral-sh/uv",
        number=23558,
        author_login="mira-okafor",
        author_is_person=True,
        is_draft=False,
        state="MERGED",
        created_at=utc("2026-12-04T19:54:22Z"),
        opened_for_review_at=utc("2026-12-04T19:54:22Z"),
        merged_at=utc("2026-12-08T19:22:58Z"),
        closed_at=utc("2026-12-08T19:22:58Z"),
        updated_at=utc("2026-12-08T19:23:00Z"),
        additions=272,
        deletions=123,
        changed_files=3,
        docs_only=False,
        touches_tests=True,
    )


def test_opened_for_review_follows_the_first_draft_event() -> None:
    assert {number: pr.opened_for_review_at for number, pr in pull_requests().items()} == {
        23558: utc("2026-12-04T19:54:22Z"),  # no draft events: opened for review at creation
        23535: None,  # opened as a draft and never marked ready
        23490: utc("2026-12-02T15:30:00Z"),  # events out of order; the first by time is a ready event
        23472: utc("2026-11-30T08:00:00Z"),  # opened for review, then made a draft
        23411: utc("2026-11-28T14:05:00Z"),
    }


def test_people_and_bots() -> None:
    assert {number: (pr.author_login, pr.author_is_person) for number, pr in pull_requests().items()} == {
        23558: ("mira-okafor", True),
        23535: ("Release-Train", False),  # type User, but listed in the TOML file; case does not matter
        23490: (None, False),  # deleted account
        23472: ("dependabot", False),  # type Bot
        23411: ("mira-okafor", True),
    }


def test_kind_flags() -> None:
    assert {number: (pr.docs_only, pr.touches_tests) for number, pr in pull_requests().items()} == {
        23558: (False, True),
        23535: (False, False),
        23490: (True, False),
        23472: (False, False),
        23411: (False, False),  # 140 files: the two docs paths shown are not all of them
    }


def test_a_pull_request_with_no_file_list_sets_neither_flag() -> None:
    # GitHub can answer a page with no file list for one pull request, and no error. A sync of astral-sh/ruff met one.
    nodes, whole = page("pull_request_page.json", "pullRequests")
    nodes = [node | {"files": None} if node["number"] == 23558 else node for node in nodes]
    parsed = {pr.number: pr for pr in PARSER.pull_requests(UV, replace(whole, nodes=nodes))[0]}
    assert (parsed[23558].docs_only, parsed[23558].touches_tests, parsed[23558].additions) == (False, False, 272)


def test_submitted_reviews_only() -> None:
    _, reviews = PARSER.pull_requests(UV, page("pull_request_page.json", "pullRequests")[1])
    assert reviews == [
        Review("astral-sh/uv", "PRR_kwDOGHp6cc6tRz1Q", 23558, "coderabbitai", False, "COMMENTED",
               utc("2026-12-04T20:15:52Z")),
        Review("astral-sh/uv", "PRR_kwDOGHp6cc6tS0aB", 23558, "github-actions[bot]", False, "COMMENTED",
               utc("2026-12-05T08:02:10Z")),
        Review("astral-sh/uv", "PRR_kwDOGHp6cc6tS9xK", 23558, "jkowalski", True, "APPROVED",
               utc("2026-12-05T10:00:00Z")),
    ]  # fmt: skip


def test_issues() -> None:
    assert PARSER.issues(UV, page("issue_page.json", "issues")[1]) == [
        Issue("astral-sh/uv", 23629, True, utc("2026-12-08T19:11:07Z"), None, utc("2026-12-08T19:18:12Z"), None),
        Issue("astral-sh/uv", 2658, False, utc("2024-03-25T19:27:54Z"), None, utc("2026-12-08T18:42:29Z"), None),
        Issue("astral-sh/uv", 21397, False, utc("2026-09-01T14:33:15Z"), utc("2026-12-08T17:15:33Z"),
              utc("2026-12-08T17:15:33Z"), "COMPLETED"),
    ]  # fmt: skip


async def test_the_store_holds_no_title_body_or_path(tmp_path: Path) -> None:
    nodes, pull_request_page = page("pull_request_page.json", "pullRequests")
    texts = [node[field] for node in nodes for field in ("title", "body") if field in node]
    texts += [file["path"] for node in nodes for file in node["files"]["nodes"]]
    assert len(texts) == 11  # a title, a body and nine paths

    store = await Store.open(tmp_path / "review_health.db")
    for records in PARSER.pull_requests(UV, pull_request_page):
        await store.upsert(records)
    await store.close()

    stored = b"".join(path.read_bytes() for path in tmp_path.iterdir())
    assert b"mira-okafor" in stored  # stored text is plain, so the next check can see text
    assert [text for text in texts if text.encode() in stored] == []
