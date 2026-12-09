"""The app factory."""

from fastapi import FastAPI

from review_health.api import errors


def create_app() -> FastAPI:
    app = FastAPI(title="code-review-slowdown-agent", exception_handlers=errors.HANDLERS)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
