"""The app factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from review_health.agent.anthropic_model import AnthropicModel
from review_health.agent.confidence import ConfidenceTable
from review_health.agent.model import ModelClient
from review_health.agent.registry import Investigations
from review_health.api import errors, finding_routes, investigation_routes, sync_routes
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.github.client import GitHubClient
from review_health.github.parse import PageParser
from review_health.store.store import Store
from review_health.sync.registry import SyncRegistry

PAGE = Path(__file__).with_name("page")
CSP = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
"""The page's own policy: its script, style and data come from this origin only, and no inline script or style runs.
`/docs` loads from a CDN, so the policy is on the page alone."""


def create_app(
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    model: ModelClient | None = None,
) -> FastAPI:
    """The app. Settings come from the environment and the TOML file unless given. `transport` and `model` are for
    tests. Otherwise the model is Anthropic's when ANTHROPIC_API_KEY is set; with none, investigations save the
    template report.
    """
    settings = settings or Settings.load()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = await Store.open(settings.database_path)
        await store.mark_interrupted()
        client = GitHubClient(settings.github_token, transport) if settings.github_token else None
        registry = SyncRegistry(store, client, PageParser(settings), settings.history_days)
        app.state.store, app.state.registry = store, registry
        app.state.findings = findings = FindingService(store, settings.detector)
        key = settings.anthropic_api_key
        real = AnthropicModel(key, settings.agent) if model is None and key else None
        investigations = Investigations(store, findings, model or real, settings.agent, ConfidenceTable.load())
        app.state.investigations = investigations
        try:
            yield
        finally:
            await investigations.close()
            await registry.close()
            if client:
                await client.aclose()
            if real:
                await real.aclose()
            await store.close()

    app = FastAPI(title="code-review-slowdown-agent", exception_handlers=errors.HANDLERS, lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:
        return FileResponse(PAGE / "index.html", headers={"Content-Security-Policy": CSP})

    app.mount("/static", StaticFiles(directory=PAGE / "static"), name="static")

    app.include_router(sync_routes.router)
    app.include_router(finding_routes.router)
    app.include_router(investigation_routes.router)
    return app
