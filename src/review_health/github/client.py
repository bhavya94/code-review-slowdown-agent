"""The GitHub client: one fixed host, one POST per page, no redirects, a timeout on every call, typed errors."""

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from pydantic import SecretStr

from review_health.config import GITHUB_API
from review_health.github import queries
from review_health.github.names import RepoName

log = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(30.0)


class GitHubError(Exception):
    """GitHub did not return the data. The message never holds the token or a response body."""


class RateLimited(GitHubError):
    def __init__(self, retry_at: datetime) -> None:
        super().__init__(f"GitHub rate limit reached; retry at {retry_at:%Y-%m-%dT%H:%M:%SZ}.")
        self.retry_at = retry_at


class RepoNotFound(GitHubError):
    def __init__(self, repo: RepoName) -> None:
        super().__init__(f"GitHub has no public repository {repo}.")
        self.repo = repo


class TokenRejected(GitHubError):
    def __init__(self) -> None:
        super().__init__("GitHub rejected the token. Set GITHUB_TOKEN to a token that can read public repositories.")


@dataclass(frozen=True)
class Page:
    """One page of pull requests or issues, as GitHub's JSON nodes."""

    nodes: list[dict[str, Any]]
    end_cursor: str | None
    has_next_page: bool
    has_issues: bool


class GitHubClient:
    def __init__(self, token: SecretStr, transport: httpx.AsyncBaseTransport | None = None) -> None:
        """`transport` is for tests, which pass an `httpx.MockTransport`."""
        self._http = httpx.AsyncClient(
            base_url=GITHUB_API,
            headers={"Authorization": f"Bearer {token.get_secret_value()}"},
            timeout=TIMEOUT,
            follow_redirects=False,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def pull_request_pages(self, repo: RepoName, after: str | None = None) -> AsyncIterator[Page]:
        """Pull requests, newest update first. Each node holds all its reviews, past the first 100 too."""
        async for page in self._pages(queries.PULL_REQUESTS, "pullRequests", repo, after):
            for node in page.nodes:
                await self._fetch_more_reviews(repo, node)
            yield page

    def issue_pages(self, repo: RepoName, after: str | None = None) -> AsyncIterator[Page]:
        """Issues, newest update first."""
        return self._pages(queries.ISSUES, "issues", repo, after)

    async def _pages(self, query: str, field: str, repo: RepoName, after: str | None) -> AsyncIterator[Page]:
        while True:
            repository = await self._repository(query, repo, after=after)
            info = repository[field]["pageInfo"]
            yield Page(
                repository[field]["nodes"], info["endCursor"], info["hasNextPage"], repository["hasIssuesEnabled"]
            )
            if not info["hasNextPage"]:
                return
            after = info["endCursor"]

    async def _fetch_more_reviews(self, repo: RepoName, node: dict[str, Any]) -> None:
        reviews = node["reviews"]
        while reviews["pageInfo"]["hasNextPage"]:
            after = reviews["pageInfo"]["endCursor"]
            repository = await self._repository(queries.REVIEWS, repo, number=node["number"], after=after)
            pull_request = repository["pullRequest"]
            if pull_request is None:
                raise GitHubError(f"Pull request {node['number']} of {repo} disappeared during the sync.")
            reviews["nodes"].extend(pull_request["reviews"]["nodes"])
            reviews["pageInfo"] = pull_request["reviews"]["pageInfo"]

    async def _repository(self, query: str, repo: RepoName, **variables: object) -> dict[str, Any]:
        """POST one query and return `data.repository`, or raise a typed error."""
        payload = {"query": query, "variables": {"owner": repo.owner, "name": repo.name, **variables}}
        try:
            response = await self._http.post("/graphql", json=payload)
        except httpx.HTTPError as error:
            raise GitHubError(f"The call to GitHub failed: {type(error).__name__}.") from error
        try:
            body = response.json()
        except ValueError:
            body = {}
        error_types = {error.get("type") for error in body.get("errors") or []}
        limited = response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers
        if "RATE_LIMITED" in error_types or (response.status_code in (403, 429) and limited):
            raise RateLimited(_retry_at(response.headers))
        if response.status_code == 401:
            raise TokenRejected()
        if response.status_code != 200:
            raise GitHubError(f"GitHub replied with HTTP {response.status_code}.")
        data = body.get("data") or {}
        if "NOT_FOUND" in error_types and data.get("repository") is None:
            raise RepoNotFound(repo)
        if error_types or data.get("repository") is None:
            kinds = ", ".join(sorted(str(kind) for kind in error_types if kind)) or "no data"
            raise GitHubError(f"GitHub could not answer the query ({kinds}).")
        rate = data.get("rateLimit") or {}
        log.info("GitHub query for %s cost %s points; %s left", repo, rate.get("cost"), rate.get("remaining"))
        repository: dict[str, Any] = data["repository"]
        return repository


def _retry_at(headers: httpx.Headers) -> datetime:
    if "retry-after" in headers:
        return datetime.now(UTC) + timedelta(seconds=int(headers["retry-after"]))
    if "x-ratelimit-reset" in headers:
        return datetime.fromtimestamp(int(headers["x-ratelimit-reset"]), UTC)
    return datetime.now(UTC) + timedelta(minutes=1)
