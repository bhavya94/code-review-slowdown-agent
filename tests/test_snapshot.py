"""Snapshots: a repository's records in a file with no login. Loading one gives the same finding as the store had."""

import gzip
from datetime import date, timedelta
from pathlib import Path

import pytest

from review_health.bench.snapshot import Snapshot
from review_health.cli import main
from review_health.config import Settings
from review_health.finding.service import Finding, FindingService
from review_health.signals.periods import Period
from review_health.store.records import Issue, Review
from review_health.store.store import Store

RULES = Settings.load({}).detector
REPO, PERIOD = "nordlys-labs/tide", Period(date(2026, 11, 9), date(2026, 11, 16))  # conftest.py's nine weeks


async def finding_in(db: Path) -> Finding:
    store = await Store.open(db)
    try:
        return await FindingService(store, RULES).finding(REPO, PERIOD)
    finally:
        await store.close()


async def export(db: Path, file: Path, bots: frozenset[str] = frozenset()) -> Snapshot:
    store = await Store.open(db)
    try:
        snapshot = await Snapshot.from_store(store, REPO, bots)
    finally:
        await store.close()
    snapshot.write(file)
    return snapshot


async def load(file: Path, db: Path) -> None:
    store = await Store.open(db)
    try:
        await Snapshot.read(file).to_store(store)
    finally:
        await store.close()


@pytest.fixture
async def with_issue_and_bot(nine_weeks_db: Path) -> Path:
    """conftest.py's nine weeks, plus a closed issue and one review by a bot that GitHub types as a user."""
    store = await Store.open(nine_weeks_db)
    opened = PERIOD.start_at + timedelta(hours=3)
    await store.upsert([Issue(REPO, 77, True, opened, opened + timedelta(days=2), opened, "COMPLETED")])
    await store.upsert([Review(REPO, "PRR_release", 9000 + 8 * 12, "release-train", True, "COMMENTED", opened)])
    await store.close()
    return nine_weeks_db


async def test_a_loaded_snapshot_gives_the_same_finding(with_issue_and_bot: Path, tmp_path: Path) -> None:
    file = tmp_path / "tide.jsonl.gz"
    await export(with_issue_and_bot, file)
    await load(file, tmp_path / "loaded.db")
    before, after = await finding_in(with_issue_and_bot), await finding_in(tmp_path / "loaded.db")
    assert after == before
    wait = next(entry for entry in after.signals if entry.signal == "median_first_review_wait_hours")
    assert (wait.fact.value, wait.center, wait.status) == (49.0, 5.0, "unusual")  # the slow week survives the trip


async def test_a_snapshot_holds_no_login(with_issue_and_bot: Path, tmp_path: Path) -> None:
    file = tmp_path / "tide.jsonl.gz"
    snapshot = await export(with_issue_and_bot, file)
    text = gzip.decompress(file.read_bytes()).decode()
    assert not [login for login in ("ana-lima", "ben-osei", "release-train", "PRR_") if login in text]
    # Pseudonyms in order of first appearance: the author of the first pull request, then the reviewers by time.
    assert {pr.author_login for pr in snapshot.pull_requests} == {"user-0001"}
    assert {review.reviewer_login for review in snapshot.reviews} == {"user-0002", "user-0003"}
    assert Snapshot.read(file) == snapshot  # reading gives back exactly what was written


async def test_a_login_on_the_bot_list_becomes_a_bot(with_issue_and_bot: Path, tmp_path: Path) -> None:
    snapshot = await export(with_issue_and_bot, tmp_path / "tide.jsonl.gz", frozenset({"release-train"}))
    people = {review.reviewer_login: review.reviewer_is_person for review in snapshot.reviews}
    assert people == {"user-0002": True, "user-0003": False}  # ben-osei reviewed first, in the first week


async def test_a_load_does_not_overwrite_a_stored_repository(nine_weeks_db: Path, tmp_path: Path) -> None:
    file = tmp_path / "tide.jsonl.gz"
    await export(nine_weeks_db, file)
    with pytest.raises(ValueError, match="holds nordlys-labs/tide already"):
        await load(file, nine_weeks_db)


def test_the_cli_exports_and_loads(nine_weeks_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "tide.jsonl.gz"
    for argv in (["--database", str(nine_weeks_db), "snapshot", "export", REPO, str(file)],
                 ["--database", str(tmp_path / "loaded.db"), "snapshot", "load", str(file)]):  # fmt: skip
        with pytest.raises(SystemExit) as exit_code:
            main(argv)
        assert exit_code.value.code == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"{REPO}: wrote 108 pull requests, 108 reviews and 0 issues; ")
    assert out[2].startswith(f"{REPO}: loaded 108 pull requests, 108 reviews and 0 issues; ")
