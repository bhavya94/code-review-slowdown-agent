"""The bundled repositories: each one with a snapshot under `bench/snapshots/`. With no GitHub token, a sync of one
of them loads its snapshot instead of reading GitHub, and with it each stored investigation of it under `demo/`."""

import asyncio
from pathlib import Path

from review_health.agent.investigation_file import InvestigationFile
from review_health.bench.config import BENCH
from review_health.bench.snapshot import Snapshot
from review_health.store.records import SyncState
from review_health.store.store import Store

SNAPSHOTS = BENCH / "snapshots"
STORED = BENCH.parent / "demo"  # investigation files of real runs on the snapshots
SUFFIX = ".jsonl.gz"


class Bundled:
    """Loads a bundled repository's snapshot into the store. A repository that the store holds already is left as
    it is, so a second load changes nothing."""

    def __init__(self, store: Store, folder: Path = SNAPSHOTS, stored: Path = STORED) -> None:
        self._store = store
        self._folder = folder
        self._stored = stored
        self._lock = asyncio.Lock()  # two requests at once load a snapshot once

    def names(self) -> list[str]:
        """`owner/name` of each snapshot file, such as `astral-sh/uv` for `astral-sh__uv.jsonl.gz`. An owner name
        has no underscore, so the first `__` splits it from the name."""
        files = self._folder.glob(f"*{SUFFIX}")
        return sorted(path.name.removesuffix(SUFFIX).replace("__", "/", 1) for path in files)

    def holds(self, repo: str) -> bool:
        return repo in self.names()

    async def load(self, repo: str) -> SyncState:
        """The repository's sync state once its records are in the store. It ends `done`."""
        async with self._lock:
            stored = await self._store.read_sync_state(repo)
            if stored is not None and stored.synced_through is not None:
                return stored  # loaded before, or synced from GitHub: the store answers already
            path = self._folder / f"{repo.replace('/', '__', 1)}{SUFFIX}"
            snapshot = await asyncio.to_thread(Snapshot.read, path)
            await self._store.upsert(snapshot.pull_requests, snapshot.reviews, snapshot.issues)
            await self._store.upsert([snapshot.state])
            for path in sorted(self._stored.glob("*.json")):
                saved = await asyncio.to_thread(InvestigationFile.read, path)
                if saved.investigation.repo == repo:
                    await saved.to_store(self._store)
            return snapshot.state
