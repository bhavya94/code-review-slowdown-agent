"""The app factory."""

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from review_health.agent.anthropic_model import AnthropicModel
from review_health.agent.confidence import ConfidenceTable
from review_health.agent.model import ModelClient
from review_health.agent.registry import Investigations
from review_health.api import errors, evals_routes, finding_routes, investigation_routes, setup_routes, sync_routes
from review_health.bench import bakeoff, evals
from review_health.bench.bundled import Bundled
from review_health.config import Settings
from review_health.finding.service import FindingService
from review_health.github.client import GitHubClient
from review_health.github.parse import PageParser
from review_health.store.store import Store
from review_health.sync.registry import SyncRegistry

PAGE = Path(__file__).with_name("page")
CSP = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
"""The pages' own policy: their script, style and data come from this origin only, and no inline script or style runs.
`/docs` loads from a CDN, so the policy is on the two pages alone."""
LONG_CACHE = "public, max-age=31536000, immutable"


def static_version(folder: Path) -> str:
    """A short hash of every file under `folder`, by path and content, so it changes whenever a file changes."""
    digest = hashlib.sha256()
    for path in sorted(item for item in folder.rglob("*") if item.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:12]


class VersionedFiles(StaticFiles):
    """The page's static files, under a path that names their version. A new version has a new path, so a browser
    may keep each file for a year and never runs an old script with a new page."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = LONG_CACHE
        return response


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
        app.state.settings, app.state.bundled = settings, Bundled(store)
        app.state.evals = evals.read()  # the bench's figures, written by `review-health bench evals`
        app.state.bakeoff = bakeoff.read()  # the detector bake-off, written by `review-health bench bakeoff`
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

    _add_pages(app)
    app.include_router(setup_routes.router)
    app.include_router(sync_routes.router)
    app.include_router(finding_routes.router)
    app.include_router(investigation_routes.router)
    app.include_router(evals_routes.router)
    return app


def _add_pages(app: FastAPI) -> None:
    """The two pages, and their static files under a path that names their version."""
    # The version is worked out once, at start-up. Each page names it in each static link and is always checked again.
    version = static_version(PAGE / "static")
    pages = {name: (PAGE / name).read_text().replace('"/static/', f'"/static/{version}/')
             for name in ("index.html", "how.html")}  # fmt: skip

    @app.get("/", include_in_schema=False)
    async def page() -> HTMLResponse:
        return HTMLResponse(pages["index.html"], headers={"Content-Security-Policy": CSP, "Cache-Control": "no-cache"})

    @app.get("/how", include_in_schema=False)
    async def how() -> HTMLResponse:
        """How this works: the diagram page, with the same policy and the same versioned static files."""
        return HTMLResponse(pages["how.html"], headers={"Content-Security-Policy": CSP, "Cache-Control": "no-cache"})

    app.mount(f"/static/{version}", VersionedFiles(directory=PAGE / "static"), name="static")
