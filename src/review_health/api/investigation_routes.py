"""The investigation routes: start an investigation, list a period's, and read one. No reply holds a login."""

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from review_health.agent.render import shown, shown_in_evidence, thousands
from review_health.api.errors import ApiError, documented
from review_health.api.finding_routes import From, To, not_covered, period_of
from review_health.api.sync_routes import repo_name, same_origin
from review_health.finding.service import NotCovered
from review_health.store.records import Investigation, StepRecord, TranscriptEntry, to_text

router = APIRouter()


class InvestigationReply(BaseModel):
    """The investigation's fields, as `/openapi.json` shows them. `_body` builds the reply from the stored run."""

    id: str
    repo: str
    period: str
    synced_through: str
    model: str
    prompt_version: str
    status: str
    started_at: str
    finished_at: str | None
    cost_usd: float
    report: dict[str, Any] | None
    steps: list[dict[str, Any]]
    transcript: list[dict[str, Any]]


@router.post("/v1/repos/{owner}/{repo}/review-health/investigations", dependencies=[Depends(same_origin)],
             responses=documented(403, 409, 422) | {200: {"model": InvestigationReply},
                                               202: {"description": "A new run: its id, status and link"}})  # fmt: skip
async def start_investigation(owner: str, repo: str, start: From, end: To, request: Request) -> JSONResponse:
    """202 for a new run, which goes on in the background. 200 with the stored investigation while it runs, or once
    it is done with a report that a model wrote. A stored run that failed, was interrupted or ended in the template
    starts again under the same ID, and its cost still counts toward the store's dollar cap."""
    name, period = repo_name(owner, repo), period_of(start, end)
    try:
        run, started = await request.app.state.investigations.start(str(name), period)
    except NotCovered as gap:
        raise not_covered(gap) from gap
    if started:
        return JSONResponse({"id": run.id, "status": run.status, "link": f"/v1/investigations/{run.id}"}, 202)
    return JSONResponse(await _body(request, run))


@router.get("/v1/repos/{owner}/{repo}/review-health/investigations", responses=documented(422))
async def list_investigations(owner: str, repo: str, start: From, end: To, request: Request) -> list[dict[str, Any]]:
    """The stored investigations of the period, newest first, without their reports. None stored gives [].

    `report_kind` says who wrote the saved report: `model`, or `template` when code wrote it. It is null while no
    report is saved. A run of a named model can still end as a template, so the model alone does not say it.
    """
    name, period = repo_name(owner, repo), period_of(start, end)
    runs: list[Investigation] = await request.app.state.store.list_investigations(str(name), str(period))
    return [
        {"id": run.id, "status": run.status, "model": run.model, "prompt_version": run.prompt_version,
         "started_at": to_text(run.started_at), "finished_at": to_text(run.finished_at) if run.finished_at else None,
         "cost_usd": run.cost_usd, "report_kind": json.loads(run.report)["run"]["kind"] if run.report else None,
         "link": f"/v1/investigations/{run.id}"}
        for run in runs
    ]  # fmt: skip


@router.get("/v1/investigations/{investigation_id}", response_model=None,
            responses=documented(404, 422) | {200: {"model": InvestigationReply}})  # fmt: skip
async def read_investigation(investigation_id: str, request: Request) -> dict[str, Any]:
    """The status, the steps, the transcript, and the report once the run is done."""
    run = await request.app.state.store.read_investigation(investigation_id)
    if run is None:
        raise ApiError(404, "not_found", f"No investigation has the ID {investigation_id!r}.")
    return await _body(request, run)


async def _body(request: Request, run: Investigation) -> dict[str, Any]:
    steps: list[StepRecord] = await request.app.state.store.read_steps(run.id)
    body = {name: to_text(value) if isinstance(value, datetime) else value for name, value in vars(run).items()}
    report = json.loads(run.report) if run.report else None
    for item in report["evidence"] if report else []:
        item["shown"] = shown_in_evidence(item)  # the renderer's own strings, so a page formats no number
    if report:
        report["run"]["shown"] = _run_shown(report["run"])
        report["shown"] = {} if report["confidence"] is None else {"confidence": shown(report["confidence"], "share")}
    body["report"] = report
    body["steps"] = [_step(step) for step in steps]
    said: list[TranscriptEntry] = await request.app.state.store.read_transcript(run.id)
    kinds = {step.number: (step.kind, step.tool) for step in steps}
    # A running investigation may save a step between the two reads: its entry waits for the next read.
    body["transcript"] = [{"number": entry.number, "kind": kinds[entry.number][0], "tool": kinds[entry.number][1]}
                          | json.loads(entry.content) for entry in said if entry.number in kinds]  # fmt: skip
    return body


def _run_shown(run: dict[str, Any]) -> dict[str, str]:
    """The run's figures as text: its time, its cost, its counts of turns and calls, and its tokens."""
    counts = {name: str(run[name]) for name in ("model_turns", "read_tool_calls", "submissions", "repairs")}
    tokens = {name: thousands(run[name]) for name in ("input_tokens", "output_tokens")}
    return {"seconds": f"{run['wall_seconds']:.1f} s", "cost": f"${run['cost_usd']:.3f}"} | counts | tokens


def _step(step: StepRecord) -> dict[str, Any]:
    body = vars(step) | {"input": json.loads(step.input) if step.input else None, "fact_ids": json.loads(step.fact_ids)}
    body["shown"] = {"seconds": f"{step.seconds:.1f} s", "facts": str(len(body["fact_ids"]))}
    del body["investigation_id"]
    return body
