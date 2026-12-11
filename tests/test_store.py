import sqlite3
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from review_health.store.records import (
    Investigation,
    Issue,
    PullRequest,
    Review,
    Row,
    StepRecord,
    SyncState,
    TranscriptEntry,
)
from review_health.store.store import Store

REPO = "astral-sh/uv"


def nov(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


MERGED = PullRequest(
    repo=REPO,
    number=9120,
    author_login="mira-okafor",
    author_is_person=True,
    is_draft=False,
    state="MERGED",
    created_at=nov(12, 9),
    opened_for_review_at=nov(12, 9),
    merged_at=nov(13, 16),
    closed_at=nov(13, 16),
    updated_at=nov(13, 16),
    additions=48,
    deletions=11,
    changed_files=3,
    docs_only=False,
    touches_tests=True,
)
DRAFT = replace(MERGED, number=9133, is_draft=True, state="OPEN", opened_for_review_at=None, merged_at=None,
                closed_at=None, touches_tests=False)  # fmt: skip
REVIEW = Review(REPO, "PRR_kwDOGHp6cc6tRz1Q", 9120, "jkowalski", True, "APPROVED", nov(13, 10))
ISSUE = Issue(REPO, 9101, True, nov(11, 8), nov(12, 17), nov(12, 17), "COMPLETED")


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[Store]:
    store = await Store.open(tmp_path / "data" / "review_health.db")
    yield store
    await store.close()


async def test_records_come_back_unchanged(store: Store) -> None:
    await store.upsert([MERGED, DRAFT])
    await store.upsert([REVIEW])
    await store.upsert([ISSUE])
    assert await store.read_pull_requests(REPO, nov(10), nov(24)) == [MERGED, DRAFT]
    assert await store.read_reviews(REPO, nov(10), nov(24)) == [REVIEW]
    assert await store.read_issues(REPO, nov(10), nov(24)) == [ISSUE]


async def test_upsert_updates_a_row_in_place(store: Store) -> None:
    await store.upsert([replace(MERGED, state="OPEN", merged_at=None, closed_at=None)])
    await store.upsert([MERGED])
    assert await store.read_pull_requests(REPO, nov(10), nov(24)) == [MERGED]


async def test_reads_keep_only_the_period(store: Store) -> None:
    closed_before = replace(MERGED, number=8800, created_at=nov(1), closed_at=nov(5), merged_at=nov(5))
    created_after = replace(DRAFT, number=9300, created_at=nov(25))
    open_across = replace(DRAFT, number=8650, created_at=nov(2))
    other_repo = replace(MERGED, repo="pallets/flask")
    await store.upsert([closed_before, created_after, open_across, MERGED, other_repo])
    assert [pr.number for pr in await store.read_pull_requests(REPO, nov(10), nov(24))] == [8650, 9120]

    times = [nov(9, 23), nov(10, 0), nov(23, 23), nov(24, 0)]
    await store.upsert(
        [replace(REVIEW, review_id=f"PRR_kwDOGHp6cc6tRz{i}", submitted_at=t) for i, t in enumerate(times)]
    )
    assert [r.submitted_at for r in await store.read_reviews(REPO, nov(10, 0), nov(24, 0))] == times[1:3]


async def test_upsert_writes_every_batch(store: Store) -> None:
    await store.upsert([MERGED])
    reviews = [replace(REVIEW, review_id=f"PRR_kwDOGHp6cc{i:04d}") for i in range(1201)]
    await store.upsert(reviews, batch_size=500)
    assert len(await store.read_reviews(REPO, nov(10), nov(24))) == 1201


async def test_an_old_sqlite_gets_a_clear_error_before_any_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sqlite3, "sqlite_version_info", (3, 35, 4))
    with pytest.raises(RuntimeError):
        await Store.open(tmp_path / "data" / "review_health.db")
    assert not (tmp_path / "data").exists()


async def test_a_review_needs_its_pull_request(store: Store) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        await store.upsert([REVIEW])


async def test_a_page_is_saved_whole_or_not_at_all(store: Store) -> None:
    orphan = replace(REVIEW, review_id="PRR_kwDOGHp6cc6tTx2Z", pr_number=9133)  # 9133 is not on the page
    with pytest.raises(sqlite3.IntegrityError):
        await store.upsert([MERGED], [REVIEW, orphan])
    assert await store.read_pull_requests(REPO, nov(10), nov(24)) == []
    await store.upsert([MERGED], [REVIEW])
    assert await store.read_reviews(REPO, nov(10), nov(24)) == [REVIEW]


async def test_a_rate_limited_state_keeps_its_retry_time(store: Store) -> None:
    failed = SyncState(REPO, "failed", started_at=nov(24, 6), error_code="rate_limited", retry_at=nov(24, 7))
    await store.upsert([failed])
    assert await store.read_sync_state(REPO) == failed


async def test_sync_state_round_trip(store: Store) -> None:
    assert await store.read_sync_state(REPO) is None
    running = SyncState(REPO, "running", started_at=nov(24, 6))
    await store.upsert([running])
    assert await store.read_sync_state(REPO) == running

    done = replace(running, status="done", finished_at=nov(24, 7), synced_through=nov(24, 6), covered_from=nov(1),
                   has_issues=True)  # fmt: skip
    await store.upsert([done])
    assert await store.read_sync_state(REPO) == done


async def test_file_is_wal_and_holds_only_record_columns(tmp_path: Path) -> None:
    path = tmp_path / "review_health.db"
    store = await Store.open(path)
    await store.upsert([MERGED])
    await store.close()
    store = await Store.open(path)  # migrate runs again and keeps the rows
    assert await store.read_pull_requests(REPO, nov(10), nov(24)) == [MERGED]
    await store.close()

    db = sqlite3.connect(path)
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    records: list[Row] = [MERGED, REVIEW, ISSUE, SyncState(REPO, "done"), RUN, STEP, SAID]
    assert tables == {record.table for record in records}
    for record in records:
        columns = [row[1] for row in db.execute(f"PRAGMA table_info({record.table})")]
        assert columns == list(record.to_row())
        assert not {"title", "body", "description", "comment", "path", "paths"} & set(columns)
    db.close()


RUN = Investigation("6f1c2b0e9d4a4f7c", REPO, "2026-11-10..2026-11-24", nov(25, 0), "claude-opus-5-5", "1", "running",
                    nov(25, 9))  # fmt: skip
STEP = StepRecord(RUN.id, 1, "tool", 0.12, "breakdown", '{"signal":"reviews_done","split":"reviewer"}',
                  '["reviews_done/reviewer:reviewer_a/2026-11-10..2026-11-24"]', 0, 0, 0, 0, None)  # fmt: skip
SAID = TranscriptEntry(RUN.id, 1, '{"content":"[]","is_error":false}')


async def test_an_investigation_is_found_by_its_identity_and_keeps_its_steps(store: Store) -> None:
    await store.upsert([RUN], [STEP])
    found = await store.find_investigation(REPO, RUN.period, RUN.synced_through, RUN.model, RUN.prompt_version)
    assert found == RUN == await store.read_investigation(RUN.id)
    assert await store.find_investigation(REPO, RUN.period, nov(26, 0), RUN.model, RUN.prompt_version) is None
    assert await store.read_steps(RUN.id) == [STEP]
    await store.upsert([replace(RUN, id="a83e", model="none", status="done", cost_usd=0.0),
                        replace(RUN, id="b19f", prompt_version="2", status="done", cost_usd=0.4123)])  # fmt: skip
    assert await store.spent_dollars() == 0.4123
    await store.mark_interrupted()  # as at startup: the run left running is cut off
    interrupted = await store.read_investigation(RUN.id)
    assert interrupted is not None and interrupted.status == "interrupted"
    await store.delete_steps(RUN.id)
    assert await store.read_steps(RUN.id) == []
