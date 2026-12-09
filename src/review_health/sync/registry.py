"""One sync job per repository, run as a task in the event loop."""

import asyncio
from datetime import UTC, datetime

from review_health.github.client import GitHubClient
from review_health.github.names import RepoName
from review_health.github.parse import PageParser
from review_health.store.records import SyncState
from review_health.store.store import Store
from review_health.sync.job import SyncJob


class SyncRefused(Exception):
    """A sync cannot start now: the token is missing, or a rate limit from the last attempt still holds."""

    def __init__(self, code: str, message: str, retry_at: datetime | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.retry_at = retry_at


class SyncRegistry:
    """Starts a sync job as a task, or joins the one that runs for the same repository.

    `client` is None when no token is set; then every start is refused.
    """

    def __init__(self, store: Store, client: GitHubClient | None, parser: PageParser, history_days: int) -> None:
        self._store = store
        self._client = client
        self._parser = parser
        self._history_days = history_days
        self._tasks: dict[str, asyncio.Task[SyncState]] = {}
        self._lock = asyncio.Lock()

    async def start(self, repo: RepoName) -> SyncState:
        """Start a sync and return its running state. A second call while it runs joins it."""
        key = str(repo)
        async with self._lock:
            if key not in self._tasks:
                await self._check_can_start(key)
                assert self._client is not None  # checked above
                job = SyncJob(repo, self._store, self._client, self._parser, self._history_days)
                state = await job.begin()
                task = asyncio.create_task(job.finish(), name=f"sync {repo}")
                self._tasks[key] = task
                task.add_done_callback(lambda _: self._tasks.pop(key, None))
                return state
        running = await self._store.read_sync_state(key)
        assert running is not None  # the job wrote it before it was registered
        return running

    def task(self, repo: RepoName) -> asyncio.Task[SyncState] | None:
        """The running sync of `repo`, if any."""
        return self._tasks.get(str(repo))

    async def close(self) -> None:
        """Cancel running syncs. Their state stays `running`, and the next start marks it `interrupted`."""
        for task in list(self._tasks.values()):
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def _check_can_start(self, key: str) -> None:
        if self._client is None:
            raise SyncRefused("token_missing", "Set GITHUB_TOKEN: the sync reads GitHub with it.")
        last = await self._store.read_sync_state(key)
        if last and last.retry_at and last.retry_at > datetime.now(UTC):
            raise SyncRefused("rate_limited", "GitHub's rate limit from the last sync still holds.", last.retry_at)
