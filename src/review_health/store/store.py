"""The SQLite store: plain SQL on one aiosqlite connection, WAL mode, foreign keys on."""

import asyncio
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Self

import aiosqlite

from review_health.store.records import (
    Investigation,
    Issue,
    PullRequest,
    Review,
    Row,
    StepRecord,
    SyncState,
    TranscriptEntry,
    to_text,
)

SCHEMA = Path(__file__).with_name("schema.sql").read_text()
OLDEST_SQLITE = (3, 37, 0)  # the first SQLite with STRICT tables
# Open at some time in [start, end): created before the end, and not closed before the start.
OPEN_IN_RANGE = "repo = ? AND created_at < ? AND (closed_at IS NULL OR closed_at >= ?) ORDER BY number"


class Store:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db
        self._write_lock = asyncio.Lock()  # one connection: two writers must not share one transaction

    @classmethod
    async def open(cls, path: Path) -> Self:
        """Check the SQLite version, connect, set WAL mode and foreign keys, and create any missing table."""
        if sqlite3.sqlite_version_info < OLDEST_SQLITE:
            found = ".".join(map(str, sqlite3.sqlite_version_info))
            raise RuntimeError(f"The store needs SQLite 3.37 or newer for its STRICT tables. This Python has {found}.")
        await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
        db = await aiosqlite.connect(path)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA journal_mode = WAL")
        await db.execute("PRAGMA foreign_keys = ON")
        store = cls(db)
        await store.migrate()
        return store

    async def close(self) -> None:
        await self._db.close()

    async def migrate(self) -> None:
        """Create each table and index that does not exist yet. Running it twice changes nothing."""
        await self._db.executescript(SCHEMA)

    async def upsert(self, *groups: Sequence[Row], batch_size: int = 500) -> None:
        """Insert records, or update them in place. Each group holds records of one type.

        The whole call is one transaction, so a page's pull requests and reviews are saved together or not at all.
        """
        async with self._write_lock:
            try:
                for records in groups:
                    await self._write(records, batch_size)
            except BaseException:
                await self._db.rollback()
                raise
            await self._db.commit()

    async def mark_interrupted(self) -> None:
        """At startup: a sync or an investigation left `running` by a stopped process becomes `interrupted`."""
        async with self._write_lock:
            for table in ("sync_state", "investigations"):
                await self._db.execute(f"UPDATE {table} SET status = 'interrupted' WHERE status = 'running'")
            await self._db.commit()

    async def delete_steps(self, investigation_id: str) -> None:
        """Before a run starts again: its old steps and their transcript go."""
        async with self._write_lock:
            await self._db.execute("DELETE FROM steps WHERE investigation_id = ?", (investigation_id,))
            await self._db.execute("DELETE FROM transcript WHERE investigation_id = ?", (investigation_id,))
            await self._db.commit()

    async def _write(self, records: Sequence[Row], batch_size: int) -> None:
        if not records:
            return
        kind = type(records[0])
        columns = list(records[0].to_row())
        updates = ", ".join(f"{column} = excluded.{column}" for column in columns if column not in kind.key)
        sql = (
            f"INSERT INTO {kind.table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) "
            f"ON CONFLICT ({', '.join(kind.key)}) DO UPDATE SET {updates}"
        )
        for start in range(0, len(records), batch_size):
            batch = records[start : start + batch_size]
            await self._db.executemany(sql, [tuple(record.to_row().values()) for record in batch])

    async def read_pull_requests(self, repo: str, start: datetime, end: datetime) -> list[PullRequest]:
        """Pull requests that were open at some time in [start, end)."""
        return await self._select(PullRequest, OPEN_IN_RANGE, (repo, to_text(end), to_text(start)))

    async def read_pull_requests_numbered(self, repo: str, numbers: Iterable[int]) -> list[PullRequest]:
        """The pull requests with these numbers, such as those of reviews read by time."""
        wanted = sorted(numbers)
        if not wanted:
            return []
        where = f"repo = ? AND number IN ({', '.join('?' for _ in wanted)}) ORDER BY number"
        return await self._select(PullRequest, where, (repo, *wanted))

    async def read_issues(self, repo: str, start: datetime, end: datetime) -> list[Issue]:
        """Issues that were open at some time in [start, end)."""
        return await self._select(Issue, OPEN_IN_RANGE, (repo, to_text(end), to_text(start)))

    async def read_reviews(self, repo: str, start: datetime, end: datetime) -> list[Review]:
        """Reviews submitted in [start, end)."""
        where = "repo = ? AND submitted_at >= ? AND submitted_at < ? ORDER BY submitted_at, review_id"
        return await self._select(Review, where, (repo, to_text(start), to_text(end)))

    async def read_repo[R: Row](self, kind: type[R], repo: str) -> list[R]:
        """Every record of one kind for one repository, in no set order, such as for a snapshot."""
        return await self._select(kind, "repo = ?", (repo,))

    async def read_sync_state(self, repo: str) -> SyncState | None:
        """The repository's sync state, or None before its first sync. Write it with `upsert`."""
        states = await self._select(SyncState, "repo = ?", (repo,))
        return states[0] if states else None

    async def read_finished_syncs(self) -> list[SyncState]:
        """The sync state of every repository whose sync has finished once, by name."""
        return await self._select(SyncState, "synced_through IS NOT NULL ORDER BY repo", ())

    async def count[R: Row](self, kind: type[R], repo: str) -> int:
        """How many records of one kind the store holds for one repository."""
        async with self._db.execute(f"SELECT COUNT(*) FROM {kind.table} WHERE repo = ?", (repo,)) as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row else 0

    async def read_investigation(self, investigation_id: str) -> Investigation | None:
        found = await self._select(Investigation, "id = ?", (investigation_id,))
        return found[0] if found else None

    async def find_investigation(
        self, repo: str, period: str, synced_through: datetime, model: str, prompt_version: str
    ) -> Investigation | None:
        """The investigation with this identity, if one exists. See the table's UNIQUE line."""
        where = "repo = ? AND period = ? AND synced_through = ? AND model = ? AND prompt_version = ?"
        found = await self._select(Investigation, where, (repo, period, to_text(synced_through), model, prompt_version))
        return found[0] if found else None

    async def list_investigations(self, repo: str, period: str) -> list[Investigation]:
        """Every investigation of the period, of any sync, model or prompt version, newest first."""
        return await self._select(Investigation, "repo = ? AND period = ? ORDER BY started_at DESC, id", (repo, period))

    async def read_steps(self, investigation_id: str) -> list[StepRecord]:
        return await self._select(StepRecord, "investigation_id = ? ORDER BY number", (investigation_id,))

    async def read_transcript(self, investigation_id: str) -> list[TranscriptEntry]:
        return await self._select(TranscriptEntry, "investigation_id = ? ORDER BY number", (investigation_id,))

    async def spent_dollars(self) -> float:
        """What every investigation in the store has cost, for the whole-store dollar cap."""
        async with self._db.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM investigations") as cursor:
            row = await cursor.fetchone()
        return float(row[0]) if row else 0.0

    async def _select[R: Row](self, kind: type[R], where: str, params: tuple[str | int, ...]) -> list[R]:
        async with self._db.execute(f"SELECT * FROM {kind.table} WHERE {where}", params) as cursor:
            return [kind.from_row(row) for row in await cursor.fetchall()]
