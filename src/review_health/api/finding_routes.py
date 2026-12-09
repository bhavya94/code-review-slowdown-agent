"""The two read routes: the finding for a period, and the period's pull requests."""

from dataclasses import asdict
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request

from review_health.api.errors import ApiError
from review_health.api.sync_routes import repo_name
from review_health.finding.service import NotCovered
from review_health.signals.periods import Period
from review_health.store.records import to_text

router = APIRouter()
From = Annotated[date, Query(alias="from", description="The first day of the period, a UTC date.")]
To = Annotated[date, Query(alias="to", description="The day after the period ends: the range is [from, to).")]


def period_of(start: date, end: date) -> Period:
    try:
        return Period(start, end)
    except ValueError as error:
        raise ApiError(422, "invalid_period", str(error)) from error


def not_covered(gap: NotCovered) -> ApiError:
    covered = {"covered_from": gap.covered_from, "synced_through": gap.synced_through}
    return ApiError(409, "not_covered", str(gap), {k: to_text(v) if v else None for k, v in covered.items()})


@router.get("/v1/repos/{owner}/{repo}/review-health")
async def review_health(owner: str, repo: str, start: From, end: To, request: Request) -> dict[str, Any]:
    """The 13 signals for the period, each judged against its 8 baseline periods."""
    name, period = repo_name(owner, repo), period_of(start, end)
    try:
        return asdict(await request.app.state.findings.finding(str(name), period))
    except NotCovered as gap:
        raise not_covered(gap) from gap


@router.get("/v1/repos/{owner}/{repo}/pull-requests")
async def pull_requests(owner: str, repo: str, start: From, end: To, request: Request) -> list[dict[str, Any]]:
    """One row per eligible pull request that opened for review in the period."""
    name, period = repo_name(owner, repo), period_of(start, end)
    try:
        return [asdict(row) for row in await request.app.state.findings.pull_requests(str(name), period)]
    except NotCovered as gap:
        raise not_covered(gap) from gap
