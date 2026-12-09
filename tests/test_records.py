import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from review_health.store import records
from review_health.store.records import Issue, PullRequest, Row

SCHEMA = Path(records.__file__).with_name("schema.sql").read_text()
CET = timezone(timedelta(hours=1))
PULL_REQUEST = PullRequest(
    repo="astral-sh/uv",
    number=9120,
    author_login="mira-okafor",
    author_is_person=True,
    is_draft=False,
    state="OPEN",
    created_at=datetime(2026, 11, 12, 10, 0, tzinfo=CET),
    opened_for_review_at=datetime(2026, 11, 12, 10, 0, tzinfo=CET),
    merged_at=None,
    closed_at=None,
    updated_at=datetime(2026, 11, 13, 16, 30, tzinfo=UTC),
    additions=48,
    deletions=11,
    changed_files=3,
    docs_only=False,
    touches_tests=True,
)
ISSUE = Issue("astral-sh/uv", 9101, False, datetime(2026, 11, 11, 8, tzinfo=UTC), None,
              datetime(2026, 11, 12, tzinfo=UTC), "NOT_PLANNED")  # fmt: skip


def test_a_row_holds_utc_text_times() -> None:
    row = PULL_REQUEST.to_row()
    assert row["created_at"] == "2026-11-12T09:00:00Z"  # 10:00 at UTC+1
    assert row["merged_at"] is None


def test_records_survive_a_trip_through_the_schema() -> None:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    record: Row
    for record in [PULL_REQUEST, ISSUE]:
        row = record.to_row()
        db.execute(
            f"INSERT INTO {record.table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())
        )
        [stored] = db.execute(f"SELECT * FROM {record.table}").fetchall()
        assert type(record).from_row(stored) == record

    [stored] = db.execute("SELECT * FROM pull_requests").fetchall()
    back = PullRequest.from_row(stored)
    assert back.created_at.tzinfo == UTC
    assert back.author_is_person is True and back.docs_only is False  # bools, not the stored 1 and 0
