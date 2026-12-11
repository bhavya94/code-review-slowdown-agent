"""The setup route: which secrets are set, and which repositories are bundled. It never holds a secret's value."""

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/v1/setup")
async def setup(request: Request) -> dict[str, Any]:
    """Whether a GitHub token and a model key are set, as booleans only, and the bundled repositories. With no
    token, a sync of a bundled repository loads its snapshot; any other repository needs the token."""
    settings = request.app.state.settings
    return {
        "github_token": settings.github_token is not None,
        "model_key": settings.anthropic_api_key is not None,
        "bundled": request.app.state.bundled.names(),
    }
