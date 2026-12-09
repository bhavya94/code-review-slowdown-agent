"""The SQLite store: plain SQL on one aiosqlite connection, WAL mode, foreign keys on."""

import asyncio
import sqlite3
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Self

import aiosqlite

from review_health.store.records import Issue, PullRequest, Review, Row, SyncState, to_text

SCHEMA = Path(__file__).with_name("schema.sql").read_text()
OLDEST_SQLITE = (3, 37, 0)  # the first SQLite with STRICT tables
# Open at some time in [start, end): created before the end, and not closed before the start.
OPEN_IN_RANGE = "repo = ? AND created_at < ? AND (closed_at IS NULL OR closed_at >= ?) ORDER BY number"


class Store:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db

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

    async def upsert(self, records: Sequence[Row], batch_size: int = 500) -> None:
        """Insert records of one type, or update them in place. Each batch is one transaction."""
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
            await self._db.commit()

    async def read_pull_requests(self, repo: str, start: datetime, end: datetime) -> list[PullRequest]:
        """Pull requests that were open at some time in [start, end)."""
        return await self._select(PullRequest, OPEN_IN_RANGE, (repo, to_text(end), to_text(start)))

    async def read_issues(self, repo: str, start: datetime, end: datetime) -> list[Issue]:
        """Issues that were open at some time in [start, end)."""
        return await self._select(Issue, OPEN_IN_RANGE, (repo, to_text(end), to_text(start)))

    async def read_reviews(self, repo: str, start: datetime, end: datetime) -> list[Review]:
        """Reviews submitted in [start, end)."""
        where = "repo = ? AND submitted_at >= ? AND submitted_at < ? ORDER BY submitted_at, review_id"
        return await self._select(Review, where, (repo, to_text(start), to_text(end)))

    async def read_sync_state(self, repo: str) -> SyncState | None:
        """The repository's sync state, or None before its first sync. Write it with `upsert`."""
        states = await self._select(SyncState, "repo = ?", (repo,))
        return states[0] if states else None

    async def _select[R: Row](self, kind: type[R], where: str, params: tuple[str, ...]) -> list[R]:
        async with self._db.execute(f"SELECT * FROM {kind.table} WHERE {where}", params) as cursor:
            return [kind.from_row(row) for row in await cursor.fetchall()]
