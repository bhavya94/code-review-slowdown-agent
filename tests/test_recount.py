"""The recount on hand-written REST pages (tests/fixtures/rest_pages.json), for the week of 9 November 2026.

The last sync started on Nov 18 at 00:00. Worked out by hand:
- Opened for review in the week: 302 (Nov 10), 303 (ready on Nov 10), 306 (Nov 13). 304 is a bot's; 305 is a draft.
- Merged in the week: 302.
- First review waits: 302 waits 4 h for ben-osei (its author's own review does not count). 303 waits 48 h for
  chen-wu. 306 has only a bot's review and one after the sync. The median of 4 and 48 is 26.
- Review pairs: (ben-osei, 302), (chen-wu, 303), (chen-wu, 304).
- Issues opened by a person: 401 and 404. Closed: 403. 402 is a bot's, and 306 is a pull request.
- Changed after the sync: 306, updated on Dec 1.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from review_health.github.names import RepoName
from review_health.recount.rest import RecountError, RestCounter, compare
from review_health.signals.definitions import Reading
from review_health.signals.periods import Period

PAGES = json.loads((Path(__file__).parent / "fixtures" / "rest_pages.json").read_text())
TIDE = RepoName("nordlys-labs", "tide")
WEEK = Period(date(2026, 11, 9), date(2026, 11, 16))
SYNCED_THROUGH = datetime(2026, 11, 18, tzinfo=UTC)


class FakeRest:
    """Serves the fixture pages by path and page number. A listing with no page in the fixture is empty."""

    def __init__(self, next_host: str | None = None) -> None:
        self.next_host = next_host
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        page = PAGES.get(f"{request.url.path} page {request.url.params.get('page', '1')}", {"body": [], "next": None})
        headers = {}
        if page["next"]:
            target = page["next"].replace("https://api.github.com", self.next_host or "https://api.github.com")
            headers["link"] = f'<{target}>; rel="next"'
        return httpx.Response(200, json=page["body"], headers=headers)


def counter(rest: FakeRest) -> RestCounter:
    return RestCounter(SecretStr("fake-token-for-tests"), frozenset(), transport=httpx.MockTransport(rest.handle))


async def test_the_recount_counts_the_rest_pages_by_the_same_rules() -> None:
    rest = FakeRest()
    recounter = counter(rest)
    readings, changed = await recounter.count(TIDE, WEEK, SYNCED_THROUGH, with_issues=True)
    assert {name: (reading.value, set(reading.members)) for name, reading in readings.items()} == {
        "prs_opened": (3, {302, 303, 306}),
        "prs_merged": (1, {302}),
        "median_first_review_wait_hours": (26.0, {302, 303}),
        "reviews_done": (3, {("ben-osei", 302), ("chen-wu", 303), ("chen-wu", 304)}),
        "issues_opened": (2, {401, 404}),
        "issues_closed": (1, {403}),
    }
    assert changed == {306}
    # Two pages of pull requests, events for 302, 303 and 306, reviews for 302 to 306, and one page of issues.
    assert recounter.calls == 11
    assert {(request.method, request.url.host) for request in rest.requests} == {("GET", "api.github.com")}


async def test_a_next_link_to_another_host_is_refused() -> None:
    with pytest.raises(RecountError):
        await counter(FakeRest(next_host="https://api.github.example")).count(TIDE, WEEK, SYNCED_THROUGH, True)


def test_compare_names_the_items_that_differ_and_marks_later_changes() -> None:
    def count(*members: int) -> Reading:
        return Reading(len(members), len(members), "count", members=frozenset(members))

    off = Reading(None, 0, "count", "not_available")
    service = {"prs_opened": count(302, 303), "prs_merged": count(302), "reviews_done": count(),
               "median_first_review_wait_hours": Reading(26.0, 2, "hours", members=frozenset({302, 303})),
               "issues_opened": off, "issues_closed": off}  # fmt: skip
    recount = {**service, "prs_opened": count(302, 303, 306), "issues_opened": count(401), "issues_closed": count()}
    rows = {row.signal: row for row in compare(service, recount, changed={306})}
    assert (rows["prs_opened"].match, rows["prs_opened"].differs) == (False, ["#306*"])
    assert all(rows[name].match for name in rows if name != "prs_opened")  # issues are off: nothing to compare
