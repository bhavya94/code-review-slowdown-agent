"""The setup route: which secrets are set, which repositories are bundled, and which the store holds. It never holds a
secret's value."""

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/v1/setup")
async def setup(request: Request) -> dict[str, Any]:
    """Whether a GitHub token and a model key are set, as booleans only, the bundled repositories, and the
    repositories whose sync has finished, so the page reads a period of those at once. With no token, a sync of a
    bundled repository loads its snapshot; any other repository needs the token."""
    settings = request.app.state.settings
    return {
        "github_token": settings.github_token is not None,
        "model_key": settings.anthropic_api_key is not None,
        "bundled": request.app.state.bundled.names(),
        "stored": [state.repo for state in await request.app.state.store.read_finished_syncs()],
    }
