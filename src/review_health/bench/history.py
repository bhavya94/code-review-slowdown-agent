"""Real history for the bench: snapshots in one store, read through the same finding service as the API."""

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Self

from review_health.bench.config import Case
from review_health.bench.plants import plant
from review_health.bench.snapshot import Snapshot
from review_health.config import DetectorRules
from review_health.finding.service import Finding, FindingService, judge_period
from review_health.signals.definitions import Records
from review_health.signals.periods import Period
from review_health.store.records import SyncState
from review_health.store.store import Store

IN_MEMORY = Path(":memory:")


class History:
    """Owns a store of real records and the finding service on it. A case's plant changes a copy, never the store."""

    def __init__(self, store: Store, rules: DetectorRules) -> None:
        self._store = store
        self._findings = FindingService(store, rules)
        self.rules = rules

    @classmethod
    async def open(cls, snapshots: Iterable[Path], rules: DetectorRules) -> Self:
        """The snapshots, loaded into a store in memory."""
        store = await Store.open(IN_MEMORY)
        for file in snapshots:
            await Snapshot.read(file).to_store(store)
        return cls(store, rules)

    async def close(self) -> None:
        await self._store.close()

    async def state(self, repo: str) -> SyncState:
        state = await self._store.read_sync_state(repo)
        assert state is not None, f"the history holds no {repo}"
        return state

    async def window(self, repo: str, period: Period) -> tuple[Records, datetime]:
        """The records of the period and its baseline, as the service reads them for a finding."""
        return await self._findings.records(repo, period.baseline()[0], period)

    async def untouched(self, repo: str, period: Period, rules: DetectorRules | None = None) -> Finding:
        """The finding of the real records, under these rules or the store's."""
        records, synced_through = await self.window(repo, period)
        return judge_period(repo, period, records, synced_through, rules or self.rules)

    async def planted(self, case: Case) -> tuple[Records, datetime]:
        """The window with the case's plant in its period. An event that the plant moves past the sync is cut."""
        records, synced_through = await self.window(case.repo, case.period)
        out = plant(case.plant, records, case.period, case.rng(), case.settings)
        cut = Records.cut(out.pull_requests.values(), out.reviews, out.issues, synced_through, out.has_issues)
        return cut, synced_through

    async def finding(self, case: Case, rules: DetectorRules | None = None) -> Finding:
        """The finding of the planted records: the same pure code as the service, under these rules or the store's."""
        records, synced_through = await self.planted(case)
        return judge_period(case.repo, case.period, records, synced_through, rules or self.rules)

    async def scratch(self, case: Case) -> Store:
        """A new store in memory that holds only the planted records, with the sync state of the real one.

        The window holds every review up to the sync, some on pull requests after the window. Those stay out: no
        signal of the window reads them, and the store keeps no review without its pull request.
        """
        records, _ = await self.planted(case)
        reviews = [review for review in records.reviews if review.pr_number in records.pull_requests]
        store = await Store.open(IN_MEMORY)
        await store.upsert(list(records.pull_requests.values()), reviews, records.issues)
        await store.upsert([await self.state(case.repo)])
        return store
