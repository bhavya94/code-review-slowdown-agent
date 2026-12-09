import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from review_health.github.client import GitHubClient, GitHubError, Page, RateLimited, RepoNotFound, TokenRejected
from review_health.github.names import RepoName

TOKEN = "fake-token-for-tests"
UV = RepoName("astral-sh", "uv")
RATE = {"cost": 2, "remaining": 4987, "resetAt": "2026-12-09T00:50:44Z"}
REVIEW = {"id": "PRR_kwDOGHp6cc6tRz1Q", "state": "COMMENTED", "submittedAt": "2026-12-04T20:15:52Z",
          "author": {"__typename": "User", "login": "mira-okafor"}}  # fmt: skip


class FakeGitHub:
    """Gives the replies in order, and keeps every request it gets."""

    def __init__(self, *replies: httpx.Response | Exception) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def client(self, retry_waits: tuple[float, ...] = ()) -> GitHubClient:
        return GitHubClient(SecretStr(TOKEN), transport=httpx.MockTransport(self.handle), retry_waits=retry_waits)

    def variables(self, index: int) -> dict[str, Any]:
        return dict(json.loads(self.requests[index].content)["variables"])


def reply(repository: dict[str, Any] | None, **extra: Any) -> httpx.Response:
    return httpx.Response(200, json={"data": {"rateLimit": RATE, "repository": repository}, **extra})


def connection(nodes: list[dict[str, Any]], next_cursor: str | None = None) -> dict[str, Any]:
    return {"pageInfo": {"hasNextPage": next_cursor is not None, "endCursor": next_cursor}, "nodes": nodes}


def pull_requests(*nodes: dict[str, Any], next_cursor: str | None = None) -> httpx.Response:
    return reply({"hasIssuesEnabled": True, "pullRequests": connection(list(nodes), next_cursor)})


def pull_request(number: int, reviews: int = 1, more_reviews_after: str | None = None) -> dict[str, Any]:
    return {"number": number, "reviews": connection([REVIEW] * reviews, more_reviews_after)}


async def drain(pages: AsyncIterator[Page]) -> list[Page]:
    return [page async for page in pages]


async def test_pages_follow_the_cursor_on_one_fixed_host() -> None:
    github = FakeGitHub(
        pull_requests(pull_request(23558), pull_request(23535), next_cursor="Y3Vyc29yOnYyOpK0MjAyNi0xMi0wN1Qy"),
        pull_requests(pull_request(23401)),
    )
    client = github.client()
    pages = await drain(client.pull_request_pages(UV))
    assert [[node["number"] for node in page.nodes] for page in pages] == [[23558, 23535], [23401]]
    assert (client.calls, client.points) == (2, 4)
    assert [github.variables(i)["after"] for i in range(2)] == [None, "Y3Vyc29yOnYyOpK0MjAyNi0xMi0wN1Qy"]
    for request in github.requests:
        assert (request.method, str(request.url)) == ("POST", "https://api.github.com/graphql")
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert all(request.extensions["timeout"].values())


async def test_reviews_past_the_first_100_come_from_a_follow_up_query() -> None:
    github = FakeGitHub(
        pull_requests(pull_request(23558, reviews=100, more_reviews_after="Y3Vyc29yOnYyOpO0MjAy")),
        reply({"pullRequest": pull_request(23558, reviews=22)}),
    )
    [page] = await drain(github.client().pull_request_pages(UV))
    assert len(page.nodes[0]["reviews"]["nodes"]) == 122
    assert github.variables(1) == {"owner": "astral-sh", "name": "uv", "number": 23558, "after": "Y3Vyc29yOnYyOpO0MjAy"}


async def test_queries_ask_for_no_text() -> None:
    github = FakeGitHub(
        pull_requests(pull_request(23558, reviews=100, more_reviews_after="Y3Vyc29yOnYyOpO0MjAy")),
        reply({"pullRequest": pull_request(23558)}),
        reply({"hasIssuesEnabled": True, "issues": connection([])}),
    )
    client = github.client()
    await drain(client.pull_request_pages(UV))
    await drain(client.issue_pages(UV))
    sent = [json.loads(request.content)["query"] for request in github.requests]
    assert len(sent) == 3
    assert not [query for query in sent if re.search(r"\b(title|body\w*|comments?)\b", query, re.I)]


@pytest.mark.parametrize("status", [200, 403])
async def test_rate_limit_is_a_typed_error_with_the_reset_time(status: int) -> None:
    reset = datetime(2026, 12, 9, 0, 50, 44, tzinfo=UTC)
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(reset.timestamp()))}
    limited = httpx.Response(status, headers=headers, json={"errors": [{"type": "RATE_LIMITED"}]})
    with pytest.raises(RateLimited) as caught:
        await drain(FakeGitHub(limited).client().issue_pages(UV))
    assert caught.value.retry_at == reset


async def test_secondary_rate_limit_uses_retry_after() -> None:
    before = datetime.now(UTC)
    with pytest.raises(RateLimited) as caught:
        await drain(FakeGitHub(httpx.Response(429, headers={"retry-after": "60"})).client().issue_pages(UV))
    assert before + timedelta(seconds=60) <= caught.value.retry_at <= datetime.now(UTC) + timedelta(seconds=60)


async def test_missing_repository_is_not_found() -> None:
    gone = reply(None, errors=[{"type": "NOT_FOUND", "path": ["repository"]}])
    with pytest.raises(RepoNotFound):
        await drain(FakeGitHub(gone).client().pull_request_pages(RepoName("astral-sh", "uv-archive")))


async def test_an_error_with_no_data_is_not_a_missing_repository() -> None:
    message = "Something went wrong while executing your query."
    broken = httpx.Response(200, json={"data": None, "errors": [{"message": message}]})
    with pytest.raises(GitHubError) as caught:
        await drain(FakeGitHub(broken).client().issue_pages(UV))
    assert not isinstance(caught.value, RepoNotFound)


async def test_redirect_is_not_followed() -> None:
    github = FakeGitHub(httpx.Response(301, headers={"location": "https://api.github.example/graphql"}))
    with pytest.raises(GitHubError):
        await drain(github.client().issue_pages(UV))
    assert len(github.requests) == 1


@pytest.mark.parametrize(
    "failure",
    [httpx.Response(500, json={"message": f"Server error for Bearer {TOKEN}"}), httpx.ReadTimeout(f"Bearer {TOKEN}")],
)
async def test_failure_is_a_github_error_that_never_echoes_the_token(failure: httpx.Response | Exception) -> None:
    with pytest.raises(GitHubError) as caught:
        await drain(FakeGitHub(failure).client().issue_pages(UV))
    assert TOKEN not in str(caught.value)


async def test_a_rejected_token_has_its_own_error_that_never_echoes_it() -> None:
    rejected = httpx.Response(401, json={"message": f"Bad credentials: Bearer {TOKEN}"})
    with pytest.raises(TokenRejected) as caught:
        await drain(FakeGitHub(rejected).client().issue_pages(UV))
    assert TOKEN not in str(caught.value)


@pytest.mark.parametrize("fault", [httpx.ConnectError("Connection reset by peer"), httpx.Response(503)])
async def test_one_short_fault_is_tried_again(fault: httpx.Response | Exception) -> None:
    github = FakeGitHub(fault, reply({"hasIssuesEnabled": True, "issues": connection([{"number": 23629}])}))
    [page] = await drain(github.client(retry_waits=(0, 0)).issue_pages(UV))
    assert [node["number"] for node in page.nodes] == [23629]
    assert len(github.requests) == 2


async def test_three_short_faults_give_up() -> None:
    github = FakeGitHub(httpx.Response(502), httpx.Response(504), httpx.Response(502))
    with pytest.raises(GitHubError):
        await drain(github.client(retry_waits=(0, 0)).issue_pages(UV))
    assert len(github.requests) == 3


async def test_a_rate_limit_is_not_tried_again() -> None:
    github = FakeGitHub(httpx.Response(429, headers={"retry-after": "60"}))
    with pytest.raises(RateLimited):
        await drain(github.client(retry_waits=(0, 0)).issue_pages(UV))
    assert len(github.requests) == 1
