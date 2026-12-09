"""The page on an invented repository, with no token and no model key.

It writes `nordlys-labs/harbor` into `data/demo.db`, from scratch: 21 weeks of pull requests and reviews. In the two
weeks from 2026-11-10 the busiest reviewer stops, and first reviews slow down. It saves one investigation of those two
weeks from the fake model, through the registry that the API uses. Then it serves the API and the page with no model
key, so the button saves the template report.

    uv run python scripts/demo_page.py [--port 8000]

Every login in the store is invented, such as `author_03`, and the API returns none of them.
"""

import argparse
import asyncio
import json
import random
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import uvicorn

from review_health import logs
from review_health.agent.model import FakeModel, Turn
from review_health.agent.registry import Investigations
from review_health.api.app import create_app
from review_health.config import Settings
from review_health.finding.facts import fact_id
from review_health.finding.service import FindingService
from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review, SyncState
from review_health.store.store import Store

DATABASE = Path("data/demo.db")
REPO = "nordlys-labs/harbor"
PERIOD = Period(date(2026, 11, 10), date(2026, 11, 24))
FIRST_DAY, SYNCED_THROUGH = datetime(2026, 7, 14, tzinfo=UTC), datetime(2026, 12, 8, 12, tzinfo=UTC)
AUTHORS = [f"author_{number:02}" for number in range(1, 15)]
REVIEWERS = {"maintainer_1": 14, "maintainer_2": 5, "maintainer_3": 4, "maintainer_4": 3}  # how often each reviews
BOT = "ci_helper[bot]"


def history(rng: random.Random) -> tuple[list[PullRequest], list[Review]]:
    """About 2.5 pull requests a weekday. Waits are a few hours, except for pull requests opened in PERIOD."""
    prs: list[PullRequest] = []
    reviews: list[Review] = []
    day = FIRST_DAY
    while day < SYNCED_THROUGH:
        for _ in range(rng.choice([1, 2, 2, 3, 3, 4] if day.weekday() < 5 else [0, 0, 1])):
            number = 4100 + len(prs)
            created = day + timedelta(hours=rng.uniform(8, 20))
            opened = created + timedelta(hours=rng.uniform(2, 48)) if rng.random() < 0.15 else created
            slow = PERIOD.contains(opened)
            size = 0 if rng.random() < 0.03 else round(rng.lognormvariate(4.4, 1.1))
            docs_only = rng.random() < 0.12
            wait = 0.0 if rng.random() < 0.02 else rng.lognormvariate(3.0 if slow else 0.9, 0.7 if slow else 0.9)
            first = opened + timedelta(hours=wait)
            waits = (slow and rng.random() < 0.2) or first > SYNCED_THROUGH
            pr_reviews = [] if waits else _reviews(rng, number, first)
            if rng.random() < 0.1:
                reviews_at = opened + timedelta(minutes=5)
                pr_reviews.append(Review(REPO, f"PRR_{number}_bot", number, BOT, False, "COMMENTED", reviews_at))
            merged = closed = None
            if not waits and rng.random() < 0.9:
                merged = closed = first + timedelta(hours=rng.lognormvariate(1.8, 0.8))
            elif waits and not slow and rng.random() < 0.3:
                closed = opened + timedelta(days=rng.uniform(1, 5))
            merged, closed = (None, None) if closed and closed > SYNCED_THROUGH else (merged, closed)
            state = "MERGED" if merged else "CLOSED" if closed else "OPEN"
            updated = max([opened, *(review.submitted_at for review in pr_reviews), *([closed] if closed else [])])
            prs.append(PullRequest(REPO, number, rng.choice(AUTHORS), True, False, state, created, opened, merged,
                                   closed, updated, round(size * 0.7), size - round(size * 0.7), max(1, size // 40),
                                   docs_only, not docs_only and rng.random() < 0.4))  # fmt: skip
            reviews += [review for review in pr_reviews if review.submitted_at <= SYNCED_THROUGH]
        day += timedelta(days=1)
    return prs, reviews


def _reviews(rng: random.Random, number: int, first: datetime) -> list[Review]:
    """The first review at `first`, and sometimes a second one. The busiest reviewer does none in PERIOD."""
    found = []
    for k, at in enumerate([first, first + timedelta(hours=rng.uniform(1, 30))][: 2 if rng.random() < 0.3 else 1]):
        names = [name for name in REVIEWERS if not (PERIOD.contains(at) and name == "maintainer_1")]
        reviewer = rng.choices(names, [REVIEWERS[name] for name in names])[0]
        found.append(Review(REPO, f"PRR_{number}_{k}", number, reviewer, True, "APPROVED", at))
    return found


def fake_turns(longest: int) -> list[Turn]:
    """The fake model reads three tools, then submits a report that cites a fact of each kind of source."""
    wait, waiting, opened, bots, pairs = (fact_id(name, PERIOD) for name in (
        "median_first_review_wait_hours", "still_waiting_for_first_review", "prs_opened", "bot_review_share",
        "reviews_done"))  # fmt: skip
    busiest, next_busiest = (fact_id("reviews_done", PERIOD, "reviewer", f"reviewer_{x}") for x in "ab")
    pr_wait = fact_id("first_review_wait_hours", PERIOD, "pr", str(longest))
    report: dict[str, Any] = {
        "summary": f"The median wait for a first review rose to {{{{fact:{wait}}}}}, against a usual "
                   f"{{{{center:{wait}}}}}: a score of {{{{score:{wait}}}}} over {{{{n:{wait}}}}} pull requests. The "
                   "busiest reviewer did no reviews in the period.",
        "checks": [
            {"cause": "one_reviewer_stepped_back", "verdict": "supported", "fact_ids": [busiest, next_busiest],
             "reason": f"reviewer_a did {{{{fact:{busiest}}}}} reviews, against a usual {{{{center:{busiest}}}}}. "
                       f"reviewer_b stayed usual at {{{{fact:{next_busiest}}}}}."},
            {"cause": "more_prs_arrived", "verdict": "ruled_out", "fact_ids": [opened],
             "reason": f"Arrivals stayed usual: {{{{fact:{opened}}}}} against {{{{center:{opened}}}}}."},
            {"cause": "bots_reviewed_instead", "verdict": "ruled_out", "fact_ids": [bots],
             "reason": f"Bots wrote {{{{fact:{bots}}}}} of the reviews, a usual share."},
            {"cause": "less_review_done", "verdict": "still_possible", "fact_ids": [pairs],
             "reason": f"Review pairs fell to {{{{fact:{pairs}}}}} from {{{{center:{pairs}}}}}, a usual change."},
        ],
        "likely_cause": "one_reviewer_stepped_back",
        "meaning": f"Most authors now wait into the next day for a first look. The {{{{fact:{waiting}}}}} pull "
                   f"requests that still wait can only raise the median.",
        "actions": ["Agree who covers the reviews that reviewer_a used to do.",
                    f"Look first at the pull request that waited {{{{fact:{pr_wait}}}}}."],
    }  # fmt: skip
    tools: list[tuple[str, dict[str, Any]]] = [
        ("signal_history", {"signal": "median_first_review_wait_hours"}),
        ("breakdown", {"signal": "reviews_done", "split": "reviewer"}),
        ("list_pull_requests", {"order": "longest_wait", "limit": 5}),
    ]
    return [Turn(calls=tools), Turn(calls=[("submit_report", report)])]


async def build(path: Path, settings: Settings) -> None:
    """Write the store at `path` from scratch, and save the fake model's investigation of PERIOD."""
    for stale in path.parent.glob(f"{path.name}*"):  # the database, and its -wal and -shm files
        stale.unlink()
    prs, reviews = history(random.Random(20261124))
    store = await Store.open(path)
    try:
        await store.upsert(prs, reviews)
        await store.upsert([SyncState(REPO, "done", FIRST_DAY, SYNCED_THROUGH, SYNCED_THROUGH, FIRST_DAY, False)])
        findings = FindingService(store, settings.detector)
        rows = [row for row in await findings.pull_requests(REPO, PERIOD) if row.first_review_wait_hours is not None]
        longest = max(rows, key=lambda row: row.first_review_wait_hours or 0).number
        model = FakeModel(fake_turns(longest), model_id="fake-model")
        investigations = Investigations(store, findings, model, settings.agent)
        run, _ = await investigations.start(REPO, PERIOD)
        await asyncio.wait_for(investigations.task(run.id) or asyncio.sleep(0), timeout=30)
        saved = await store.read_investigation(run.id)
        record = json.loads(saved.report)["run"] if saved and saved.report else None
        if record is None or record["kind"] != "model":
            raise RuntimeError(f"The fake model's report was not saved as written: {record}")
    finally:
        await store.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8000)
    port = parser.parse_args().port
    settings = replace(Settings.load({}), database_path=DATABASE)  # an empty environment: no token, no model key
    logs.configure([])
    asyncio.run(build(DATABASE, settings))
    print(f"Open http://127.0.0.1:{port}/?repo={REPO}&from={PERIOD.start}&to={PERIOD.end}", flush=True)
    uvicorn.run(create_app(settings), host="127.0.0.1", port=port, log_config=None)


if __name__ == "__main__":
    main()
