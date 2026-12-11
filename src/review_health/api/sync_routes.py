"""The two sync routes: start or join a sync, and read its state."""

import math
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from review_health.api.errors import ApiError, documented
from review_health.github.names import InvalidRepoName, RepoName
from review_health.store.records import SyncState, to_text
from review_health.sync.registry import SyncRefused

router = APIRouter()


def repo_name(owner: str, repo: str) -> RepoName:
    """The checked name, or a 422. A bad name never reaches GitHub."""
    try:
        return RepoName(owner, repo)
    except InvalidRepoName as error:
        raise ApiError(422, "invalid_repo_name", str(error)) from error


def same_origin(request: Request) -> None:
    """A 403 for a POST from a page on another site, so no page that the user opens can start a sync or a paid run.
    The browser sets `Origin`, and a page cannot change it. A request with none, such as from curl, passes."""
    origin = request.headers.get("origin")
    if origin is not None and origin != f"{request.url.scheme}://{request.headers.get('host')}":
        raise ApiError(403, "foreign_origin", "A page on another site may not start work here.")


def state_body(state: SyncState) -> dict[str, Any]:
    return {name: to_text(value) if isinstance(value, datetime) else value for name, value in vars(state).items()}


@router.post(
    "/v1/repos/{owner}/{repo}/sync",
    status_code=202,
    dependencies=[Depends(same_origin)],
    responses=documented(403, 422, 503),
)
async def start_sync(owner: str, repo: str, request: Request) -> JSONResponse:
    """Start a sync, or join the one that runs. The reply comes at once; the job runs in the background.

    With no GitHub token, a bundled repository loads from its snapshot instead, and the reply's state is `done`.
    """
    name = repo_name(owner, repo)
    bundled = request.app.state.bundled
    if request.app.state.settings.github_token is None and bundled.holds(str(name)):
        return JSONResponse(state_body(await bundled.load(str(name))), status_code=202)
    try:
        state = await request.app.state.registry.start(name)
    except SyncRefused as refused:
        details, headers = {}, None
        if refused.retry_at:
            details = {"retry_at": to_text(refused.retry_at)}
            headers = {"Retry-After": str(math.ceil((refused.retry_at - datetime.now(UTC)).total_seconds()))}
        raise ApiError(503, refused.code, str(refused), details, headers) from refused
    return JSONResponse(state_body(state), status_code=202)


@router.get("/v1/repos/{owner}/{repo}/sync", responses=documented(404, 422))
async def read_sync(owner: str, repo: str, request: Request) -> dict[str, Any]:
    name = repo_name(owner, repo)
    state = await request.app.state.store.read_sync_state(str(name))
    if state is None:
        raise ApiError(404, "not_synced", f"{name} was never synced. POST to this path to start a sync.")
    return state_body(state)
