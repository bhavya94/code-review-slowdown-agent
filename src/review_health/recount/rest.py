"""The recount: six signals counted again through GitHub's REST API, with its own small code.

It shares no counting code with `signals/`. It applies the same data rules and ignores events after the last sync.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Any

import httpx
from pydantic import SecretStr

from review_health.config import GITHUB_API
from review_health.github.names import RepoName
from review_health.signals.definitions import Key, Reading
from review_health.signals.periods import Period

Item = dict[str, Any]
RECOUNTED = ["prs_opened", "prs_merged", "median_first_review_wait_hours", "reviews_done", "issues_opened",
             "issues_closed"]  # fmt: skip


class RecountError(Exception):
    pass


@dataclass(frozen=True)
class Row:
    signal: str
    service: float | None
    recount: float | None
    match: bool
    differs: list[str]  # pull request or issue numbers; a star marks one that changed after the sync


def at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def when(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


class RestCounter:
    """Reads one period from the REST API and counts it. GET only, one host, no redirects, a few calls at once."""

    def __init__(self, token: SecretStr, bot_logins: frozenset[str], transport: httpx.AsyncBaseTransport | None = None):
        headers = {"Authorization": f"Bearer {token.get_secret_value()}", "Accept": "application/vnd.github+json"}
        self._http = httpx.AsyncClient(base_url=GITHUB_API, headers=headers, timeout=30.0, follow_redirects=False,
                                       transport=transport)  # fmt: skip
        self._bots = bot_logins
        self._limit = asyncio.Semaphore(4)
        self.calls = 0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def count(
        self, repo: RepoName, period: Period, synced_through: datetime, with_issues: bool
    ) -> tuple[dict[str, Reading], set[int]]:
        """The six readings, and the numbers of the items that changed after the sync."""
        base, start, end = f"/repos/{repo}", period.start_at, period.end_at

        def in_period(moment: datetime | None) -> bool:  # an event after the sync does not count
            return moment is not None and start <= moment < end and moment <= synced_through

        newest_first = {"state": "all", "sort": "updated", "direction": "desc"}
        pulls = await self._pages(f"{base}/pulls", newest_first, stop=lambda pr: at(pr["updated_at"]) < start)
        pulls = [pr for pr in pulls if at(pr["created_at"]) < end]  # a review or an open in the period needs this
        candidates = [pr for pr in pulls if self._person(pr["user"]) and not pr["draft"]]
        events = await asyncio.gather(*(self._pages(f"{base}/issues/{pr['number']}/events") for pr in candidates))
        found = await asyncio.gather(*(self._pages(f"{base}/pulls/{pr['number']}/reviews") for pr in pulls))
        reviews = {pr["number"]: [r for r in rs if r.get("submitted_at")] for pr, rs in zip(pulls, found, strict=True)}

        opened, merged, waits = set(), set(), {}
        for pr, pr_events in zip(candidates, events, strict=True):
            open_at = self._opened_for_review(pr, pr_events)
            if open_at is None or open_at > synced_through:
                continue
            if in_period(when(pr["merged_at"])):
                merged.add(pr["number"])
            if in_period(open_at):
                opened.add(pr["number"])
                end_at = min(t for t in [when(pr["closed_at"]), synced_through] if t)  # merged means closed too
                times = [at(r["submitted_at"]) for r in reviews[pr["number"]] if self._by_another(r, pr)]
                if later := [t for t in times if open_at <= t <= end_at]:
                    waits[pr["number"]] = (min(later) - open_at).total_seconds() / 3600
        pairs = {(r["user"]["login"], pr["number"]) for pr in pulls for r in reviews[pr["number"]]
                 if in_period(at(r["submitted_at"])) and self._by_another(r, pr)}  # fmt: skip

        issues = []
        if with_issues:
            issues = await self._pages(f"{base}/issues", {"state": "all", "since": start.isoformat()})
            issues = [i for i in issues if "pull_request" not in i]  # this listing holds pull requests too
        people = [i for i in issues if self._person(i["user"])]
        changed = {item["number"] for item in [*pulls, *issues] if at(item["updated_at"]) > synced_through}
        readings = {
            "prs_opened": _reading(opened),
            "prs_merged": _reading(merged),
            "median_first_review_wait_hours": _reading(set(waits), median(waits.values()) if waits else None),
            "reviews_done": _reading(pairs),
            "issues_opened": _reading({i["number"] for i in people if in_period(at(i["created_at"]))}),
            "issues_closed": _reading({i["number"] for i in people if in_period(when(i["closed_at"]))}),
        }
        return readings, changed

    def _person(self, user: Item | None) -> bool:
        """Not a person: no account (GitHub shows a deleted one as `ghost`), a Bot, a `[bot]` login, or a listed one."""
        if not user or user["login"] == "ghost" or user["type"] == "Bot":
            return False
        return not user["login"].endswith("[bot]") and user["login"].lower() not in self._bots

    def _by_another(self, review: Item, pr: Item) -> bool:
        return self._person(review["user"]) and review["user"]["login"] != pr["user"]["login"]

    @staticmethod
    def _opened_for_review(pr: Item, events: list[Item]) -> datetime | None:
        drafts = sorted((e for e in events if e["event"] in ("ready_for_review", "convert_to_draft")),
                        key=lambda event: event["created_at"])  # fmt: skip
        if drafts and drafts[0]["event"] == "ready_for_review":
            return when(drafts[0]["created_at"])
        return None if not drafts and pr["draft"] else when(pr["created_at"])

    async def _pages(self, path: str, params: dict[str, str] | None = None,
                     stop: Callable[[Item], bool] | None = None) -> list[Item]:  # fmt: skip
        """Every item of a listing, page by page, up to the first item where `stop` is true."""
        items: list[Item] = []
        url: str | None = path
        query: dict[str, str] | None = {"per_page": "100", **(params or {})}
        while url:
            async with self._limit:
                self.calls += 1
                response = await self._http.get(url, params=query)
            if response.status_code != 200:
                raise RecountError(f"GitHub's REST API replied with HTTP {response.status_code} for {path}.")
            for item in response.json():
                if stop and stop(item):
                    return items
                items.append(item)
            url, query = response.links.get("next", {}).get("url"), None  # the next link carries the query
            if url and not url.startswith(GITHUB_API + "/"):
                raise RecountError("A next-page link pointed away from api.github.com.")
        return items


def _reading(members: set[int] | set[tuple[str, int]], value: float | None = None) -> Reading:
    """A count, unless a value is given. The members are what was counted."""
    return Reading(len(members) if value is None else value, len(members), "", members=frozenset(members))


def _number(key: Key) -> int:
    """The pull request or issue number behind a counted item."""
    return key[1] if isinstance(key, tuple) else int(key)


def compare(service: dict[str, Reading], recount: dict[str, Reading], changed: set[int]) -> list[Row]:
    """One row per recounted signal. A row matches when the values and the counted items are the same."""
    rows = []
    for name in RECOUNTED:
        ours, theirs = service[name], recount[name]
        if ours.status == "not_available":
            rows.append(Row(name, None, None, True, []))
            continue
        same_value = ours.value == theirs.value or (
            ours.value is not None and theirs.value is not None and abs(ours.value - theirs.value) < 0.01
        )
        numbers = {_number(key) for key in ours.members ^ theirs.members}
        differs = [f"#{n}{'*' if n in changed else ''}" for n in sorted(numbers)]
        rows.append(Row(name, ours.value, theirs.value, same_value and not differs, differs))
    return rows
