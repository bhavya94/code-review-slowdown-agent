"""The sync job: copies one repository's pull requests, reviews and issues from GitHub into the store."""

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from review_health.github.client import GitHubClient, GitHubError, Page, RateLimited, RepoNotFound, TokenRejected
from review_health.github.names import RepoName
from review_health.github.parse import PageParser
from review_health.store.records import SyncState
from review_health.store.store import Store

log = logging.getLogger(__name__)
OVERLAP = timedelta(minutes=5)  # a later sync reaches back this far before the last one, in case of clock skew
ERROR_CODES = {RateLimited: "rate_limited", RepoNotFound: "repo_not_found", TokenRejected: "token_rejected"}


def error_code(error: Exception) -> str:
    if isinstance(error, GitHubError):
        return ERROR_CODES.get(type(error), "github_error")
    return "internal_error"


class SyncJob:
    """One sync of one repository. Pages come newest update first and stop at the first item older than the cutoff.

    The first sync reaches back `history_days`. A later one reaches back to the last `synced_through`, minus five
    minutes. Upserts make a repeated sync harmless.
    """

    def __init__(
        self,
        repo: RepoName,
        store: Store,
        client: GitHubClient,
        parser: PageParser,
        history_days: int,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repo
        self._store = store
        self._client = client
        self._parser = parser
        self._history = timedelta(days=history_days)
        self._clock = now
        self.saved = {"pull_requests": 0, "reviews": 0, "issues": 0}

    def _now(self) -> datetime:
        return self._clock().replace(microsecond=0)  # the store keeps seconds, so the state in memory does too

    async def begin(self) -> SyncState:
        """Write the running state and set the cutoff. `finish` does the rest."""
        started = self._now()
        previous = await self._store.read_sync_state(str(self._repo)) or SyncState(str(self._repo), "new")
        if previous.synced_through and previous.covered_from:
            self._cutoff = previous.synced_through - OVERLAP
            self._covered_from = previous.covered_from
        else:
            self._cutoff = self._covered_from = started - self._history
        self._state = replace(previous, status="running", started_at=started, finished_at=None, error_code=None,
                              retry_at=None)  # fmt: skip
        await self._store.upsert([self._state])
        return self._state

    async def finish(self) -> SyncState:
        """Copy the pages. Then write the done state, or the failed state with an error code."""
        try:
            has_issues = await self._sync_pull_requests()
            if has_issues:
                await self._sync_issues()
        except Exception as error:
            log.warning("sync of %s failed: %s", self._repo, error, exc_info=not isinstance(error, GitHubError))
            retry_at = error.retry_at if isinstance(error, RateLimited) else None
            state = replace(self._state, status="failed", finished_at=self._now(), error_code=error_code(error),
                            retry_at=retry_at)  # fmt: skip
        else:
            state = replace(self._state, status="done", finished_at=self._now(), synced_through=self._state.started_at,
                            covered_from=self._covered_from, has_issues=has_issues, retry_at=None)  # fmt: skip
            log.info("sync of %s done: saved %s", self._repo, self.saved)
        await self._store.upsert([state])
        return state

    async def run(self) -> SyncState:
        await self.begin()
        return await self.finish()

    async def _sync_pull_requests(self) -> bool:
        has_issues = False
        async for page in self._client.pull_request_pages(self._repo):
            has_issues = page.has_issues
            fresh = self._fresh(page)
            pull_requests, reviews = self._parser.pull_requests(self._repo, fresh)
            await self._store.upsert(pull_requests, reviews)  # one page, one transaction
            self.saved["pull_requests"] += len(pull_requests)
            self.saved["reviews"] += len(reviews)
            if len(fresh.nodes) < len(page.nodes):
                break
        return has_issues

    async def _sync_issues(self) -> None:
        async for page in self._client.issue_pages(self._repo):
            fresh = self._fresh(page)
            issues = self._parser.issues(self._repo, fresh)
            await self._store.upsert(issues)
            self.saved["issues"] += len(issues)
            if len(fresh.nodes) < len(page.nodes):
                break

    def _fresh(self, page: Page) -> Page:
        """The page up to its first item older than the cutoff. Items come newest update first."""
        fresh = []
        for node in page.nodes:
            if datetime.fromisoformat(node["updatedAt"]) < self._cutoff:
                break
            fresh.append(node)
        return replace(page, nodes=fresh)
