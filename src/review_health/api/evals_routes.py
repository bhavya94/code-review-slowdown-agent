"""The evals route: the bench's figures that the page's Evals tab shows, from a committed file. No model runs and
nothing is computed at request time."""

from typing import Any

from fastapi import APIRouter, Request

from review_health.api.errors import ApiError, documented
from review_health.bench import bakeoff
from review_health.bench.evals import shown

router = APIRouter()


@router.get("/v1/evals", responses=documented(404))
async def read_evals(request: Request) -> dict[str, Any]:
    """The detector's two shares, each model's row on the held-out set, the judge's figures and every stored run. Each
    figure is the text the page shows. A part with no data yet, such as a person's labels for the judge, says `pending`,
    and so does the ablation. The detector bake-off comes from its own file."""
    summary = request.app.state.evals
    if summary is None:
        raise ApiError(404, "not_measured", "No bench figures are stored. Run `review-health bench evals` first.")
    return shown(summary) | {"bakeoff": bakeoff.shown(request.app.state.bakeoff)}
