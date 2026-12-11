"""The two read routes: the finding for a period, and the period's pull requests.

Each fact in a reply carries `shown`: the strings that the renderer writes for it, so a page formats no number.
"""

from dataclasses import asdict
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from review_health.agent.render import shown, shown_strings, thousands
from review_health.agent.tools import judged_signal
from review_health.api.errors import ApiError, documented
from review_health.api.sync_routes import repo_name
from review_health.finding.service import Finding, NotCovered, PullRequestRow
from review_health.finding.suggestions import Suggestion
from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review, to_text

router = APIRouter()
From = Annotated[date, Query(alias="from", description="The first day of the period, a UTC date.")]
To = Annotated[date, Query(alias="to", description="The day after the period ends: the range is [from, to).")]


class FindingReply(BaseModel):
    """The finding's fields, as `/openapi.json` shows them. The route builds its reply from the `Finding` itself."""

    repo: str
    period: str
    baseline: list[str]
    synced_through: str
    signals: list[dict[str, Any]]
    caveats: dict[str, int]
    headline: str | None
    shown: dict[str, str]


def period_of(start: date, end: date) -> Period:
    try:
        return Period(start, end)
    except ValueError as error:
        raise ApiError(422, "invalid_period", str(error)) from error


def not_covered(gap: NotCovered) -> ApiError:
    covered = {"covered_from": gap.covered_from, "synced_through": gap.synced_through}
    return ApiError(409, "not_covered", str(gap), {k: to_text(v) if v else None for k, v in covered.items()})


@router.get("/v1/repos/{owner}/{repo}/review-health", response_model=None,
            responses=documented(409, 422) | {200: {"model": FindingReply}})  # fmt: skip
async def review_health(owner: str, repo: str, start: From, end: To, request: Request) -> dict[str, Any]:
    """The 13 signals for the period, each judged against its 8 baseline periods. `shown` holds, as text, the
    caveats, how many signals are unusual, and how many pull requests and reviews the store holds for the repository."""
    name, period = repo_name(owner, repo), period_of(start, end)
    try:
        finding: Finding = await request.app.state.findings.finding(str(name), period)
    except NotCovered as gap:
        raise not_covered(gap) from gap
    store = request.app.state.store
    body = asdict(finding)
    body["shown"] = {key: shown(value, "count") for key, value in finding.caveats.items()} | {
        "unusual": shown(sum(entry.status == "unusual" for entry in finding.signals), "count"),
        "pull_requests": thousands(await store.count(PullRequest, str(name))),
        "reviews": thousands(await store.count(Review, str(name))),
    }
    for entry, signal in zip(body["signals"], finding.signals, strict=True):
        entry["shown"] = shown_strings(judged_signal(signal))  # fact and n, and center and score when it has them
        for past, fact in zip(entry["baseline"], signal.baseline, strict=True):
            past["shown"] = shown_strings(fact)
    return body


@router.get("/v1/repos/{owner}/{repo}/pull-requests", responses=documented(409, 422))
async def pull_requests(owner: str, repo: str, start: From, end: To, request: Request) -> list[dict[str, Any]]:
    """One row per eligible pull request that opened for review in the period."""
    name, period = repo_name(owner, repo), period_of(start, end)
    try:
        rows: list[PullRequestRow] = await request.app.state.findings.pull_requests(str(name), period)
    except NotCovered as gap:
        raise not_covered(gap) from gap
    return [asdict(row) | {"shown": _shown_row(row)} for row in rows]


@router.get("/v1/repos/{owner}/{repo}/suggestions", responses=documented(409, 422))
async def suggestions(owner: str, repo: str, request: Request) -> dict[str, Any]:
    """Periods to offer, so nobody types a date. Up to two 14-day periods whose wait for a first review is unusual,
    newest first, with `suggested: true` and the reason in words. Then the last 2 weeks and the last 30 days to the
    sync, each when the store covers its baseline. `to` is the day after the period ends, as everywhere."""
    name = repo_name(owner, repo)
    try:
        found: list[Suggestion] = await request.app.state.findings.suggestions(str(name))
    except NotCovered as gap:
        raise not_covered(gap) from gap
    periods = [{"from": entry.period.start.isoformat(), "to": entry.period.end.isoformat(), "label": entry.label,
                "why": entry.why, "suggested": entry.suggested} for entry in found]  # fmt: skip
    return {"repo": str(name), "periods": periods}


def _shown_row(row: PullRequestRow) -> dict[str, str]:
    """The size, and the wait for a first review when the row has one."""
    strings = {"size": shown(row.size, "lines")}
    if row.first_review_wait_hours is not None:
        strings["first_review_wait_hours"] = shown(row.first_review_wait_hours, "hours")
    return strings
